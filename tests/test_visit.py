import json

from tests.fixture import GuideTestCase, guide, sample


def positions(entries):
    return [[entry["position"], entry["text"]] for entry in entries]


class VisitTests(GuideTestCase):
    def test_simple_visit(self):
        client = self.client
        session, version = self.sample_session()
        accepted = client.expect(client.append(session, "first", "t"), 200)
        expected = [[1, "沿着凸起的边缘向右触摸。"]]
        self.assertEqual(positions(accepted["emitted"]), expected)
        self.assertEqual(accepted["status"], "accepted")
        self.assertEqual(accepted["input_count"], 1)
        finished = client.expect(client.finish(session, "last"), 200)
        self.assertEqual((finished["status"], finished["emitted"]), ("finished", []))
        history = client.history(session)
        self.assertEqual(history["version_id"], version)
        self.assertEqual(positions(history["outputs"]), expected)
        self.assertEqual(history["outputs"], accepted["emitted"])
        self.assert_error(client.append(session, "too-late", "t"), 409, "stream_finished")

    def test_same_text_positions(self):
        client = self.client
        version = client.publish(guide("x", {"G": "G"}, ("x", ["G", "G"])))
        session = client.open("station", version)
        result = client.expect(client.append(session, "first", "x"), 200)
        self.assertEqual(positions(result["emitted"]), [[1, "G"], [2, "G"]])
        self.assertEqual([item["sequence"] for item in result["emitted"]], [1, 2])
        self.assertEqual(client.expect(client.finish(session, "end"), 200)["emitted"], [])
        self.assertEqual(client.history(session)["outputs"], result["emitted"])

    def test_history_scope(self):
        client = self.client
        session, version = self.sample_session()
        client.expect(client.append(session, "1", "x", "A"), 200)
        client.expect(client.append(session, "2", "t", "B"), 200)
        client.expect(client.append(session, "3", "y", "A"), 200)
        client.expect(client.finish(session, "4", "A"), 200)
        client.expect(client.finish(session, "5", "B"), 200)
        all_outputs = client.history(session)["outputs"]
        self.assertEqual([(x["stream_id"], x["position"], x["sequence"]) for x in all_outputs],
                         [("A", 1, 1), ("B", 1, 2), ("A", 2, 3)])
        self.assertEqual([entry["version_id"] for entry in all_outputs], [version] * 3)
        self.assertEqual(client.history(session, "A")["outputs"], [all_outputs[0], all_outputs[2]])
        self.assert_error(client.get("/history", session_id=session, stream_id="absent"), 404, "stream_not_found")
        self.assert_error(client.get("/history", session_id=200), 404, "session_not_found")
        closed = client.expect(client.close(session), 200)
        review = client.review(closed["review_id"])
        self.assertEqual([out["sequence"] for out in review["outputs"]], [1, 2, 3])
        self.assertEqual([out["text"] for out in review["outputs"]], [out["text"] for out in all_outputs])

    def test_common_cue_before_segmentation(self):
        client = self.client
        version = client.publish(sample("guide.json"))
        expected_steps = {
            "finish_xy": [[[1, "G"]], [[1, "G"]], [[1, "G"], [2, "H"]]],
            "continue_xyz": [[[1, "G"]], [[1, "G"]], [[1, "G"], [2, "K"]], [[1, "G"], [2, "K"]]],
        }
        expected_review = {
            "finish_xy": {"positions": [[1, "G"], [2, "H"]], "input_prefixes": [["x"], ["x", "y"]],
                          "version_id": version},
            "continue_xyz": {"positions": [[1, "G"], [2, "K"]], "input_prefixes": [["x"], ["x", "y", "z"]],
                             "version_id": version},
        }
        actual_steps = {}
        actual_review = {}
        for branch, symbols, finish_delta in (("finish_xy", "xy", [[2, "H"]]), ("continue_xyz", "xyz", [])):
            session = client.open(branch, version)
            steps = []
            for index, symbol in enumerate(symbols, start=1):
                receipt = client.expect(client.append(session, str(index), symbol), 200)
                expected_delta = {1: [[1, "G"]], 2: [], 3: [[2, "K"]]}[index]
                self.assertEqual(positions(receipt["emitted"]), expected_delta, (branch, symbol))
                steps.append(positions(client.history(session, "touch")["outputs"]))
            finished = client.expect(client.finish(session, "end"), 200)
            self.assertEqual(finished["status"], "finished")
            self.assertEqual(positions(finished["emitted"]), finish_delta)
            steps.append(positions(client.history(session)["outputs"]))
            actual_steps[branch] = steps
            review_id = client.expect(client.close(session), 200)["review_id"]
            review = client.review(review_id)
            self.assertEqual(review["streams"][0]["symbols"], list(symbols))
            self.assertEqual([entry["version_id"] for entry in review["outputs"]], [version, version])
            self.assertEqual([entry["request_id"] for entry in review["outputs"]],
                             ["1", "end" if branch == "finish_xy" else "3"])
            actual_review[branch] = {
                "positions": positions(review["outputs"]), "version_id": review["version_id"],
                "input_prefixes": [entry["input_symbols"] for entry in review["outputs"]],
            }
        self.assertEqual(actual_steps, expected_steps)
        self.assertEqual(actual_review, expected_review)
        print("POINTWISE_SCENARIO " + json.dumps({
            "case_id": "v4", "input": {"guide": sample("guide.json"), "finish_xy": ["x", "y"],
                                      "continue_xyz": ["x", "y", "z"]},
            "expected": expected_steps, "actual": actual_steps,
            "downstream_expected": expected_review, "downstream_actual": actual_review,
            "code_paths": ["gesture/alternatives.py", "gesture/intake.py", "gesture/finish.py",
                           "playback/delivery.py", "playback/progress.py", "review/closeout.py",
                           "review/input_links.py"],
            "oracle": "手列 x|未完 yz 与 xy 的逐步提示，在终局只保留完整分词，再按已听到的条目计数。",
        }, ensure_ascii=False))

    def test_pending_rule_can_speak(self):
        client = self.client
        version = client.publish(guide("xyz", {"G": "G", "H": "H", "K": "K"},
                                       ("xy", ["G", "H"]), ("xz", ["G", "K"])))
        session = client.open("station", version)
        first = client.expect(client.append(session, "first", "x"), 200)
        self.assertEqual(positions(first["emitted"]), [[1, "G"]])
        self.assertEqual(first["emitted"][0]["input_position"], 1)
        second = client.expect(client.append(session, "next", "z"), 200)
        self.assertEqual(positions(second["emitted"]), [[2, "K"]])
        self.assertEqual(client.expect(client.finish(session, "end"), 200)["status"], "finished")
        self.assertEqual(positions(client.history(session)["outputs"]), [[1, "G"], [2, "K"]])

    def test_finish_ambiguity(self):
        client = self.client
        version = client.publish(guide("xy", {"G": "G", "H": "H", "K": "K"},
                                       ("x", ["G"]), ("xy", ["G", "H"]), ("y", ["K"])))
        session = client.open("station", version)
        self.assertEqual(positions(client.expect(client.append(session, "first", "x"), 200)["emitted"]), [[1, "G"]])
        self.assertEqual(client.expect(client.append(session, "second", "y"), 200)["emitted"], [])
        finished = client.expect(client.finish(session, "end"), 200)
        self.assertEqual((finished["status"], finished["emitted"]), ("ambiguous", []))
        self.assertEqual(positions(client.history(session)["outputs"]), [[1, "G"]])
        self.assert_error(client.append(session, "extra", "y"), 409, "stream_finished")
        client.expect(client.close(session), 200)

    def test_ambiguous_finish_can_emit_a_new_common_cue(self):
        client = self.client
        version = client.publish(guide("xyz", {name: name for name in "GJHKQ"},
                                       ("x", ["G"]), ("xy", ["G", "J", "H"]),
                                       ("y", ["J", "K"]), ("yz", ["Q"])))
        session = client.open("station", version)
        client.expect(client.append(session, "first", "x"), 200)
        self.assertEqual(client.expect(client.append(session, "next", "y"), 200)["emitted"], [])
        final = client.expect(client.finish(session, "end"), 200)
        self.assertEqual(final["status"], "ambiguous")
        self.assertEqual(positions(final["emitted"]), [[2, "J"]])
        self.assertEqual(positions(client.history(session)["outputs"]), [[1, "G"], [2, "J"]])

    def test_distinct_interpretations_with_equal_visible_texts(self):
        client = self.client
        version = client.publish(guide("xy", {"G": "G", "other": "G", "H": "H"},
                                       ("x", ["G"]), ("xy", ["other", "H"]), ("y", ["H"])))
        session = client.open("station", version)
        client.expect(client.append(session, "first", "x"), 200)
        client.expect(client.append(session, "next", "y"), 200)
        self.assertEqual(client.expect(client.finish(session, "end"), 200)["status"], "finished")
        self.assertEqual(positions(client.history(session)["outputs"]), [[1, "G"], [2, "H"]])

    def test_invalid_input_keeps_progress(self):
        client = self.client
        session, version = self.sample_session()
        self.assert_error(client.append(session, "invalid-first", "?", "missing"), 422, "unknown_symbol")
        self.assert_error(client.get("/history", session_id=session, stream_id="missing"), 404, "stream_not_found")
        client.expect(client.append(session, "first", "x"), 200)
        before = client.history(session)
        self.assert_error(client.append(session, "invalid", "?"), 422, "unknown_symbol")
        self.assertEqual(client.history(session), before)
        self.assertEqual(client.expect(client.append(session, "next", "y"), 200)["input_count"], 2)
        self.assertEqual(positions(client.expect(client.finish(session, "end"), 200)["emitted"]), [[2, "H"]])
        self.assertEqual(client.history(session)["version_id"], version)

    def test_known_unextendable(self):
        client = self.client
        session, _ = self.sample_session()
        client.expect(client.append(session, "first", "x"), 200)
        before = client.history(session)
        rejected = client.append(session, "invalid", "q")
        self.assert_error(rejected, 422, "no_open_interpretation")
        self.assertEqual(client.history(session), before)
        self.assertEqual(client.expect(client.append(session, "next", "y"), 200)["input_count"], 2)
        self.assertEqual(positions(client.expect(client.finish(session, "end"), 200)["emitted"]), [[2, "H"]])
        self.assertEqual(client.append(session, "invalid", "q"), rejected)
        review = client.review(client.expect(client.close(session), 200)["review_id"])
        self.assertEqual(review["streams"][0]["symbols"], ["x", "y"])

    def test_finish_incomplete(self):
        client = self.client
        version = client.publish(guide("xy", {"G": "G", "H": "H"}, ("xy", ["G", "H"])))
        session = client.open("station", version)
        client.expect(client.append(session, "first", "x"), 200)
        before = client.history(session)
        rejected = client.finish(session, "early")
        self.assert_error(rejected, 422, "no_complete_interpretation")
        self.assertEqual(client.history(session), before)
        self.assertEqual(client.expect(client.append(session, "next", "y"), 200)["input_count"], 2)
        self.assertEqual(client.finish(session, "early"), rejected)
        self.assertEqual(client.expect(client.finish(session, "end"), 200)["status"], "finished")
        self.assertEqual(positions(client.history(session)["outputs"]), [[1, "G"], [2, "H"]])

    def test_request_replay_and_conflict(self):
        client = self.client
        session, _ = self.sample_session()
        original = client.append(session, "one", "x")
        self.assertEqual(positions(client.expect(original, 200)["emitted"]), [[1, "G"]])
        self.assertEqual(client.append(session, "one", "x"), original)
        self.assert_error(client.append(session, "one", "y"), 409, "request_conflict")
        self.assert_error(client.append(session, "one", "x", "other"), 409, "request_conflict")
        self.assert_error(client.finish(session, "one"), 409, "request_conflict")
        self.assertEqual(positions(client.history(session)["outputs"]), [[1, "G"]])
        client.expect(client.append(session, "two", "y"), 200)
        self.assertEqual(client.expect(client.finish(session, "last"), 200)["status"], "finished")

    def test_original_delta_after_later_requests(self):
        client = self.client
        session, _ = self.sample_session()
        first = client.append(session, "first", "x")
        second = client.append(session, "next", "y")
        final = client.finish(session, "last")
        self.assertEqual(positions(client.expect(final, 200)["emitted"]), [[2, "H"]])
        client.expect(client.close(session), 200)
        self.assertEqual(client.append(session, "first", "x"), first)
        self.assertEqual(client.append(session, "next", "y"), second)
        self.assertEqual(client.finish(session, "last"), final)
        self.assert_error(client.append(session, "fresh", "x", "other"), 409, "session_closed")
        self.assertEqual(positions(client.history(session)["outputs"]), [[1, "G"], [2, "H"]])
