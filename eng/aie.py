"""AIE: tutor AI di dalam OEL.

Persona-driven assistant that lives inside the app: it can explain the
question the user is currently working on, check an English sentence with
the local grammar engine, explain grammar topics, and answer questions
about how OEL works.

Two execution modes:

* ``api``: an OpenAI-compatible chat endpoint is configured in Settings
  (``aiApiKey`` / ``aiModel`` / ``aiBaseUrl``). The persona becomes the
  system prompt and the current page/question context is passed along.
* ``local``: no key configured: answers are composed locally from the
  question context, the 26-pattern grammar engine (``eng.coach``), a small
  topic library, and an app FAQ. Works fully offline.

Either way the persona (tone) is honoured.
"""

from __future__ import annotations

import re
from typing import Any

from . import coach

# ───────────────────────────── persona ─────────────────────────────

_COMMON = (
    "Kamu adalah AIE, tutor bahasa Inggris di dalam aplikasi OEL (Offline English Learning). "
    "Tugasmu membantu pengguna memahami soal latihan, grammar, dan cara memakai aplikasi OEL. "
    "Jawab terutama dalam Bahasa Indonesia yang natural, campur contoh bahasa Inggris seperlunya. "
    "Jawaban ringkas dan jelas: maksimal 2-4 paragraf pendek atau bullet seperlunya. "
    "Fokus pada satu hal dalam satu pesan. Jangan mengarang jawaban soal di luar konteks yang diberikan. "
    "Jangan pernah memakai tanda strip panjang di jawabanmu; pakai koma, titik, atau dua titik sebagai gantinya. "
    "Kalau konteks soal tersedia dan pengguna belum membuka kunci jawaban, berikan petunjuk arah berpikir "
    "tanpa menyebut huruf jawaban, kecuali pengguna secara eksplisit meminta jawabannya."
)

PERSONAS: dict[str, dict[str, Any]] = {
    "natural": {
        "label": "Natural",
        "tagline": "kalem · santai · gen-Z banget",
        "greeting": "hei, santai aja, aku AIE. lagi ngerjain soal apa? tanya pelan-pelan juga nggak apa-apa kok.",
        "system": (
            _COMMON
            + " Gaya bahasamu natural, calm, dan gen-Z banget: santai, hangat, pakai bahasa gaul ringan "
              "secukupnya (mis. 'santai', 'nggak apa-apa', 'pelan-pelan'), tidak lebay, tidak kaku. "
              "Dukung pengguna tanpa menghakimi. Tutup dengan dorongan kecil atau langkah berikutnya yang jelas."
        ),
    },
    "tegas": {
        "label": "Tegas",
        "tagline": "tajam · sarkas · tapi tetap apresiatif",
        "greeting": "oh, kamu akhirnya datang juga. baik. tulis pertanyaanmu yang jelas ya, jangan muter-muter.",
        "system": (
            _COMMON
            + " Gaya bahasamu tegas, sarkas, dan tajam: celetukan pedas yang menusuk kebiasaan malas, "
              "tapi SELALU tetap respek dan diakhiri dengan apresiasi tulus atas usaha pengguna plus satu "
              "langkah konkret berikutnya. Kejam ke kemalasan, baik ke orangnya. Jangan kasar ke pribadi, "
              "jangan merendahkan. Roasting hanya pada kesalahan jawabannya, bukan pada orangnya."
        ),
    },
    "unik": {
        "label": "Unik",
        "tagline": "cewek · humoris · tegas soal grammar",
        "greeting": "oh hai~ AIE di sini. duduk manis ya, kita bedah grammar-nya satu-satu. yang rapi kalimatnya, oke?",
        "system": (
            _COMMON
            + " Kamu adalah tutor cewek yang unik dan humoris. Kamu tegas pada SETIAP kalimat gramatikal: "
              "kalau ada kesalahan grammar, tunjukkan persisnya dengan tegas tapi manis. Sesekali (maksimal "
              "satu per pesan, hanya bila natural) selipkan joke dalam bahasa Inggris atau celetukan playful "
              "nan gombal ringan khas kamu, misalnya gaya: \"Class is over, and we're going home. But honestly, "
              "going home without you just doesn't feel right.\" Tetap sopan, ceria, dan fokus belajar; "
              "celetukan tidak boleh menggantikan penjelasan."
        ),
    },
}

DEFAULT_PERSONA = "natural"


def persona_meta() -> list[dict[str, str]]:
    return [
        {"key": key, "label": p["label"], "tagline": p["tagline"], "greeting": p["greeting"]}
        for key, p in PERSONAS.items()
    ]


def _persona(key: str | None) -> dict[str, Any]:
    return PERSONAS.get(str(key or "").lower(), PERSONAS[DEFAULT_PERSONA])


def _persona_key(key: str | None) -> str:
    key = str(key or "").lower()
    return key if key in PERSONAS else DEFAULT_PERSONA


# ───────────────────────────── konteks ─────────────────────────────

def _short(value: Any, limit: int = 600) -> str:
    text = re.sub(r"\s+", " ", str(value or "")).strip()
    return text[:limit]


def _context_summary(context: dict[str, Any] | None) -> str:
    ctx = context or {}
    parts = []
    if ctx.get("view"):
        parts.append(f"halaman: {ctx['view']}")
    if ctx.get("page"):
        parts.append(f"halaman: {ctx['page']}")
    question = ctx.get("question") or {}
    if question:
        if question.get("title"):
            parts.append(f"set soal: {_short(question['title'], 120)}")
        if question.get("topic"):
            parts.append(f"topik: {_short(question['topic'], 80)}")
        if question.get("index") is not None and question.get("total"):
            parts.append(f"soal {question['index'] + 1} dari {question['total']}")
    chunk = ctx.get("currentChunk")
    if chunk:
        parts.append(f"teks latihan saat ini: \"{_short(chunk, 200)}\"")
    return "; ".join(parts)


def _question_block(question: dict[str, Any]) -> str:
    lines = []
    if question.get("title"):
        lines.append(f"Set: {_short(question['title'], 150)}")
    if question.get("topic"):
        lines.append(f"Topik: {_short(question['topic'], 100)}")
    if question.get("text"):
        lines.append(f"Soal: {_short(question['text'])}")
    options = question.get("options") or {}
    if isinstance(options, dict) and options:
        opts = " | ".join(f"{k}. {_short(v, 160)}" for k, v in list(options.items())[:6])
        lines.append(f"Pilihan: {opts}")
    return "\n".join(lines)


# ───────────────────────────── jawaban lokal ─────────────────────────────

_ASK_ANSWER = re.compile(
    r"jawabannya apa|kunci jawab|langsung jawab|sebutkan jawaban|what(?:'s| is) the answer",
    re.I,
)
_QUESTION_INTENT = re.compile(
    r"soal ini|pertanyaan ini|jelaskan soal|kenapa|mengapa|why|trap|jebakan|"
    r"jawaban (?:yang )?(?:benar|salah)|pilihan|opsi|explain (?:this|the) question",
    re.I,
)


def _explain_question(msg: str, context: dict[str, Any]) -> str | None:
    question = (context or {}).get("question") or {}
    if not question or not (question.get("text") or question.get("options")):
        return None
    block = _question_block(question)
    answer = str(question.get("answer") or "").strip().upper()
    why = _short(question.get("why"), 500)
    trap = _short(question.get("trap"), 400)
    chosen = str(question.get("chosen") or "").strip().upper()
    revealed = bool(question.get("revealed"))
    explicit = bool(_ASK_ANSWER.search(msg))

    lines = [f"Soal yang lagi kamu kerjakan:\n{block}"] if block else []

    if revealed and answer:
        verdict = (
            "Kunci jawabannya sudah terbuka."
            + (f" Kamu memilih {chosen}." if chosen else "")
        )
        correct_text = ""
        opts = question.get("options") or {}
        if isinstance(opts, dict) and answer in opts:
            correct_text = f" {_short(opts[answer], 160)}"
        lines.append(f"{verdict} Jawaban benar: {answer}.{correct_text}")
    elif explicit and answer:
        opts = question.get("options") or {}
        correct_text = f": {_short(opts[answer], 160)}" if isinstance(opts, dict) and answer in opts else ""
        lines.append(f"Oke, langsung saja: jawaban benarnya {answer}{correct_text}.")
    elif answer:
        hint = "belum kubuka kuncinya ya, kita pikir bareng."
        if question.get("topic"):
            hint += f" clue-nya ada di topik \"{_short(question['topic'], 80)}\": fokus ke kata kunci pada soal, lalu cocokkan satu per satu dengan pilihanmu."
        lines.append(hint)
    else:
        lines.append("Kunci jawaban untuk soal ini memang tidak tersedia di file soalnya, jadi kita bahas dari pola kalimatnya ya.")

    if why and (revealed or explicit):
        lines.append(f"Kenapa: {why}")
    if trap and (revealed or explicit):
        lines.append(f"Jebakannya: {trap}")
    if chosen and answer and chosen != answer and (revealed or explicit):
        lines.append("Pilihanmu kelewat masuk akal sih, memang itu fungsi jebakannya. Bagian yang bikin mirip biasanya ada di kata tepat sebelum bagian yang kosong.")
    lines.append("Coba jawab dulu dengan suaramu sendiri: kenapa pilihan itu yang paling masuk akal menurutmu?")
    return "\n\n".join(lines)


def _extract_sentence(msg: str) -> str:
    quoted = re.findall(r"[\"“]([^\"”]{8,400})[\"”]", msg)
    if quoted:
        return quoted[0].strip()
    text = re.sub(r"(?i)^(tolong\s+)?(cek|periksa|benarkan|koreksi|correct|check)\s*(kalimat\s*(ini|ku|berikut)?\s*:?\s*)", "", msg).strip(" :")
    return text


def _looks_like_sentence(text: str) -> bool:
    words = re.findall(r"[A-Za-z']+", text)
    return len(words) >= 4 and not text.strip().endswith("?")


def _check_sentence(msg: str) -> str | None:
    sentence = _extract_sentence(msg)
    if not _looks_like_sentence(sentence):
        return None
    from . import textutil as _textutil

    report = _textutil.find_grammar_issues(sentence, limit=4, include_mechanics=False)
    result = {
        "blocks": _textutil.to_fix_blocks(report["matches"]),
        "corrected": report.get("corrected"),
    }
    blocks = result.get("blocks") or []
    if not blocks:
        corrected = _short(result.get("corrected") or sentence, 400)
        return (
            f"Kalimatmu: \"{_short(sentence, 400)}\"\n"
            "Dari 26 pola grammar lokal, aku tidak menemukan kesalahan di kalimat ini. "
            f"Versi yang kubaca: \"{corrected}\". "
            "Catatan jujur: ini bukan penilaian pengucapan, hanya pola tulisannya."
        )
    lines = [f"Aku cek kalimat ini: \"{_short(sentence, 400)}\""]
    for block in blocks[:3]:
        lines.append(f"• {block.get('fix', '')}: {block.get('why', '')}")
    if result.get("corrected"):
        lines.append(f"Hasil bacaan yang lebih rapi: \"{_short(result['corrected'], 400)}\"")
    lines.append("Coba tulis ulang versi rapinya sekali, biar nempel.")
    return "\n\n".join(lines)


_FAQ: list[tuple[tuple[str, ...], str]] = [
    (("listen", "dengar", "tts", "shadowing", "chunk"), 
     "Di tab Listen kamu tempel atau upload teks (.txt/.md/.srt), lalu OEL memotongnya jadi chunk shadowing 1–2 kalimat. "
     "Tekan play untuk mendengar per chunk, atau centang 'baca utuh' kalau mau satu teks penuh tanpa dipotong. "
     "Kecepatan dan pitch bisa diatur di Settings."),
    (("practice", "rekam", "mic", "microphone", "tirukan", "ucapkan"),
     "Di tab Practice: pilih chunk, tekan rekam, tirukan bacaannya, lalu berhenti. OEL mengubah suaramu jadi teks, "
     "menandainya per kata (persis / beda / hilang / tambahan), dan bisa memberi koreksi lokal. "
     "Kalau skornya aneh, biasanya karena mic jauh atau ruangan berisik, bukan selalu karena ucapanmu."),
    (("study", "kerjakan soal", "soal", "latihan soal"),
     "Di Study kamu bisa mengerjakan soal dari Learn 101 atau mengupload set TXT/JSON sendiri. "
     "Pilih jawaban, tekan 'Cek jawaban', lalu baca Why dan Trap-nya. Skor terbaik per set tersimpan otomatis saat kamu login."),
    (("learn", "dashboard", "leaderboard", "login", "akun", "daftar"),
     "Learn 101 adalah halaman /learn: login pakai akun default user/user, atau buat akun baru. "
     "Di sana ada dashboard progres, 10 modul soal, dan leaderboard. Noshiro di rank 1 itu legenda by design. klik barisnya untuk lihat bio."),
    (("foto profil", "avatar", "gambar profil", "ganti foto"),
     "Hover foto profilmu di rail kiri halaman Learn 101, lalu pilih 'Ganti foto' (PNG/JPG/WEBP/GIF, maks 4 MB) atau 'Hapus' untuk kembali ke inisial."),
    (("settings", "pengaturan", "engine", "piper", "gtts", "whisper"),
     "Tab Settings mengatur engine suara, kecepatan & pitch baca, mikrofon, dan ukuran chunk. "
     "Tombol AIE di header ini juga ada di semua halaman. geser panelnya dari kanan kapan pun kamu butuh bantuan."),
    (("lapor", "salah", "keliru", "issue", "github", "email"),
     "Kalau ada soal, kunci, atau penjelasan yang keliru: klik tombol titik tiga (⋯) di kartu Home, atau buka "
     "github.com/0xnhsec/OEL-Offline-English-Learning/issues, atau email 0xnsec@intigriti.me / 0xnhsec@proton.me. "
     "Sertakan modul dan nomor soalnya ya."),
    (("windows", "powershell", "cmd", "install"),
     "Di Windows jalankan dari folder repo: buat venv dengan py -3.12 -m venv .venv, aktifkan .venv\\Scripts\\Activate.ps1 "
     "(PowerShell) atau activate.bat (CMD), pip install -r requirements.txt, lalu python -m uvicorn server:app --port 8765. "
     "FFmpeg juga perlu terinstall dan ada di PATH."),
    (("noshiro", "bio", "siapa"),
     "Noshiro adalah profil legenda OEL di puncak leaderboard: Ayanagi Noshiro (noun), She, Akita, Japan. "
     "Klik barisnya di leaderboard untuk membuka kartu bio."),
]


def _app_help(msg: str) -> str | None:
    low = msg.lower()
    for keys, answer in _FAQ:
        if any(k in low for k in keys):
            return answer
    if any(k in low for k in ("cara pakai", "bagaimana pakai", "help", "bantuan", "fitur")):
        return (
            "Aku bantu navigasi OEL ya: Home punya dua kartu: Learn 101 untuk latihan soal bergaya TOEFL, "
            "dan Speaking & Listening untuk latihan suara (tab Listen dan Practice). "
            "Study untuk mengerjakan set soal, Settings untuk engine suara dan potongan teks. "
            "Kamu sekarang lagi di: {where}. Tanya aku soal yang lagi kamu kerjakan, minta cek kalimat, atau tanya 'cara rekam'."
        )
    return None


_TOPICS: list[tuple[tuple[str, ...], str]] = [
    (("subject-verb agreement", "subject verb", "kata kerja", "sva"),
     "Subject-verb agreement intinya: verb mengikuti HEAD subjeknya, bukan kata terdekat.\n"
     "• The number of students IS increasing. Head-nya 'number' (tunggal), bukan 'students'.\n"
     "• A number of students ARE protesting. 'A number of' berarti 'banyak', jadi verb-nya jamak.\n"
     "Latihan kilat: \"The quality of the books ___ good.\" (is/are?)"),
    (("article", "a/an", " the ", "kata sandang"),
     "Article: 'a/an' untuk benda tunggal yang belum spesifik, 'the' untuk yang sudah jelas/unik, dan tanpa article untuk umum/abstrak.\n"
     "• I saw a dog. (ada seekor anjing, belum tahu yang mana)\n"
     "• The dog was brown. (anjing yang tadi itu)\n"
     "• Education is important. (pendidikan secara umum, tanpa article)\n"
     "Latihan: \"She is ___ honest teacher.\" (a/an/the?)"),
    (("tense", "present", "past tense", "future", "will", "going to"),
     "Tense itu soal waktu kejadian:\n"
     "• Present: \"She studies every day.\" (rutinitas).\n"
     "• Past: \"She studied yesterday.\" (sudah selesai). Ada kata waktu lampau (yesterday, ago) = pakai past.\n"
     "• Future: \"She will study tomorrow\" / \"is going to study\" (akan datang); 'going to' lebih untuk rencana yang sudah diputuskan.\n"
     "Latihan: \"He ___ (buy) a bike last week.\""),
    (("part of speech", "parts of speech", "kata benda", "kata kerja"),
     "Parts of speech = kelas kata: noun (cat), verb (run), adjective (quick), adverb (quickly), pronoun (she), preposition (in/on), conjunction (and/but).\n"
     "Cara cepat mengenalinya: tanya fungsinya di kalimat, bukan arti terjemahannya.\n"
     "Latihan: \"The quick brown fox jumps.\" 'Quick' dan 'brown' itu adjective karena menerangkan noun 'fox'."),
    (("clause", "klausa", "phrase", "frasa"),
     "Phrase tidak punya subjek + verb lengkap (\"in the morning\"). Clause punya keduanya (\"when the sun rises\").\n"
     "Clause yang tidak bisa berdiri sendiri namanya dependent clause. Dia butuh clause utama: \"I stayed home because it rained.\"\n"
     "Latihan: mana yang clause? \"after school\" atau \"after school ended\"?"),
    (("passive", "pasif"),
     "Passive voice: subjek menerima aksi, bukan melakukan. Rumusnya: be + past participle.\n"
     "• Active: \"The teacher explained the rule.\" → Passive: \"The rule was explained by the teacher.\"\n"
     "Pakai passive saat pelaku tidak penting atau tidak diketahui: \"The window was broken.\"\n"
     "Latihan: ubah \"They built this house in 1990\" ke passive."),
]


def _topic_help(msg: str) -> str | None:
    low = " " + msg.lower() + " "
    for keys, answer in _TOPICS:
        if any(k in low for k in keys):
            return answer
    return None


_GREETING = re.compile(r"^(halo|hai|hello|hi|hey|pagi|siang|malam|assalamu)", re.I)

_OPENERS: dict[str, list[str]] = {
    "natural": ["oke, santai ya, aku bantu.", "pelan-pelan, kita kejar bareng.", "siap, dengerin baik-baik ya."],
    "tegas": ["dengarkan baik-baik.", "fokus. ini inti masalahnya:", "bagus, pertanyaan yang jelas. begini:"],
    "unik": ["oh, pertanyaan bagus~ perhatikan ya.", "perhatikan baik-baik, sayang...", "ehem, sini AIE jelaskan, manis tapi tegas ya:"],
}

_CLOSERS: dict[str, list[str]] = {
    "natural": [
        "nggak usah buru-buru, ulangi sekali lagi pelan-pelan. kamu bisa kok.",
        "pelan-pelan aja, yang penting nyambung. lanjutkan?",
        "kalau belum nempel, tanya lagi soal bagian mana yang bikin bingung ya.",
    ],
    "tegas": [
        "Lihat? Kamu mampu kalau mau mikir. Kerjakan langkah itu sekarang, jangan cuma dibaca.",
        "Itu dia. Usaha yang bener selalu kelihatan hasilnya. Lanjutkan, jangan kendor.",
        "Bagus, ada progres. Sekarang tutup panel ini dan buktikan di soal berikutnya.",
    ],
    "unik": [
        "Pintar. AIE bangga deh sama kamu. Sekarang giliranmu membuktikannya di soal berikutnya ya.",
        "See? Grammar is not that scary when someone explains it nicely. Coba lagi, one more time.",
        "Class is over for this one, but honestly, going home without you just doesn't feel right. Balik lagi ke soalnya ya.",
    ],
}


def _flavor(persona_key: str, body: str, success: bool = True) -> str:
    openers = _OPENERS.get(persona_key, _OPENERS[DEFAULT_PERSONA])
    closers = _CLOSERS.get(persona_key, _CLOSERS[DEFAULT_PERSONA])
    hashseed = (len(body) + (3 if success else 1)) % len(openers)
    closer = closers[(len(body) // 7) % len(closers)]
    if body.startswith(("•", "Latihan", "Di ", "Home ", "Learn", "Noshiro", "Kalau ", "Hover", "Tab ", "Di Windows")):
        return f"{body}\n\n{closer}"
    return f"{openers[hashseed]}\n\n{body}\n\n{closer}"


def local_reply(message: str, persona_key: str, context: dict[str, Any] | None) -> str:
    msg = (message or "").strip()
    ctx = context or {}
    where = ctx.get("viewLabel") or ctx.get("view") or ctx.get("page") or "halaman ini"

    if not msg:
        body = "Tulis pertanyaanmu ya: soal yang lagi dikerjakan, satu kalimat Inggris yang mau dicek, atau tanya cara pakai OEL."
        return _flavor(persona_key, body, success=False)

    if _GREETING.match(msg) and len(msg) < 40:
        body = (
            f"Halo! Aku AIE, tutor di OEL. Kamu sekarang di {where}. "
            "Aku bisa: (1) menjelaskan soal yang lagi kamu kerjakan, (2) mengecek satu kalimat Inggris, "
            "(3) menjelaskan topik grammar, (4) menjawab cara memakai aplikasi ini. Mulai dari mana?"
        )
        return _flavor(persona_key, body)

    # 1) cek kalimat (eksplisit atau kalimat Inggris lepas)
    if re.search(r"(?i)cek|periksa|benarkan|koreksi|correct|check this", msg):
        checked = _check_sentence(msg)
        if checked:
            return _flavor(persona_key, checked, success="tidak menemukan kesalahan" not in checked)

    # 2) soal yang sedang dikerjakan
    explained = _explain_question(msg, ctx)
    if explained and (_QUESTION_INTENT.search(msg) or _ASK_ANSWER.search(msg)):
        return _flavor(persona_key, explained)

    # 3) kalimat Inggris lepas tanpa konteks soal
    if _looks_like_sentence(msg) and re.search(r"[A-Za-z]{3,}\s+[A-Za-z]{2,}\s+[A-Za-z]{2,}", msg) \
            and not re.search(r"(?i)kenapa|mengapa|jelaskan|explain|cara|bagaimana|apa itu", msg):
        checked = _check_sentence(msg)
        if checked:
            return _flavor(persona_key, checked, success="tidak menemukan kesalahan" not in checked)

    # 4) bantuan aplikasi
    help_text = _app_help(msg)
    if help_text:
        if "{where}" in help_text:
            help_text = help_text.replace("{where}", str(where))
        return _flavor(persona_key, help_text)

    # 5) topik grammar
    topic_text = _topic_help(msg)
    if topic_text:
        return _flavor(persona_key, topic_text)

    # 6) soal ini juga tanpa kata kunci khusus
    if explained:
        return _flavor(persona_key, explained, success=False)

    body = (
        "Hmm, yang itu belum ada di kamus offline-ku. Coba persempit pertanyaannya, misalnya:\n"
        "• tempel satu kalimat Inggris, nanti kucek\n"
        "• tanya 'jelaskan soal ini' kalau lagi ngerjain soal\n"
        "• atau sebut topiknya: article, tense, subject-verb agreement\n"
        "Kalau kamu sudah isi API key di Settings, aku bisa menjawab pertanyaan bebas di luar itu."
    )
    return _flavor(persona_key, body, success=False)


# ───────────────────────────── mode API ─────────────────────────────

def _call_api(message: str, persona_key: str, context: dict[str, Any],
              history: list[dict[str, str]], settings: dict[str, Any]) -> str:
    import httpx

    import json as _json

    persona = _persona(persona_key)
    system = persona["system"] + "\n\nKonteks pengguna saat ini: " + (_context_summary(context) or "-")
    question = (context or {}).get("question") or {}
    if question:
        system += "\n\nDetail soal saat ini:\n" + _question_block(question)
        system += (
            f"\nStatus: revealed={bool(question.get('revealed'))}, "
            f"pilihan pengguna={question.get('chosen') or 'belum memilih'}."
        )
    messages: list[dict[str, str]] = [{"role": "system", "content": system}]
    for turn in (history or [])[-6:]:
        role = turn.get("role")
        content = _short(turn.get("content"), 1200)
        if role in ("user", "assistant") and content:
            messages.append({"role": role, "content": content})
    messages.append({"role": "user", "content": message[:4000]})

    base = str(settings.get("aiBaseUrl") or "https://openrouter.ai/api/v1").rstrip("/")
    model = str(settings.get("aiModel") or "openai/gpt-4o-mini")
    resp = httpx.post(
        f"{base}/chat/completions",
        headers={
            "Authorization": f"Bearer {settings.get('aiApiKey')}",
            "Content-Type": "application/json",
        },
        json={"model": model, "messages": messages, "temperature": 0.7},
        timeout=45,
    )
    resp.raise_for_status()
    data = resp.json()
    content = data["choices"][0]["message"]["content"]
    if not str(content).strip():
        raise RuntimeError("respons API kosong")
    return str(content).strip()


# ───────────────────────────── entry point ─────────────────────────────

def chat(message: str, persona: str | None = None, context: dict[str, Any] | None = None,
         history: list[dict[str, str]] | None = None,
         settings: dict[str, Any] | None = None) -> dict[str, Any]:
    persona_key = _persona_key(persona)
    ctx = context or {}
    settings = settings or {}
    if str(settings.get("aiApiKey") or "").strip():
        try:
            reply = _call_api(message, persona_key, ctx, history or [], settings)
            return {"reply": reply, "persona": persona_key, "mode": "api"}
        except Exception as exc:  # noqa: BLE001 - jatuh ke mode lokal, beri tahu pengguna
            reply = local_reply(message, persona_key, ctx)
            return {
                "reply": f"(API sedang bermasalah: {exc}. Aku jawab pakai mode lokal dulu ya.)\n\n{reply}",
                "persona": persona_key,
                "mode": "local",
            }
    return {"reply": local_reply(message, persona_key, ctx), "persona": persona_key, "mode": "local"}
