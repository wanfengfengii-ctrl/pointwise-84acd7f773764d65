import json
import unittest
from contextlib import contextmanager
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Thread
from urllib.error import HTTPError
from urllib.parse import urlencode
from urllib.request import ProxyHandler, Request, build_opener

from session.http_api import create_server

SAMPLES = Path(__file__).resolve().parents[1] / "samples"


def sample(name):
    return json.loads((SAMPLES / name).read_text(encoding="utf-8"))


def guide(symbols, cues, *rules):
    return {
        "symbols": list(symbols), "cues": cues,
        "rules": [{"symbols": list(pattern), "cues": list(refs)} for pattern, refs in rules],
    }


class Client:
    def __init__(self, port):
        self.base = f"http://127.0.0.1:{port}"
        self.opener = build_opener(ProxyHandler({}))

    def post(self, path, **body):
        data = json.dumps(body).encode("utf-8")
        return self.call(Request(self.base + path, data=data, headers={"Content-Type": "application/json"}))

    def get(self, path, **query):
        return self.call(Request(self.base + path + "?" + urlencode(query)))

    def call(self, request):
        try:
            response = self.opener.open(request, timeout=5)
        except HTTPError as error:
            response = error
        with response:
            return response.code, json.loads(response.read())

    def expect(self, result, status):
        actual, body = result
        if actual != status:
            raise AssertionError(f"Expected HTTP {status} but got {actual}: {body}")
        return body

    def publish(self, definition):
        draft_id = self.expect(self.post("/draft", **definition), 201)["draft_id"]
        return self.expect(self.post("/release", draft_id=draft_id), 201)["version_id"]

    def open(self, station, version):
        return self.expect(self.post("/open", station_id=station, version_id=version), 201)["session_id"]

    def append(self, session, request, symbol, stream="touch"):
        return self.post("/append", session_id=session, stream_id=stream, request_id=request, symbol=symbol)

    def finish(self, session, request, stream="touch"):
        return self.post("/finish", session_id=session, stream_id=stream, request_id=request)

    def history(self, session, stream=None):
        query = {"session_id": session}
        if stream is not None:
            query["stream_id"] = stream
        return self.expect(self.get("/history", **query), 200)

    def close(self, session):
        return self.post("/close", session_id=session)

    def review(self, review_id):
        return self.expect(self.get("/review", review_id=review_id), 200)


@contextmanager
def running_server(database):
    with create_server(database) as server:
        thread = Thread(target=server.serve_forever, kwargs={"poll_interval": 0.01})
        thread.start()
        try:
            yield Client(server.server_port)
        finally:
            server.shutdown()
            thread.join()


class GuideTestCase(unittest.TestCase):
    def setUp(self):
        directory = self.enterContext(TemporaryDirectory())
        self.database = Path(directory) / "guide.sqlite3"
        self.client = self.enterContext(running_server(self.database))

    def assert_error(self, result, status, code):
        self.assertEqual(result[0], status, result)
        self.assertEqual(result[1]["error"], code, result)

    def sample_session(self, station="station"):
        version = self.client.publish(sample("guide.json"))
        return self.client.open(station, version), version


def replay_day(client):
    draft_id = client.expect(client.post("/draft", **sample("guide.json")), 201)["draft_id"]
    proof = client.expect(client.post("/proof", draft_id=draft_id, symbols=["x", "y"]), 200)
    version = client.expect(client.post("/release", draft_id=draft_id), 201)["version_id"]
    visits = []
    for event in sample("day.json"):
        stream = event["stream_id"]
        session = client.open(event["station_id"], version)
        appends = []
        histories = []
        for index, symbol in enumerate(event["symbols"], 1):
            appends.append(client.expect(client.append(session, str(index), symbol, stream), 200))
            histories.append(client.history(session, stream))
        finished = client.expect(client.finish(session, "finish", stream), 200)
        history = client.history(session, stream)
        closed = client.expect(client.close(session), 200)
        visits.append({
            "input": event, "appends": appends, "open_histories": histories,
            "finished": finished, "history": history, "review": client.review(closed["review_id"]),
        })
    return {"proof": proof, "version_id": version, "visits": visits}


def main():
    with TemporaryDirectory() as directory, running_server(Path(directory) / "guide.sqlite3") as client:
        report = replay_day(client)
    print(json.dumps(report, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
