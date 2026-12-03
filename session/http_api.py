import argparse
import json
import logging
import sqlite3
from contextlib import closing
from http.server import BaseHTTPRequestHandler, HTTPServer
from urllib.parse import parse_qs, urlsplit

from edition.drafts import create_draft
from edition.proof import proof_draft
from edition.release import freeze_release
from gesture.finish import finish_input
from gesture.intake import append_input
from gesture.requests import RequestIdentity
from guide_errors import BusinessError, require_fields, require_id, require_text, require_text_list
from handoff_service import issue_handoff, resume_handoff
from playback.live_view import get_history
from review.lookup import get_review
from session.closing import close_session
from session.opening import open_session
from session.storage import connect_database, initialize_database, read_transaction, write_transaction

LOGGER = logging.getLogger(__name__)


def _draft(db, body):
    return 201, {"draft_id": create_draft(db, body).draft_id}


def _proof(db, body):
    require_fields(body, ("draft_id", "symbols"))
    draft_id = require_id(body["draft_id"], "draft_id")
    symbols = require_text_list(body["symbols"], "symbols")
    return 200, proof_draft(db, draft_id, symbols).as_json()


def _release(db, body):
    require_fields(body, ("draft_id",))
    draft_id = require_id(body["draft_id"], "draft_id")
    release = freeze_release(db, draft_id)
    return 201, {"draft_id": draft_id, "version_id": release.version_id}


def _open(db, body):
    require_fields(body, ("station_id", "version_id"))
    station = require_text(body["station_id"], "station_id")
    version = require_id(body["version_id"], "version_id")
    binding = open_session(db, station, version)
    return 201, {"session_id": binding.session_id, "station_id": station, "version_id": binding.version_id}


def _identity(body, operation):
    fields = ("session_id", "stream_id", "request_id")
    if operation == "append":
        fields += ("symbol",)
    require_fields(body, fields)
    return RequestIdentity(
        session_id=require_id(body["session_id"], "session_id"),
        stream_id=require_text(body["stream_id"], "stream_id"),
        request_id=require_text(body["request_id"], "request_id"),
        operation=operation,
        symbol=require_text(body["symbol"], "symbol") if operation == "append" else None,
    )


def _append(db, body):
    receipt = append_input(db, _identity(body, "append"))
    return receipt.status, receipt.payload


def _finish(db, body):
    receipt = finish_input(db, _identity(body, "finish"))
    return receipt.status, receipt.payload


def _close(db, body):
    require_fields(body, ("session_id",))
    session_id = require_id(body["session_id"], "session_id")
    return 200, {"session_id": session_id, "review_id": close_session(db, session_id)}


def _handoff(db, body):
    require_fields(body, ("session_id", "stream_id", "request_id",
                          "target_station_id", "target_session_id"))
    session_id = require_id(body["session_id"], "session_id")
    stream_id = require_text(body["stream_id"], "stream_id")
    request_id = require_text(body["request_id"], "request_id")
    target_station_id = require_text(body["target_station_id"], "target_station_id")
    target_session_id = require_id(body["target_session_id"], "target_session_id")
    return issue_handoff(
        db, session_id=session_id, stream_id=stream_id, request_id=request_id,
        target_station_id=target_station_id, target_session_id=target_session_id,
    )


def _resume(db, body):
    require_fields(body, ("session_id", "request_id", "ticket"))
    session_id = require_id(body["session_id"], "session_id")
    request_id = require_text(body["request_id"], "request_id")
    ticket = body["ticket"]
    if not isinstance(ticket, dict):
        raise BusinessError(400, "invalid_ticket", "ticket must be a JSON object")
    return resume_handoff(db, session_id=session_id, request_id=request_id, ticket=ticket)


def _query_id(value, field):
    if not value.isascii() or not value.isdecimal() or len(value) > 19:
        raise BusinessError(400, "invalid_id", "Expected a positive decimal identifier", field=field)
    return require_id(int(value), field)


def _history(db, query):
    require_fields(query, ("session_id",), ("stream_id",))
    session_id = _query_id(query["session_id"], "session_id")
    stream_id = None
    if "stream_id" in query:
        stream_id = require_text(query["stream_id"], "stream_id")
    return 200, get_history(db, session_id, stream_id)


def _review(db, query):
    require_fields(query, ("review_id",))
    review_id = _query_id(query["review_id"], "review_id")
    return 200, get_review(db, review_id).as_json()


POST_ROUTES = {
    "/draft": _draft, "/proof": _proof, "/release": _release, "/open": _open,
    "/append": _append, "/finish": _finish, "/close": _close,
    "/handoff": _handoff, "/resume": _resume,
}
GET_ROUTES = {"/history": _history, "/review": _review}


def _unique_json_object(pairs):
    result = {}
    for name, value in pairs:
        if name in result:
            raise ValueError("Duplicate JSON field")
        result[name] = value
    return result


def _query_params(query):
    try:
        parsed = parse_qs(query, keep_blank_values=True, strict_parsing=True, errors="strict")
    except ValueError:
        raise BusinessError(400, "invalid_query", "Malformed query") from None
    if any(len(values) != 1 for values in parsed.values()):
        raise BusinessError(400, "invalid_query", "Query parameters must occur once")
    return {name: values[0] for name, values in parsed.items()}


class GuideRequestHandler(BaseHTTPRequestHandler):
    def _body(self):
        length = self.headers.get("Content-Length", "")
        if self.headers.get("Transfer-Encoding") or not length.isascii() or not length.isdecimal():
            raise BusinessError(400, "invalid_body", "Expected a fixed-length JSON body")
        try:
            size = int(length)
            raw = self.rfile.read(size)
            if len(raw) != size:
                raise ValueError("Incomplete request body")
            return json.loads(raw.decode("utf-8"), object_pairs_hook=_unique_json_object)
        except (ValueError, OverflowError, RecursionError):
            raise BusinessError(400, "invalid_json", "Malformed JSON body") from None

    def _send_json(self, status, payload):
        data = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def _dispatch(self, writing):
        try:
            parts = urlsplit(self.path)
        except ValueError:
            self._send_json(400, {"error": "invalid_path", "message": "Malformed request target"})
            return
        routes = POST_ROUTES if writing else GET_ROUTES
        endpoint = routes.get(parts.path)
        try:
            if endpoint is None:
                raise BusinessError(404, "route_not_found", "Unknown endpoint")
            if writing and parts.query:
                raise BusinessError(400, "invalid_query", "Send write parameters in the JSON body")
            params = self._body() if writing else _query_params(parts.query)
            transaction = write_transaction if writing and endpoint is not _proof else read_transaction
            with closing(connect_database(self.server.database)) as db, transaction(db):
                status, payload = endpoint(db, params)
        except BusinessError as error:
            status, payload = error.status, error.as_json()
        except (sqlite3.Error, RuntimeError):
            LOGGER.exception("Guide transaction failed")
            status, payload = 500, {"error": "internal_error", "message": "Guide transaction failed"}
        self._send_json(status, payload)

    def do_GET(self):
        self._dispatch(writing=False)

    def do_POST(self):
        self._dispatch(writing=True)

    def log_message(self, format_string, *args):
        LOGGER.info(format_string, *args)


class GuideServer(HTTPServer):
    def __init__(self, database, port):
        self.database = database
        super().__init__(("127.0.0.1", port), GuideRequestHandler)


def create_server(database, port=0):
    initialize_database(database)
    return GuideServer(database, port)


def main(argv=None):
    parser = argparse.ArgumentParser(description="Local tactile exhibit guide service")
    parser.add_argument("--db", required=True, help="Path to the guide SQLite database")
    parser.add_argument("--port", type=int, default=8041)
    parser.add_argument("--init-only", action="store_true")
    args = parser.parse_args(argv)
    if not 0 <= args.port <= 65535:
        parser.error("--port must be between 0 and 65535")
    if args.init_only:
        initialize_database(args.db)
        return 0
    with create_server(args.db, args.port) as server:
        print(f"Guide listening on 127.0.0.1:{server.server_port}", flush=True)
        try:
            server.serve_forever()
        except KeyboardInterrupt:
            pass
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
