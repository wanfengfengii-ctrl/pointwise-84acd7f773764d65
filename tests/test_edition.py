from tests.fixture import GuideTestCase, guide, sample


class EditionTests(GuideTestCase):
    def test_proof_release_and_install(self):
        client = self.client
        draft = client.expect(client.post("/draft", **sample("guide.json")), 201)["draft_id"]
        proof = client.expect(client.post("/proof", draft_id=draft, symbols=["x", "y"]), 200)
        self.assertEqual(proof, {
            "draft_id": draft, "status": "complete",
            "interpretations": [{"rule_numbers": [2], "cues": ["G", "H"]}],
        })
        release = client.expect(client.post("/release", draft_id=draft), 201)
        self.assertEqual(release["draft_id"], draft)
        version = release["version_id"]
        opened = client.expect(client.post("/open", station_id="触读台", version_id=version), 201)
        self.assertEqual(opened["station_id"], "触读台")
        self.assertEqual(opened["version_id"], version)
        self.assertEqual(client.history(opened["session_id"]), {
            "session_id": opened["session_id"], "version_id": version, "outputs": [],
        })

    def test_draft_structure(self):
        base = guide("x", {"G": "G"}, ("x", ["G"]))
        cases = (
            ({**base, "symbols": []}, "invalid_sequence"),
            ({**base, "symbols": ["x", "x"]}, "duplicate_symbol"),
            ({**base, "cues": {"G": 3}}, "invalid_text"),
            ({**base, "rules": []}, "invalid_rules"),
            (guide("x", {"G": "G"}, ("", ["G"])), "invalid_sequence"),
            (guide("x", {"G": "G"}, ("x", [])), "invalid_sequence"),
            (guide("x", {"G": "G"}, ("y", ["G"])), "invalid_rule_symbol"),
            (guide("x", {"G": "G"}, ("x", ["G"]), ("x", ["G"])), "duplicate_rule"),
        )
        for definition, error in cases:
            with self.subTest(error=error, definition=definition):
                self.assert_error(self.client.post("/draft", **definition), 400, error)
        self.assert_error(self.client.post("/release", draft_id=1), 404, "draft_not_found")
        self.client.publish(base)

    def test_proof_complete_only(self):
        definition = guide("xyz", {"G": "G", "H": "H", "K": "K"},
                           ("x", ["G"]), ("xy", ["G", "H"]), ("y", ["K"]), ("yz", ["H"]))
        client = self.client
        draft = client.expect(client.post("/draft", **definition), 201)["draft_id"]
        result = client.expect(client.post("/proof", draft_id=draft, symbols=["x", "y"]), 200)
        self.assertEqual(result["status"], "ambiguous")
        self.assertEqual(result["interpretations"], [
            {"rule_numbers": [1, 3], "cues": ["G", "K"]},
            {"rule_numbers": [2], "cues": ["G", "H"]},
        ])
        only_pending = client.expect(client.post("/draft", **guide("xy", {"G": "G"}, ("xy", ["G"]))), 201)
        self.assert_error(client.post("/proof", draft_id=only_pending["draft_id"], symbols=["x"]),
                          422, "no_complete_interpretation")
        self.assert_error(client.post("/proof", draft_id=draft, symbols=["q"]), 422, "unknown_symbol")
        self.assert_error(client.post("/open", station_id="station", version_id=1), 404, "version_not_found")

    def test_unknown_cue_cannot_publish(self):
        client = self.client
        bad = client.expect(client.post("/draft", **guide("x", {}, ("x", ["missing"]))), 201)["draft_id"]
        self.assert_error(client.post("/release", draft_id=bad), 422, "invalid_reference")
        self.assert_error(client.post("/proof", draft_id=bad, symbols=["x"]), 422, "invalid_reference")
        self.assert_error(client.post("/open", station_id="station", version_id=1), 404, "version_not_found")

    def test_draft_local_refs(self):
        client = self.client
        client.publish(guide("x", {"G": "另一稿的 G"}, ("x", ["G"])))
        bad = client.expect(client.post("/draft", **guide("x", {"H": "本稿"}, ("x", ["G"]))), 201)["draft_id"]
        self.assert_error(client.post("/proof", draft_id=bad, symbols=["x"]), 422, "invalid_reference")
        self.assert_error(client.post("/release", draft_id=bad), 422, "invalid_reference")
        self.assert_error(client.post("/open", station_id="station", version_id=2), 404, "version_not_found")

    def test_active_station(self):
        client = self.client
        session, version = self.sample_session()
        other = client.publish(guide("x", {"G": "改版"}, ("x", ["G"])))
        self.assert_error(client.post("/open", station_id="station", version_id=other), 409, "station_active")
        self.assertEqual(client.history(session)["version_id"], version)
        self.assertEqual(client.expect(client.append(session, "first", "x"), 200)["emitted"][0]["text"], "G")
        client.expect(client.finish(session, "final"), 200)
        client.expect(client.close(session), 200)
        next_session = client.open("station", other)
        self.assertEqual(client.expect(client.append(next_session, "first", "x"), 200)["emitted"][0]["text"], "改版")

    def test_bad_version_no_fallback(self):
        client = self.client
        session, version = self.sample_session()
        client.expect(client.close(session), 200)
        bad = client.expect(client.post("/draft", **guide("x", {}, ("x", ["G"]))), 201)["draft_id"]
        self.assert_error(client.post("/release", draft_id=bad), 422, "invalid_reference")
        self.assert_error(client.post("/open", station_id="station", version_id=999), 404, "version_not_found")
        reopened = client.open("station", version)
        self.assertNotEqual(reopened, session)
        self.assertEqual(client.history(reopened)["version_id"], version)
