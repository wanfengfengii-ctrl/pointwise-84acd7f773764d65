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
def station_server(database):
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
            yield client, process
        finally:
            if process.poll() is None:
                process.terminate()
            try:
                process.wait(timeout=5)
            except subprocess.TimeoutExpired:
                process.kill()
                process.wait(timeout=5)


@contextmanager
def station(database):
    with station_server(database) as (client, _process):
        yield client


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


def playback_path(client, session, stream, symbols):
    receipts = [client.expect(client.append(session, f"{stream}-{index}", symbol, stream), 200)
                for index, symbol in enumerate(symbols, 1)]
    finish = client.expect(client.finish(session, f"{stream}-end", stream), 200)
    assert finish["status"] == "finished", finish
    receipts.append(finish)
    return [[cue["text"] for cue in receipt["emitted"]] for receipt in receipts]


def install_fresh_pair(left, right, definition):
    """Publish the same fixed script on two independent DBs with staggered local ids."""
    left_version = left.publish(definition)
    right.publish(guide("p", {"P": "先前展示的纸样"}, ("p", "P")))
    right_version = right.publish(definition)
    alpha = left.open("alpha", left_version)
    beta = right.open("beta", right_version)
    return alpha, beta, left_version, right_version


def handoff_demo(directory):
    """Exercise the real /handoff + /resume contract over two independent servers."""
    report = {}
    guide_definition = sample("guide.json")

    # Scenario 1: A touched x,y and heard only G; A is stopped after issuing the
    # ticket. B integrates the original ticket while silent and finishes directly:
    # only H at stream position 2, session sequence 1, global input position 2 and
    # an empty local input_symbols prefix.
    alpha_db = Path(directory) / "handoff-alpha-1.sqlite3"
    beta_db = Path(directory) / "handoff-beta-1.sqlite3"
    with station_server(alpha_db) as (left, left_process), \
            station_server(beta_db) as (right, right_process):
        alpha, beta, alpha_version, beta_version = install_fresh_pair(left, right, guide_definition)
        first = left.expect(left.append(alpha, "ho1-x", "x", "visit"), 200)
        second = left.expect(left.append(alpha, "ho1-y", "y", "visit"), 200)
        assert [cue["text"] for cue in first["emitted"]] == ["G"], first
        assert second["emitted"] == [], second
        issued = left.expect(left.post(
            "/handoff", session_id=alpha, stream_id="visit", request_id="ho1-hand",
            target_station_id="beta", target_session_id=beta), 200)
        handoff_id, ticket = issued["handoff_id"], issued["ticket"]
        assert isinstance(handoff_id, str) and handoff_id
        assert left.post(
            "/handoff", session_id=alpha, stream_id="visit", request_id="ho1-hand",
            target_station_id="beta", target_session_id=beta) == (200, issued)
        assert left.append(alpha, "ho1-new-touch", "z", "visit")[0] == 409
        assert left.finish(alpha, "ho1-new-finish", "visit")[0] == 409
        assert left.post(
            "/handoff", session_id=alpha, stream_id="visit", request_id="ho1-again",
            target_station_id="beta", target_session_id=beta)[0] == 409

        left_process.terminate()
        left_process.wait(timeout=5)
        alpha_offline = False
        try:
            left.get("/ready")
        except OSError:
            alpha_offline = True
        report["alpha_stopped_before_resume"] = alpha_offline

        resumed = right.expect(right.post(
            "/resume", session_id=beta, request_id="rs1-hand", ticket=ticket), 200)
        assert resumed == {"handoff_id": handoff_id, "session_id": beta,
                           "stream_id": "visit", "request_id": "rs1-hand",
                           "version_id": beta_version}, resumed
        assert right.history(beta, "visit")["outputs"] == []
        assert right.post("/resume", session_id=beta, request_id="rs1-repeat",
                          ticket=ticket)[0] == 409

        finished = right.expect(right.finish(beta, "rs1-finish", "visit"), 200)
        assert finished["status"] == "finished", finished
        assert [cue["text"] for cue in finished["emitted"]] == ["H"], finished
        h_cue = finished["emitted"][0]
        assert {key: h_cue[key] for key in ("position", "sequence", "input_position",
                                            "version_id", "stream_id", "request_id")} == {
            "position": 2, "sequence": 1, "input_position": 2,
            "version_id": beta_version, "stream_id": "visit",
            "request_id": "rs1-finish"}, h_cue
        beta_review = right.review(right.expect(right.close(beta), 200)["review_id"])
        assert beta_review["streams"] == [{
            "stream_id": "visit", "symbols": [], "input_requests": [],
            "state": "finished", "finish_request_id": "rs1-finish",
            "handoff_id": handoff_id}], beta_review["streams"]
        assert beta_review["outputs"][0]["input_symbols"] == []
        report["direct_finish_h"] = {
            "handoff_id": handoff_id, "b_cue": h_cue,
            "b_stream": beta_review["streams"][0],
            "b_output_input_symbols": beta_review["outputs"][0]["input_symbols"],
        }

    # B also restarts against its own database: the original resume request
    # reclaims the identical success even though the field has been closed.
    with station(beta_db) as right_restarted:
        replay_status, replay_body = right_restarted.post(
            "/resume", session_id=beta, request_id="rs1-hand", ticket=ticket)
        assert (replay_status, replay_body) == (200, resumed), (replay_status, replay_body)
        assert right_restarted.close(beta)[0] == 200
        report["beta_resume_replay_after_restart"] = True

    # A restarts against its own database; the original handoff result and G
    # receipt are reclaimable and A closes its own review with handed_off state.
    with station(alpha_db) as left_restarted:
        assert left_restarted.post(
            "/handoff", session_id=alpha, stream_id="visit", request_id="ho1-hand",
            target_station_id="beta", target_session_id=beta) == (200, issued)
        assert left_restarted.append(alpha, "ho1-x", "x", "visit") == (200, first)
        alpha_review = left_restarted.review(
            left_restarted.expect(left_restarted.close(alpha), 200)["review_id"])
        assert alpha_review["streams"][0] == {
            "stream_id": "visit", "symbols": ["x", "y"],
            "input_requests": ["ho1-x", "ho1-y"], "state": "handed_off",
            "finish_request_id": None, "handoff_id": handoff_id}, alpha_review["streams"]
        assert [row["text"] for row in alpha_review["outputs"]] == ["G"]
        report["alpha_review_after_restart"] = {
            "handoff_id": alpha_review["streams"][0]["handoff_id"],
            "stream": alpha_review["streams"][0],
            "output_texts": [row["text"] for row in alpha_review["outputs"]],
        }

    # Scenario 2: a fresh pair with the same first two touches; B appends z -> K
    # (global input position 3, local input_symbols ["z"]) and then t -> T.
    alpha_db2 = Path(directory) / "handoff-alpha-2.sqlite3"
    beta_db2 = Path(directory) / "handoff-beta-2.sqlite3"
    with station(alpha_db2) as left, station(beta_db2) as right:
        alpha, beta, _alpha_version, beta_version = install_fresh_pair(left, right, guide_definition)
        left.expect(left.append(alpha, "ho2-x", "x", "cont"), 200)
        left.expect(left.append(alpha, "ho2-y", "y", "cont"), 200)
        issued2 = left.expect(left.post(
            "/handoff", session_id=alpha, stream_id="cont", request_id="ho2-hand",
            target_station_id="beta", target_session_id=beta), 200)
        handoff_id2, ticket2 = issued2["handoff_id"], issued2["ticket"]
        right.expect(right.post("/resume", session_id=beta, request_id="rs2-hand",
                                ticket=ticket2), 200)
        assert right.history(beta, "cont")["outputs"] == []
        z_receipt = right.expect(right.append(beta, "rs2-z", "z", "cont"), 200)
        assert z_receipt["input_count"] == 3
        assert [cue["text"] for cue in z_receipt["emitted"]] == ["K"], z_receipt
        k_cue = z_receipt["emitted"][0]
        assert (k_cue["position"], k_cue["sequence"], k_cue["input_position"]) == (2, 1, 3)
        t_receipt = right.expect(right.append(beta, "rs2-t", "t", "cont"), 200)
        assert t_receipt["input_count"] == 4
        assert [cue["text"] for cue in t_receipt["emitted"]] == [guide_definition["cues"]["T"]]
        t_cue = t_receipt["emitted"][0]
        assert (t_cue["position"], t_cue["sequence"], t_cue["input_position"]) == (3, 2, 4)
        right.expect(right.finish(beta, "rs2-end", "cont"), 200)
        beta_review2 = right.review(right.expect(right.close(beta), 200)["review_id"])
        assert beta_review2["streams"][0] == {
            "stream_id": "cont", "symbols": ["z", "t"],
            "input_requests": ["rs2-z", "rs2-t"], "state": "finished",
            "finish_request_id": "rs2-end", "handoff_id": handoff_id2}
        assert [(o["text"], o["input_symbols"]) for o in beta_review2["outputs"]] == [
            ("K", ["z"]), (guide_definition["cues"]["T"], ["z", "t"])]
        alpha_review2 = left.review(left.expect(left.close(alpha), 200)["review_id"])
        assert alpha_review2["streams"][0]["state"] == "handed_off"
        assert alpha_review2["streams"][0]["handoff_id"] == handoff_id2
        report["continue_z_t"] = {
            "handoff_id": handoff_id2, "k_cue": k_cue, "t_cue": t_cue,
            "b_outputs": beta_review2["outputs"], "a_output_texts":
                [o["text"] for o in alpha_review2["outputs"]],
        }

    # Scenario 3: the collision script where xy and wy both speak only G before
    # handoff; continuing with z yields A,K for xy and B,K for wy on B.
    alpha_db3 = Path(directory) / "handoff-alpha-3.sqlite3"
    beta_db3 = Path(directory) / "handoff-beta-3.sqlite3"
    collision = same_summary_guide()
    collision_report = {}
    with station(alpha_db3) as left, station(beta_db3) as right:
        alpha, beta, _av, _bv = install_fresh_pair(left, right, collision)
        issued_by_prefix = {}
        for prefix in ("xy", "wy"):
            left.expect(left.append(alpha, f"ho3-{prefix}-1", prefix[0], prefix), 200)
            left.expect(left.append(alpha, f"ho3-{prefix}-2", prefix[1], prefix), 200)
            issued = left.expect(left.post(
                "/handoff", session_id=alpha, stream_id=prefix,
                request_id=f"ho3-{prefix}", target_station_id="beta",
                target_session_id=beta), 200)
            issued_by_prefix[prefix] = issued
            right.expect(right.post(
                "/resume", session_id=beta, request_id=f"rs3-{prefix}",
                ticket=issued["ticket"]), 200)
            z_receipt = right.expect(right.append(
                beta, f"rs3-{prefix}-z", "z", prefix), 200)
            expected_texts = ["A", "K"] if prefix == "xy" else ["B", "K"]
            assert [cue["text"] for cue in z_receipt["emitted"]] == expected_texts, (
                prefix, z_receipt)
            assert [(cue["position"], cue["input_position"]) for cue in z_receipt["emitted"]] == [
                (2, 3), (3, 3)]
            right.expect(right.finish(beta, f"rs3-{prefix}-end", prefix), 200)
            history = right.history(beta, prefix)["outputs"]
            collision_report[prefix] = {
                "handoff_id": issued["handoff_id"],
                "b_history": history,
            }
        beta_review3 = right.review(right.expect(right.close(beta), 200)["review_id"])
        assert [o["text"] for o in beta_review3["outputs"]] == ["A", "K", "B", "K"]
        assert all(o["input_symbols"] == ["z"] for o in beta_review3["outputs"])
        alpha_review3 = left.review(left.expect(left.close(alpha), 200)["review_id"])
        assert [o["text"] for o in alpha_review3["outputs"]] == ["G", "G"]
        assert {s["stream_id"]: s["handoff_id"] for s in alpha_review3["streams"]} == {
            prefix: issued_by_prefix[prefix]["handoff_id"] for prefix in ("xy", "wy")}
        report["collision_xy_wy"] = {
            "by_prefix": {p: [cue["text"] for cue in item["b_history"]]
                          for p, item in collision_report.items()},
            "b_review_texts": [o["text"] for o in beta_review3["outputs"]],
            "a_review_texts": [o["text"] for o in alpha_review3["outputs"]],
        }
    return report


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
        handoff_report = handoff_demo(directory)
    print(json.dumps({"local_reference": reference, "different_continuations": by_prefix,
                      "independent_beta": {"http_status": cold_status, "result": cold_body},
                      "alpha_review": review, "handoff_e2e": handoff_report},
                     ensure_ascii=False, indent=2))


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
