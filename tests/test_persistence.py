import unittest
from pathlib import Path
from tempfile import TemporaryDirectory

from session.storage import initialize_database
from tests.fixture import guide, replay_day, running_server, sample


class PersistenceTests(unittest.TestCase):
    def setUp(self):
        self.directory = Path(self.enterContext(TemporaryDirectory()))

    def test_restart_keeps_release(self):
        database = self.directory / "restart.sqlite3"
        with running_server(database) as client:
            draft = client.expect(client.post("/draft", **sample("guide.json")), 201)["draft_id"]
            version = client.expect(client.post("/release", draft_id=draft), 201)["version_id"]
            session = client.open("station", version)
        initialize_database(database)
        initialize_database(database)
        with running_server(database) as client:
            proof = client.expect(client.post("/proof", draft_id=draft, symbols=["x", "y"]), 200)
            self.assertEqual(proof["interpretations"], [{"rule_numbers": [2], "cues": ["G", "H"]}])
            self.assertEqual(client.history(session)["version_id"], version)
            another = client.open("other station", version)
            first = client.expect(client.append(another, "first", "t"), 200)
            self.assertEqual(first["emitted"][0]["text"], "沿着凸起的边缘向右触摸。")

    def test_restart_preserves_records(self):
        database = self.directory / "review.sqlite3"
        with running_server(database) as client:
            version = client.publish(sample("guide.json"))
            session = client.open("station", version)
            first = client.append(session, "first", "x")
            client.expect(first, 200)
            client.expect(client.append(session, "next", "y"), 200)
            final = client.finish(session, "end")
            self.assertEqual(client.expect(final, 200)["emitted"][0]["text"], "H")
            history = client.history(session)
            review_id = client.expect(client.close(session), 200)["review_id"]
            review = client.review(review_id)
            new_version = client.publish(guide("x", {"G": "新稿"}, ("x", ["G"])))
            live_session = client.open("station", new_version)
            live_receipt = client.append(live_session, "first", "x")
            self.assertEqual(client.expect(live_receipt, 200)["emitted"][0]["text"], "新稿")
        initialize_database(database)
        initialize_database(database)
        with running_server(database) as client:
            self.assertEqual(client.history(session), history)
            self.assertEqual(client.review(review_id), review)
            self.assertEqual(client.append(session, "first", "x"), first)
            self.assertEqual(client.finish(session, "end"), final)
            self.assertEqual(client.expect(client.close(session), 200)["review_id"], review_id)
            self.assertEqual(client.append(live_session, "first", "x"), live_receipt)
            self.assertEqual(client.history(live_session)["version_id"], new_version)
            self.assertEqual(client.expect(client.finish(live_session, "end"), 200)["status"], "finished")

    def test_full_day_replays_in_fresh_databases(self):
        with running_server(self.directory / "day-one.sqlite3") as client:
            first = replay_day(client)
        with running_server(self.directory / "day-two.sqlite3") as client:
            second = replay_day(client)
        self.assertEqual(first, second)
        self.assertEqual(first["proof"]["interpretations"], [{"rule_numbers": [2], "cues": ["G", "H"]}])
        expected = [["沿着凸起的边缘向右触摸。"], ["G", "H"], ["G", "K"]]
        self.assertEqual([[row["text"] for row in visit["history"]["outputs"]] for visit in first["visits"]], expected)
        self.assertEqual([[row["text"] for row in visit["review"]["outputs"]] for visit in first["visits"]], expected)
        for visit in first["visits"]:
            self.assertEqual(visit["review"]["version_id"], first["version_id"])
            self.assertEqual(visit["review"]["streams"][0]["symbols"], visit["input"]["symbols"])
