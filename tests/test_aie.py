"""AIE: persona + local-mode replies (question context, sentence check, FAQ)."""

import unittest

from eng import aie

QUESTION = {
    "title": "Module 6: Subject-Verb Agreement",
    "topic": "Subject-verb agreement",
    "text": "The number of students in the class ___ increasing every year.",
    "options": {"A": "is", "B": "are", "C": "were", "D": "have been"},
    "answer": "A",
    "why": "'The number of' = singular.",
    "trap": "'students' terlihat tepat sebelum verb.",
    "chosen": "B",
    "index": 5,
    "total": 25,
}


class TestAIE(unittest.TestCase):
    def test_three_personas(self):
        meta = aie.persona_meta()
        self.assertEqual([p["key"] for p in meta], ["natural", "tegas", "unik"])
        for p in meta:
            self.assertTrue(p["label"] and p["tagline"] and p["greeting"])

    def test_unknown_persona_falls_back(self):
        result = aie.chat("halo", persona="ngasal", context={}, settings={})
        self.assertEqual(result["persona"], "natural")
        self.assertEqual(result["mode"], "local")

    def test_question_hint_does_not_leak_answer(self):
        ctx = {"view": "study", "question": {**QUESTION, "revealed": False}}
        reply = aie.local_reply("jelaskan soal ini dong", "natural", ctx)
        self.assertIn("The number of students", reply)
        self.assertNotIn("Jawaban benar", reply)

    def test_question_explicit_ask_reveals_answer(self):
        ctx = {"view": "study", "question": {**QUESTION, "revealed": False}}
        reply = aie.local_reply("jawabannya apa?", "natural", ctx)
        self.assertIn("jawaban benarnya A", reply)
        self.assertIn("singular", reply)

    def test_question_revealed_explains_why_and_trap(self):
        ctx = {"view": "study", "question": {**QUESTION, "revealed": True}}
        reply = aie.local_reply("kenapa jawabannya itu?", "tegas", ctx)
        self.assertIn("Jawaban benar: A. is", reply)
        self.assertIn("Kenapa:", reply)
        self.assertIn("Jebakannya:", reply)
        self.assertIn("Kamu memilih B", reply)

    def test_tegas_keeps_appreciation(self):
        reply = aie.local_reply(
            "cek kalimat ini: The number of students are increasing", "tegas", {},
        )
        self.assertIn('"The number of students is"', reply)
        self.assertTrue("Kamu mampu" in reply or "Bagus" in reply)

    def test_unik_greeting_and_joke_flavor(self):
        reply = aie.local_reply("halo", "unik", {"viewLabel": "Home"})
        self.assertIn("AIE", reply)
        self.assertIn("Home", reply)

    def test_sentence_without_errors(self):
        reply = aie.local_reply("cek kalimat ini: She studies English every day.", "natural", {})
        self.assertIn("tidak menemukan kesalahan", reply)

    def test_app_help(self):
        reply = aie.local_reply("cara pakai aplikasi ini gimana?", "natural", {"viewLabel": "Home"})
        self.assertIn("Learn 101", reply)
        self.assertIn("Home", reply)

    def test_topic_explainer(self):
        reply = aie.local_reply("jelaskan subject-verb agreement", "natural", {})
        self.assertIn("head", reply.lower())
        self.assertIn("Latihan", reply)


if __name__ == "__main__":
    unittest.main()
