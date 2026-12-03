import argparse
import json
import select
import subprocess
import sys
from contextlib import contextmanager
from pathlib import Path
from tempfile import TemporaryDirectory

from guide_errors import require_fields
from session.http_api import GET_ROUTES, create_server
from tests.fixture import Client, guide, sample


def ready(db, query):
    require_fields(query, ())
    return 200, {"status": "ready"}


def serve(database, port):
    GET_ROUTES["/ready"] = ready
    with create_server(database, port) as server:
        print(server.server_port, flush=True)
        try:
            server.serve_forever()
        except KeyboardInterrupt:
            pass


@contextmanager
def station(database):
    command = [sys.executable, "-B", str(Path(__file__).resolve()), "serve", "--db", str(database)]
    with subprocess.Popen(command, text=True, stdout=subprocess.PIPE) as process:
        try:
            readable, _, _ = select.select([process.stdout], [], [], 10)
            if not readable:
                raise RuntimeError("Guide server did not announce a listening port")
            port = process.stdout.readline().strip()
            if not port.isdecimal():
                raise RuntimeError("Guide server exited before announcing a listening port")
            client = Client(int(port))
            client.expect(client.get("/ready"), 200)
            yield client
        finally:
            if process.poll() is None:
                process.terminate()
            try:
                process.wait(timeout=5)
            except subprocess.TimeoutExpired:
                process.kill()
                process.wait(timeout=5)


def install_pair(left, right, definition):
    left_version = left.publish(definition)
    right.publish(guide("p", {"P": "先前展示的纸样"}, ("p", "P")))
    right_version = right.publish(definition)
    return left.open("alpha", left_version), right.open("beta", right_version)


def same_summary_guide():
    return guide("xwyz", {name: name for name in "GABHK"},
                 ("x", "GA"), ("w", "GB"), ("xy", "GH"), ("wy", "GH"), ("yz", "K"))


def playback_path(client, session, stream, symbols):
    receipts = [client.expect(client.append(session, f"{stream}-{index}", symbol, stream), 200)
                for index, symbol in enumerate(symbols, 1)]
    finish = client.expect(client.finish(session, f"{stream}-end", stream), 200)
    assert finish["status"] == "finished", finish
    receipts.append(finish)
    return [[cue["text"] for cue in receipt["emitted"]] for receipt in receipts]


def demo():
    definition = sample("guide.json")
    with TemporaryDirectory() as directory:
        left_db = Path(directory) / "alpha.sqlite3"
        right_db = Path(directory) / "beta.sqlite3"
        with station(left_db) as left, station(right_db) as right:
            alpha, beta = install_pair(left, right, definition)
            reference = {
                "xy_end": playback_path(left, alpha, "stop", "xy"),
                "xyzt_end": playback_path(left, alpha, "continue", "xyzt"),
            }
            assert reference == {"xy_end": [["G"], [], ["H"]],
                                 "xyzt_end": [["G"], [], ["K"], [definition["cues"]["T"]], []]}, reference
            collision = left.open("comparison", left.publish(same_summary_guide()))
            by_prefix = {prefix: playback_path(left, collision, prefix, prefix + "z")
                         for prefix in ("xy", "wy")}
            assert by_prefix == {"xy": [["G"], [], ["A", "K"], []],
                                 "wy": [["G"], [], ["B", "K"], []]}, by_prefix
            review_id = left.expect(left.close(alpha), 200)["review_id"]
            review = left.review(review_id)
            assert [row["text"] for row in review["outputs"]] == ["G", "H", "G", "K", definition["cues"]["T"]]
        with station(right_db) as right:
            cold_status, cold_body = right.append(beta, "cold-z", "z")
            assert (cold_status, cold_body["error"]) == (422, "no_open_interpretation"), cold_body
            assert right.history(beta)["outputs"] == []
        with station(left_db) as left:
            assert left.review(review_id) == review
    print(json.dumps({"local_reference": reference, "different_continuations": by_prefix,
                      "independent_beta": {"http_status": cold_status, "result": cold_body},
                      "alpha_review": review}, ensure_ascii=False, indent=2))


def main():
    parser = argparse.ArgumentParser(description="Tactile guide demonstration and local server")
    command = parser.add_subparsers(dest="command", required=True)
    command.add_parser("demo")
    server = command.add_parser("serve")
    server.add_argument("--db", required=True)
    server.add_argument("--host", choices=("127.0.0.1",), default="127.0.0.1")
    server.add_argument("--port", type=int, default=0)
    args = parser.parse_args()
    if args.command == "demo":
        demo()
    else:
        if not 0 <= args.port <= 65535:
            parser.error("--port must be between 0 and 65535")
        serve(args.db, args.port)


if __name__ == "__main__":
    main()
