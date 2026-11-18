"""Local LLM client (Ollama /api/chat). Model via CGIDM_MODEL env var."""
from __future__ import annotations

import json
import os
import re
import urllib.request

OLLAMA_URL = os.getenv("OLLAMA_URL", "http://localhost:11434")
MODEL = os.getenv("CGIDM_MODEL", "qwen3:8b")


def chat(prompt: str, system: str = "", model: str | None = None,
         temperature: float = 0.0, json_mode: bool = True) -> str:
    body = {
        "model": model or MODEL,
        "messages": ([{"role": "system", "content": system}] if system else [])
                    + [{"role": "user", "content": prompt}],
        "stream": False,
        "options": {"temperature": temperature},
    }
    if json_mode:
        body["format"] = "json"
    req = urllib.request.Request(f"{OLLAMA_URL}/api/chat",
                                 data=json.dumps(body).encode(),
                                 headers={"Content-Type": "application/json"})
    with urllib.request.urlopen(req, timeout=600) as r:
        return json.loads(r.read())["message"]["content"]


def chat_json(prompt: str, **kw) -> dict:
    raw = chat(prompt, **kw)
    raw = re.sub(r"<think>.*?</think>", "", raw, flags=re.S).strip()
    m = re.search(r"\{.*\}", raw, flags=re.S)
    return json.loads(m.group(0) if m else raw)
