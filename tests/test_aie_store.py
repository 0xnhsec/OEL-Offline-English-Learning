"""AIE store: per-persona session databases (aie-db/<persona>.json)."""

import tempfile
import unittest
from pathlib import Path
from unittest import mock

from eng import aie, aie_store


class TestAIEStore(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self._old = aie_store.DB_DIR
        aie_store.DB_DIR = Path(self.tmp.name) / "aie-db"

    def tearDown(self):
        aie_store.DB_DIR = self._old
        self.tmp.cleanup()

    def test_files_created_per_persona(self):
        aie_store.append_turn("natural", "halo", "hei!", "local")
        aie_store.append_turn("tegas", "halo", "baik.", "local")
        self.assertTrue((aie_store.DB_DIR / "natural.json").is_file())
        self.assertTrue((aie_store.DB_DIR / "tegas.json").is_file())
        self.assertFalse((aie_store.DB_DIR / "unik.json").exists())

    def test_sessions_are_isolated(self):
        aie_store.append_turn("natural", "pertanyaan natural", "jawaban natural", "local")
        aie_store.append_turn("tegas", "pertanyaan tegas", "jawaban tegas", "local")
        natural = aie_store.load_session("natural")
        tegas = aie_store.load_session("tegas")
        unik = aie_store.load_session("unik")
        self.assertEqual(len(natural["messages"]), 2)
        self.assertEqual(len(tegas["messages"]), 2)
        self.assertEqual(unik["messages"], [])
        self.assertEqual(natural["messages"][0]["content"], "pertanyaan natural")
        self.assertEqual(tegas["messages"][1]["content"], "jawaban tegas")

    def test_history_for_api_uses_own_session_only(self):
        aie_store.append_turn("unik", "u1", "a1", "local")
        aie_store.append_turn("natural", "u2", "a2", "local")
        history = aie_store.history_for_api("unik")
        self.assertEqual([h["content"] for h in history], ["u1", "a1"])

    def test_clear_only_affects_that_persona(self):
        aie_store.append_turn("natural", "q", "a", "local")
        aie_store.append_turn("tegas", "q", "a", "local")
        aie_store.clear_session("natural")
        self.assertEqual(aie_store.load_session("natural")["messages"], [])
        self.assertEqual(len(aie_store.load_session("tegas")["messages"]), 2)

    def test_unknown_persona_falls_back_safely(self):
        self.assertEqual(aie_store.normalize("../../secret"), "natural")
        self.assertEqual(aie_store.normalize("TEGAS"), "tegas")
        data = aie_store.load_session("../../etc/passwd")
        self.assertEqual(data["persona"], "natural")
        self.assertTrue((aie_store.DB_DIR / "natural.json").is_file())

    def test_summary_counts(self):
        aie_store.append_turn("unik", "halo", "hai~", "local")
        info = aie_store.summary("unik")
        self.assertEqual(info["count"], 2)
        self.assertEqual(info["label"], "Unik")
        self.assertIn("hai", info["lastPreview"])


class TestAIEEndpointSessions(unittest.TestCase):
    """POST /api/aie/chat stores the exchange in that persona's own DB."""

    @classmethod
    def setUpClass(cls):
        try:
            from fastapi.testclient import TestClient
        except ImportError:
            raise unittest.SkipTest("fastapi.testclient unavailable")
        import server

        cls.server = server
        cls.client = TestClient(server.app)
        cls._tmp = tempfile.TemporaryDirectory()
        cls._old_db = aie_store.DB_DIR
        aie_store.DB_DIR = Path(cls._tmp.name) / "aie-db"
        cls._patch = mock.patch.object(server, "load_settings", return_value={})
        cls._patch.start()

    @classmethod
    def tearDownClass(cls):
        cls._patch.stop()
        aie_store.DB_DIR = cls._old_db
        cls._tmp.cleanup()

    def test_chat_appends_to_own_persona_only(self):
        res = self.client.post("/api/aie/chat", json={
            "message": "halo", "persona": "natural", "context": {"viewLabel": "Home"},
        })
        self.assertEqual(res.status_code, 200)
        body = res.json()
        self.assertEqual(body["persona"], "natural")
        self.assertEqual(body["session"]["count"], 2)
        self.assertNotIn("—", body["reply"])

        tegas = self.client.get("/api/aie/session", params={"persona": "tegas"}).json()
        self.assertEqual(tegas["messages"], [])

        natural = self.client.get("/api/aie/session", params={"persona": "natural"}).json()
        self.assertEqual(natural["messages"][0]["content"], "halo")
        self.assertEqual(natural["messages"][1]["role"], "assistant")

    def test_sessions_list_and_clear(self):
        self.client.post("/api/aie/chat", json={
            "message": "cek kalimat ini: She goes to school.", "persona": "unik", "context": {},
        })
        listing = self.client.get("/api/aie/sessions").json()["sessions"]
        counts = {row["persona"]: row["count"] for row in listing}
        self.assertGreaterEqual(counts.get("unik", 0), 2)

        res = self.client.delete("/api/aie/session", params={"persona": "unik"})
        self.assertEqual(res.status_code, 200)
        self.assertEqual(res.json()["session"]["count"], 0)
        # persona lain tidak ikut terhapus
        natural = self.client.get("/api/aie/session", params={"persona": "natural"}).json()
        self.assertGreater(len(natural["messages"]), 0)


class TestNoEmDashInReplies(unittest.TestCase):
    def test_system_prompts_free_of_em_dash(self):
        for persona in aie.PERSONAS.values():
            self.assertNotIn("—", persona["system"])

    def test_replies_free_of_em_dash(self):
        ctx = {"viewLabel": "Home"}
        samples = [
            "halo",
            "jelaskan soal ini",
            "cek kalimat ini: The number of students are increasing",
            "cara pakai aplikasi ini gimana?",
            "jelaskan subject-verb agreement",
            "She studies English every day.",
        ]
        for persona in ("natural", "tegas", "unik"):
            for message in samples:
                reply = aie.local_reply(message, persona, ctx)
                self.assertNotIn("—", reply, f"{persona}: {message!r}")


if __name__ == "__main__":
    unittest.main()
