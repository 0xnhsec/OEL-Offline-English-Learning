"""AIE session store: one dedicated JSON database per persona role.

Chat history is kept per persona (Natural / Tegas / Unik) so the three
roleplays never leak into each other:

    aie-db/
      natural.json
      tegas.json
      unik.json

Each file is ``{"persona", "label", "created", "updated", "messages"}``
where a message is ``{"role", "content", "ts", "mode"?, "context"?}``.
The folder is git-ignored: chats are private logs, not source.

Writes are atomic (tmp file + replace) under a process lock, matching the
pattern used by ``eng/accounts.py`` for ``.users.json``.
"""

from __future__ import annotations

import json
import threading
import time
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parent.parent
DB_DIR = ROOT / "aie-db"

_lock = threading.Lock()

# Persona keys/labels are imported lazily to avoid a circular import
# (eng/aie.py does not import this module; server.py wires them together).
_KEYS = ("natural", "tegas", "unik")
_LABELS = {"natural": "Natural", "tegas": "Tegas", "unik": "Unik"}


def normalize(persona: str | None) -> str:
    """Whitelist persona key; anything unknown falls back to 'natural'."""
    key = str(persona or "").strip().lower()
    return key if key in _KEYS else "natural"


def _path(persona: str) -> Path:
    return DB_DIR / f"{normalize(persona)}.json"


def _blank(persona: str) -> dict[str, Any]:
    now = time.time()
    return {
        "persona": normalize(persona),
        "label": _LABELS[normalize(persona)],
        "created": now,
        "updated": now,
        "messages": [],
    }


def load_session(persona: str | None) -> dict[str, Any]:
    """Load one persona's session (creates an empty one on first touch)."""
    key = normalize(persona)
    path = _path(key)
    with _lock:
        if not path.exists():
            data = _blank(key)
            _write_locked(path, data)
            return data
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            return _blank(key)
        data.setdefault("persona", key)
        data.setdefault("label", _LABELS[key])
        data.setdefault("messages", [])
        data.setdefault("created", time.time())
        data.setdefault("updated", data["created"])
        return data


def _write_locked(path: Path, data: dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(data, indent=2, ensure_ascii=False), encoding="utf-8")
    tmp.replace(path)


def append_turn(persona: str | None, user_text: str, ai_text: str,
                mode: str = "local", context: str = "") -> dict[str, Any]:
    """Append one user+assistant exchange to that persona's own session."""
    key = normalize(persona)
    path = _path(key)
    now = time.time()
    with _lock:
        if path.exists():
            try:
                data = json.loads(path.read_text(encoding="utf-8"))
            except (OSError, json.JSONDecodeError):
                data = _blank(key)
        else:
            data = _blank(key)
        messages = data.setdefault("messages", [])
        user_msg: dict[str, Any] = {"role": "user", "content": user_text, "ts": now}
        if context:
            user_msg["context"] = context[:300]
        messages.append(user_msg)
        messages.append({"role": "assistant", "content": ai_text, "ts": now, "mode": mode})
        data["updated"] = now
        data.setdefault("created", now)
        _write_locked(path, data)
        return data


def clear_session(persona: str | None) -> dict[str, Any]:
    """Wipe only this persona's session; other personas are untouched."""
    key = normalize(persona)
    path = _path(key)
    data = _blank(key)
    with _lock:
        _write_locked(path, data)
    return data


def summary(persona: str | None) -> dict[str, Any]:
    data = load_session(persona)
    messages = data.get("messages") or []
    last = messages[-1] if messages else {}
    preview = ""
    if last:
        preview = " ".join(str(last.get("content") or "").split())[:120]
    return {
        "persona": data["persona"],
        "label": data["label"],
        "count": len(messages),
        "created": data.get("created"),
        "updated": data.get("updated"),
        "lastPreview": preview,
    }


def list_sessions() -> list[dict[str, Any]]:
    return [summary(key) for key in _KEYS]


def history_for_api(persona: str | None, limit: int = 10) -> list[dict[str, str]]:
    """Last N user/assistant turns of THIS persona, for API-mode prompts."""
    data = load_session(persona)
    turns = [
        {"role": m.get("role"), "content": str(m.get("content") or "")}
        for m in (data.get("messages") or [])[-limit:]
        if m.get("role") in ("user", "assistant") and str(m.get("content") or "").strip()
    ]
    return turns
