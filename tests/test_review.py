from tests.fixture import GuideTestCase, guide
from tests.test_visit import positions


class ReviewTests(GuideTestCase):
    def test_close_with_open_gesture(self):
        client = self.client
        session, _ = self.sample_session()
        client.expect(client.append(session, "first", "x"), 200)
        failed = client.close(session)
        self.assert_error(failed, 409, "open_streams")
        self.assertEqual(failed[1]["details"]["stream_ids"], ["touch"])
        self.assert_error(client.get("/review", review_id=1), 404, "review_not_found")
        client.expect(client.finish(session, "last"), 200)
        closed = client.expect(client.close(session), 200)
        self.assertEqual(client.expect(client.close(session), 200), closed)
        self.assertEqual(client.review(closed["review_id"])["streams"][0]["state"], "finished")

    def test_silent_open_stream_still_blocks_close(self):
        client = self.client
        version = client.publish(guide("xyz", {"H": "H", "K": "K"}, ("xy", ["H"]), ("xz", ["K"])))
        session = client.open("station", version)
        first = client.expect(client.append(session, "first", "x"), 200)
        self.assertEqual(first["emitted"], [])
        self.assertEqual(client.history(session, "touch")["outputs"], [])
        self.assert_error(client.close(session), 409, "open_streams")
        self.assert_error(client.get("/review", review_id=1), 404, "review_not_found")
        self.assertEqual(positions(client.expect(client.append(session, "next", "y"), 200)["emitted"]), [[1, "H"]])
        client.expect(client.finish(session, "end"), 200)
        review = client.review(client.expect(client.close(session), 200)["review_id"])
        self.assertEqual(review["outputs"][0]["input_symbols"], ["x", "y"])
        self.assertEqual(review["streams"][0]["input_requests"], ["first", "next"])

    def test_old_review_after_new_edition(self):
        client = self.client
        session, version = self.sample_session()
        client.expect(client.append(session, "first", "x"), 200)
        client.expect(client.append(session, "next", "y"), 200)
        client.expect(client.finish(session, "last"), 200)
        old_history = client.history(session)
        review_id = client.expect(client.close(session), 200)["review_id"]
        before = client.review(review_id)
        new_version = client.publish(guide("x", {"G": "展签已有新讲解"}, ("x", ["G"])))
        next_session = client.open("station", new_version)
        new = client.expect(client.append(next_session, "first", "x"), 200)
        self.assertEqual(new["emitted"][0]["text"], "展签已有新讲解")
        self.assertNotEqual(new_version, version)
        after = client.review(review_id)
        self.assertEqual(after, before)
        self.assertEqual(after["version_id"], version)
        self.assertEqual(positions(after["outputs"]), [[1, "G"], [2, "H"]])
        self.assertEqual(client.history(session), old_history)

    def test_review_uses_only_actual_playback(self):
        client = self.client
        version = client.publish(guide("xy", {"G": "G", "H": "H", "K": "K"},
                                       ("x", ["G"]), ("xy", ["G", "H"]), ("y", ["K"])))
        session = client.open("station", version)
        client.expect(client.append(session, "first", "x"), 200)
        client.expect(client.append(session, "next", "y"), 200)
        self.assertEqual(client.expect(client.finish(session, "end"), 200)["status"], "ambiguous")
        history = client.history(session)
        self.assertEqual(positions(history["outputs"]), [[1, "G"]])
        review = client.review(client.expect(client.close(session), 200)["review_id"])
        self.assertEqual(review["outputs"], [{**history["outputs"][0], "input_symbols": ["x"]}])
        self.assertEqual(review["streams"], [{
            "stream_id": "touch", "symbols": ["x", "y"], "input_requests": ["first", "next"],
            "state": "ambiguous", "finish_request_id": "end",
        }])
        self.assertEqual(review["version_id"], version)

    def test_unknown_review(self):
        self.assert_error(self.client.get("/review", review_id=999), 404, "review_not_found")
