import json
import sqlite3
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory

from handoff_fixture import same_summary_guide
from tests.fixture import guide, running_server, sample


class HandoffTestCase(unittest.TestCase):
    def assert_error(self, result, status, code):
        actual, body = result
        self.assertEqual(actual, status, result)
        self.assertEqual(body["error"], code, body)

    def make_pair(self, label, definition=None, beta_definition=None):
        directory = Path(self.enterContext(TemporaryDirectory()))
        a_db = directory / f"alpha-{label}.sqlite3"
        b_db = directory / f"beta-{label}.sqlite3"
        a = self.enterContext(running_server(a_db))
        b = self.enterContext(running_server(b_db))
        definition = definition or sample("guide.json")
        a_version = a.publish(definition)
        # Staggered local version ids: B first publishes an unrelated script.
        b.publish(guide("p", {"P": "先前展示的纸样"}, ("p", "P")))
        b_version = b.publish(beta_definition or definition)
        a_session = a.open("alpha", a_version)
        b_session = b.open("beta", b_version)
        return {
            "dir": directory, "a_db": a_db, "b_db": b_db, "a": a, "b": b,
            "a_version": a_version, "b_version": b_version,
            "a_session": a_session, "b_session": b_session,
        }

    def handoff(self, pair, stream="visit", request="ho-1", target_session=None,
                target_station="beta", session=None):
        return pair["a"].post(
            "/handoff",
            session_id=pair["a_session"] if session is None else session,
            stream_id=stream, request_id=request,
            target_station_id=target_station,
            target_session_id=pair["b_session"] if target_session is None else target_session,
        )

    def resume(self, pair, ticket, request="rs-1", session=None):
        return pair["b"].post(
            "/resume",
            session_id=pair["b_session"] if session is None else session,
            request_id=request, ticket=ticket,
        )

    def test_direct_finish_matches_staying_on_station_a(self):
        pair = self.make_pair("finish-h")
        a, b = pair["a"], pair["b"]
        ax1 = a.expect(a.append(pair["a_session"], "ax-1", "x", "visit"), 200)
        self.assertEqual([c["text"] for c in ax1["emitted"]], ["G"])
        ax2 = a.expect(a.append(pair["a_session"], "ax-2", "y", "visit"), 200)
        self.assertEqual(ax2["emitted"], [])
        self.assertEqual(ax2["input_count"], 2)

        status, body = self.handoff(pair)
        self.assertEqual(status, 200)
        self.assertEqual(set(body), {"handoff_id", "ticket"})
        handoff_id = body["handoff_id"]
        self.assertIsInstance(handoff_id, str) and self.assertTrue(handoff_id.strip())
        ticket = body["ticket"]
        self.assertIsInstance(ticket, dict)
        # Same original parameters reclaim the identical issued document.
        self.assertEqual(self.handoff(pair), (status, body))

        # After issue A stops accepting new touches and finishes for this stream.
        self.assert_error(a.append(pair["a_session"], "ax-3", "z", "visit"), 409,
                          "stream_finished")
        self.assert_error(a.finish(pair["a_session"], "af-1", "visit"), 409,
                          "stream_finished")
        # A second handoff of the same stream under a new request is duplicate.
        self.assert_error(self.handoff(pair, request="ho-2"), 409, "stream_handed_off")
        # Reusing the handoff request number with changed parameters is a conflict.
        conflict = self.handoff(pair, request="ho-1", target_session=pair["b_session"] + 1000)
        self.assert_error(conflict, 409, "request_conflict")
        conflict2 = self.handoff(pair, request="ho-1", target_station="gamma")
        self.assert_error(conflict2, 409, "request_conflict")

        # Format and unknown-reference handling on the source entry.
        self.assertEqual(a.post("/handoff", session_id=pair["a_session"], stream_id="v",
                                 request_id="x")[0], 400)
        self.assertEqual(a.post("/handoff", session_id="not-an-int", stream_id="v",
                                 request_id="x", target_station_id="b",
                                 target_session_id=pair["b_session"])[0], 400)
        self.assert_error(a.post("/handoff", session_id=99999, stream_id="visit",
                                 request_id="ho-missing-session",
                                 target_station_id="beta",
                                 target_session_id=pair["b_session"]),
                          404, "session_not_found")
        self.assert_error(self.handoff(pair, stream="ghost", request="ho-ghost"),
                          404, "stream_not_found")

        # B integrates the ticket once, silently.
        rstatus, rbody = self.resume(pair, ticket)
        self.assertEqual(rstatus, 200)
        self.assertEqual(rbody, {
            "handoff_id": handoff_id, "session_id": pair["b_session"],
            "stream_id": "visit", "request_id": "rs-1", "version_id": pair["b_version"],
        })
        self.assertEqual(self.resume(pair, ticket), (rstatus, rbody))
        self.assertEqual(b.history(pair["b_session"], "visit")["outputs"], [])
        # The same consumed ticket under another request number is rejected.
        self.assert_error(self.resume(pair, ticket, request="rs-2"), 409,
                          "handoff_already_resumed")
        # Malformed ticket and unknown receiving field.
        bad = b.post("/resume", session_id=pair["b_session"], request_id="rs-bad", ticket="not-an-object")
        self.assertEqual(bad[0], 400)
        self.assert_error(self.resume(pair, ticket, request="rs-missing", session=99999),
                          404, "session_not_found")

        # Direct finish at B speaks only H at continuation position 2.
        finish = b.expect(b.finish(pair["b_session"], "rf-1", "visit"), 200)
        self.assertEqual(finish["status"], "finished")
        self.assertEqual(finish["input_count"], 2)
        self.assertEqual(len(finish["emitted"]), 1)
        cue = finish["emitted"][0]
        self.assertEqual({k: cue[k] for k in ("stream_id", "position", "sequence", "text",
                                             "version_id", "request_id", "input_position")},
                         {"stream_id": "visit", "position": 2, "sequence": 1, "text": "H",
                          "version_id": pair["b_version"], "request_id": "rf-1",
                          "input_position": 2})
        history = b.history(pair["b_session"], "visit")
        self.assertEqual(history["version_id"], pair["b_version"])
        self.assertEqual(history["outputs"], finish["emitted"])

        review_b = b.review(b.expect(b.close(pair["b_session"]), 200)["review_id"])
        self.assertEqual((review_b["station_id"], review_b["version_id"]),
                         ("beta", pair["b_version"]))
        self.assertEqual(review_b["streams"], [{
            "stream_id": "visit", "symbols": [], "input_requests": [],
            "state": "finished", "finish_request_id": "rf-1", "handoff_id": handoff_id,
        }])
        self.assertEqual(len(review_b["outputs"]), 1)
        self.assertEqual(review_b["outputs"][0]["input_symbols"], [])
        self.assertEqual(review_b["outputs"][0]["text"], "H")

        # A closes independently; its review keeps the original local inputs and G.
        review_a = a.review(a.expect(a.close(pair["a_session"]), 200)["review_id"])
        self.assertEqual(review_a["streams"], [{
            "stream_id": "visit", "symbols": ["x", "y"],
            "input_requests": ["ax-1", "ax-2"], "state": "handed_off",
            "finish_request_id": None, "handoff_id": handoff_id,
        }])
        self.assertEqual([o["text"] for o in review_a["outputs"]], ["G"])
        self.assertEqual(review_a["outputs"][0]["input_symbols"], ["x"])
        self.assertEqual(review_a["streams"][0]["handoff_id"],
                         review_b["streams"][0]["handoff_id"])

        # Original success receipts remain reclaimable after both sides closed.
        self.assertEqual(a.append(pair["a_session"], "ax-1", "x", "visit"), (200, ax1))
        self.assertEqual(self.handoff(pair), (200, body))
        self.assertEqual(b.finish(pair["b_session"], "rf-1", "visit"), (200, finish))
        closed_b = b.close(pair["b_session"])
        self.assertEqual(closed_b[0], 200)

    def test_continue_with_z_speaks_k_and_t_continues_script(self):
        pair = self.make_pair("continue-z")
        a, b = pair["a"], pair["b"]
        a.expect(a.append(pair["a_session"], "c-1", "x", "cont"), 200)
        a.expect(a.append(pair["a_session"], "c-2", "y", "cont"), 200)
        body = a.expect(self.handoff(pair, stream="cont", request="ho-c"), 200)
        ticket, hid = body["ticket"], body["handoff_id"]

        rbody = b.expect(self.resume(pair, ticket, request="rs-c"), 200)
        self.assertEqual(rbody["handoff_id"], hid)
        self.assertEqual(b.history(pair["b_session"], "cont")["outputs"], [])

        z = b.expect(b.append(pair["b_session"], "bz-1", "z", "cont"), 200)
        self.assertEqual(z["input_count"], 3)
        self.assertEqual([c["text"] for c in z["emitted"]], ["K"])
        self.assertEqual({k: z["emitted"][0][k] for k in
                          ("position", "sequence", "input_position", "version_id")},
                         {"position": 2, "sequence": 1, "input_position": 3,
                          "version_id": pair["b_version"]})

        t = b.expect(b.append(pair["b_session"], "bt-1", "t", "cont"), 200)
        self.assertEqual(t["input_count"], 4)
        self.assertEqual([c["text"] for c in t["emitted"]],
                         [sample("guide.json")["cues"]["T"]])
        self.assertEqual({k: t["emitted"][0][k] for k in
                          ("position", "sequence", "input_position")},
                         {"position": 3, "sequence": 2, "input_position": 4})

        finished = b.expect(b.finish(pair["b_session"], "bf-1", "cont"), 200)
        self.assertEqual((finished["status"], finished["emitted"]), ("finished", []))

        review_b = b.review(b.expect(b.close(pair["b_session"]), 200)["review_id"])
        self.assertEqual(review_b["streams"][0], {
            "stream_id": "cont", "symbols": ["z", "t"],
            "input_requests": ["bz-1", "bt-1"], "state": "finished",
            "finish_request_id": "bf-1", "handoff_id": hid,
        })
        self.assertEqual([(o["text"], o["position"], o["sequence"], o["input_position"],
                            o["input_symbols"]) for o in review_b["outputs"]],
                         [("K", 2, 1, 3, ["z"]),
                          (sample("guide.json")["cues"]["T"], 3, 2, 4, ["z", "t"])])

        review_a = a.review(a.expect(a.close(pair["a_session"]), 200)["review_id"])
        self.assertEqual(review_a["streams"][0]["state"], "handed_off")
        self.assertEqual(review_a["streams"][0]["symbols"], ["x", "y"])
        self.assertEqual(review_a["streams"][0]["handoff_id"], hid)
        self.assertEqual([o["text"] for o in review_a["outputs"]], ["G"])

    def test_collision_script_xy_and_wy_different_continuations(self):
        definition = same_summary_guide()
        pair = self.make_pair("collision", definition=definition)
        a, b = pair["a"], pair["b"]
        tickets = {}
        for prefix in ("xy", "wy"):
            stream = prefix
            a.expect(a.append(pair["a_session"], f"{prefix}-1", prefix[0], stream), 200)
            a.expect(a.append(pair["a_session"], f"{prefix}-2", prefix[1], stream), 200)
            body = a.expect(self.handoff(pair, stream=stream, request=f"ho-{prefix}"), 200)
            tickets[prefix] = body
            b.expect(self.resume(pair, body["ticket"], request=f"rs-{prefix}"), 200)
            z = b.expect(b.append(pair["b_session"], f"z-{prefix}", "z", stream), 200)
            expected = ["A", "K"] if prefix == "xy" else ["B", "K"]
            self.assertEqual([c["text"] for c in z["emitted"]], expected)
            self.assertEqual([(c["position"], c["sequence"], c["input_position"])
                              for c in z["emitted"]],
                             [(2, 1 if prefix == "xy" else 3, 3),
                              (3, 2 if prefix == "xy" else 4, 3)])
            done = b.expect(b.finish(pair["b_session"], f"end-{prefix}", stream), 200)
            self.assertEqual(done["status"], "finished")

        # A closes and reopens the same station; the old handoff request reclaims
        # its ticket, while a fresh stream using an occupied B id is rejected.
        a.expect(a.close(pair["a_session"]), 200)
        reopened = a.open("alpha", pair["a_version"])
        a.expect(a.append(reopened, "new-1", "x", "xy"), 200)
        a.expect(a.append(reopened, "new-2", "y", "xy"), 200)
        occupied = self.handoff(pair, stream="xy", request="ho-xy-reopen", session=reopened)
        body2 = a.expect(occupied, 200)
        # B's field is still open and already owns stream "xy".
        self.assert_error(self.resume(pair, body2["ticket"], request="rs-xy-again"),
                          409, "stream_id_taken")
        # The original request number on the original field still replays.
        self.assertEqual(self.handoff(pair, stream="xy", request="ho-xy"),
                         (200, tickets["xy"]))

        review_b = b.review(b.expect(b.close(pair["b_session"]), 200)["review_id"])
        self.assertEqual([o["text"] for o in review_b["outputs"]],
                         ["A", "K", "B", "K"])
        self.assertEqual([o["input_symbols"] for o in review_b["outputs"]],
                         [["z"], ["z"], ["z"], ["z"]])
        self.assertEqual({s["stream_id"]: s["handoff_id"] for s in review_b["streams"]},
                         {"xy": tickets["xy"]["handoff_id"],
                          "wy": tickets["wy"]["handoff_id"]})

    def test_wrong_target_and_same_station_conflicts(self):
        pair = self.make_pair("wrong-target")
        a, b = pair["a"], pair["b"]
        # A second field on B under a different station identity.
        b_session2 = b.open("beta-second", pair["b_version"])
        a.expect(a.append(pair["a_session"], "w-1", "x", "wrong"), 200)
        body = a.expect(self.handoff(pair, stream="wrong", request="ho-wrong",
                                     target_station="beta", target_session=b_session2), 200)
        # Submitting to the designated station's original field (id mismatch).
        self.assert_error(self.resume(pair, body["ticket"], request="rs-wrong-1"),
                          409, "handoff_target_mismatch")
        # Submitting to the other field (station identity mismatch).
        self.assert_error(self.resume(pair, body["ticket"], request="rs-wrong-2",
                                      session=b_session2), 409, "handoff_target_mismatch")
        # Two stations carrying the same name is refused at issue time.
        a.expect(a.append(pair["a_session"], "s-1", "x", "same"), 200)
        same_name = self.handoff(pair, stream="same", request="ho-same",
                                 target_station="alpha")
        self.assert_error(same_name, 409, "same_station")

    def test_script_mismatch_is_409_and_creates_nothing(self):
        directory = Path(self.enterContext(TemporaryDirectory()))
        a_db, b_db = directory / "a.sqlite3", directory / "b.sqlite3"
        a = self.enterContext(running_server(a_db))
        b = self.enterContext(running_server(b_db))
        a_version = a.publish(sample("guide.json"))
        b_version = b.publish(guide("x", {"G": "只认 G 的旧稿"}, ("x", ["G"])))
        a_session = a.open("alpha", a_version)
        b_session = b.open("beta", b_version)
        a.expect(a.append(a_session, "s-1", "x", "s"), 200)
        body = a.expect(a.post("/handoff", session_id=a_session, stream_id="s",
                                request_id="ho-1", target_station_id="beta",
                                target_session_id=b_session), 200)
        rejected = b.post("/resume", session_id=b_session, request_id="rs-1",
                          ticket=body["ticket"])
        self.assert_error(rejected, 409, "script_mismatch")
        self.assertEqual(b.history(b_session)["outputs"], [])
        self.assert_error(b.get("/history", session_id=b_session, stream_id="s"),
                          404, "stream_not_found")
        # The ticket was not consumed: a new resume request fails the same check,
        # and no resume ledger row exists.
        self.assert_error(b.post("/resume", session_id=b_session, request_id="rs-2",
                                ticket=body["ticket"]), 409, "script_mismatch")
        db = sqlite3.connect(b_db)
        try:
            self.assertEqual(db.execute("SELECT COUNT(*) FROM resumed_handoffs").fetchone()[0], 0)
            self.assertEqual(db.execute("SELECT COUNT(*) FROM streams").fetchone()[0], 0)
        finally:
            db.close()

    def test_non_continuable_touch_and_finish_still_422_with_unchanged_state(self):
        pair = self.make_pair("unextendable")
        a, b = pair["a"], pair["b"]
        a.expect(a.append(pair["a_session"], "u-1", "x", "u"), 200)
        body = a.expect(self.handoff(pair, stream="u", request="ho-u"), 200)
        b.expect(self.resume(pair, body["ticket"], request="rs-u"), 200)
        before = b.history(pair["b_session"], "u")
        rejected = b.append(pair["b_session"], "bu-bad", "q", "u")
        self.assert_error(rejected, 422, "no_open_interpretation")
        self.assertEqual(b.history(pair["b_session"], "u"), before)
        # The business rejection is replayable under its original request number.
        self.assertEqual(b.append(pair["b_session"], "bu-bad", "q", "u"), rejected)
        # A valid local touch (y completes the xy segmentation) continues, adding
        # no cue because G was already spoken at A.
        ok = b.expect(b.append(pair["b_session"], "bu-y", "y", "u"), 200)
        self.assertEqual(ok["emitted"], [])
        self.assertEqual(ok["input_count"], 2)
        done = b.expect(b.finish(pair["b_session"], "rf-u", "u"), 200)
        self.assertEqual((done["status"], [c["text"] for c in done["emitted"]]),
                         ("finished", ["H"]))

        # A handoff prefix with no complete segmentation at all yields 422 on finish.
        directory = Path(self.enterContext(TemporaryDirectory()))
        a_db, b_db = directory / "a2.sqlite3", directory / "b2.sqlite3"
        a2 = self.enterContext(running_server(a_db))
        b2 = self.enterContext(running_server(b_db))
        sparse = guide("xy", {"H": "H"}, ("xy", ["H"]))
        av = a2.publish(sparse)
        bv = b2.publish(sparse)
        asession = a2.open("alpha", av)
        bsession = b2.open("beta", bv)
        first = a2.expect(a2.append(asession, "s-1", "x", "sp"), 200)
        self.assertEqual([c["text"] for c in first["emitted"]], ["H"])
        ticket = a2.expect(a2.post("/handoff", session_id=asession, stream_id="sp",
                                   request_id="ho-sp", target_station_id="beta",
                                   target_session_id=bsession), 200)["ticket"]
        b2.expect(b2.post("/resume", session_id=bsession, request_id="rs-sp", ticket=ticket), 200)
        before_finish = b2.history(bsession, "sp")
        bad_finish = b2.finish(bsession, "rf-sp-bad", "sp")
        self.assert_error(bad_finish, 422, "no_complete_interpretation")
        self.assertEqual(b2.history(bsession, "sp"), before_finish)
        # Completing the gesture locally makes the finish succeed with no new cue.
        b2.expect(b2.append(bsession, "rs-y", "y", "sp"), 200)
        done = b2.expect(b2.finish(bsession, "rf-sp", "sp"), 200)
        self.assertEqual(done["status"], "finished")
        self.assertEqual(done["emitted"], [])

    def test_same_script_with_reordered_cue_keys_is_accepted(self):
        directory = Path(self.enterContext(TemporaryDirectory()))
        a_db, b_db = directory / "a-keyorder.sqlite3", directory / "b-keyorder.sqlite3"
        a = self.enterContext(running_server(a_db))
        b = self.enterContext(running_server(b_db))
        definition = sample("guide.json")
        a_version = a.publish(definition)
        reordered_cues = {name: definition["cues"][name]
                          for name in reversed(list(definition["cues"]))}
        reordered = {**definition, "cues": reordered_cues}
        b_version = b.publish(reordered)
        a_session = a.open("alpha", a_version)
        b_session = b.open("beta", b_version)
        a.expect(a.append(a_session, "k-1", "x", "k"), 200)
        a.expect(a.append(a_session, "k-2", "y", "k"), 200)
        body = a.expect(a.post("/handoff", session_id=a_session, stream_id="k",
                                request_id="ho-k", target_station_id="beta",
                                target_session_id=b_session), 200)
        resumed = b.expect(b.post("/resume", session_id=b_session, request_id="rs-k",
                                   ticket=body["ticket"]), 200)
        self.assertEqual(resumed["version_id"], b_version)
        finished = b.expect(b.finish(b_session, "rf-k", "k"), 200)
        self.assertEqual([c["text"] for c in finished["emitted"]], ["H"])

    def test_ticket_and_receiving_db_record_no_source_execution(self):
        pair = self.make_pair("records")
        a, b = pair["a"], pair["b"]
        a.expect(a.append(pair["a_session"], "secret-x", "x", "secret-stream"), 200)
        a.expect(a.append(pair["a_session"], "secret-y", "y", "secret-stream"), 200)
        body = a.expect(self.handoff(pair, stream="secret-stream", request="ho-secret"), 200)
        ticket_text = json.dumps(body["ticket"], ensure_ascii=False)
        self.assertNotIn("secret-x", ticket_text)
        self.assertNotIn("secret-y", ticket_text)
        # The ticket carries rule-index seed data and counters, never cue texts.
        self.assertNotIn('"G"', ticket_text)
        self.assertNotIn('"H"', ticket_text)
        seed = body["ticket"]["seed"]
        self.assertEqual(seed["m"], 2)
        self.assertTrue(all(isinstance(i, int) for boundary in seed["boundaries"]
                            for i in boundary))
        b.expect(self.resume(pair, body["ticket"], request="rs-secret"), 200)
        b.expect(b.finish(pair["b_session"], "rf-secret", "secret-stream"), 200)

        bdb = sqlite3.connect(pair["b_db"])
        bdb.row_factory = sqlite3.Row
        try:
            self.assertEqual(bdb.execute(
                "SELECT COUNT(*) FROM accepted_inputs WHERE stream_id = ?",
                ("secret-stream",)).fetchone()[0], 0)
            rows = bdb.execute("SELECT request_id, operation FROM requests").fetchall()
            self.assertEqual([r["request_id"] for r in rows], ["rs-secret", "rf-secret"])
            consumed = bdb.execute("SELECT ticket FROM resumed_handoffs").fetchone()["ticket"]
            self.assertNotIn("secret-x", consumed)
            self.assertNotIn("secret-y", consumed)
        finally:
            bdb.close()

        adb = sqlite3.connect(pair["a_db"])
        adb.row_factory = sqlite3.Row
        try:
            row = adb.execute(
                "SELECT state, handoff_id, finish_request_id FROM streams "
                "WHERE session_id=? AND stream_id='secret-stream'",
                (pair["a_session"],)).fetchone()
            self.assertEqual((row["state"], row["finish_request_id"]),
                             ("handed_off", None))
            self.assertEqual(row["handoff_id"], body["handoff_id"])
        finally:
            adb.close()


if __name__ == "__main__":
    unittest.main()
