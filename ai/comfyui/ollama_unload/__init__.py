"""Unload Ollama's models before every ComfyUI job.

Ollama and ComfyUI share GPU0. When both hold VRAM on it, loading SDXL can hit
an amdgpu page fault ("Memory access fault by GPU") that kills ComfyUI
(2026-12-01). Every POST /prompt (Open WebUI or the ComfyUI UI) first asks
Ollama to drop each loaded model (keep_alive=0) and waits until /api/ps is
empty. Chat reloads the model on its next request (~15 s).

Fails open: if Ollama is unreachable, the job is still queued.
"""
import json
import logging
import os
import time
import urllib.request

from server import PromptServer

OLLAMA = os.environ.get("OLLAMA_URL", "http://ollama:11434")
WAIT_S = 30
log = logging.getLogger("ollama_unload")


def _call(path, body=None, timeout=10):
    data = json.dumps(body).encode() if body is not None else None
    req = urllib.request.Request(OLLAMA + path, data=data,
                                 headers={"Content-Type": "application/json"})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return json.loads(r.read() or b"{}")


def _loaded():
    return [m["name"] for m in _call("/api/ps").get("models", [])]


def unload_ollama(json_data):
    try:
        names = _loaded()
        if not names:
            return json_data
        for n in names:
            _call("/api/generate", {"model": n, "keep_alive": 0}, timeout=WAIT_S)
        deadline = time.time() + WAIT_S
        while _loaded() and time.time() < deadline:
            time.sleep(0.5)
        log.info("[ollama_unload] unloaded %s before job (still loaded: %s)",
                 names, _loaded())
    except Exception as e:  # never block image gen on this
        log.warning("[ollama_unload] skipped: %s", e)
    return json_data


PromptServer.instance.add_on_prompt_handler(unload_ollama)

NODE_CLASS_MAPPINGS = {}
NODE_DISPLAY_NAME_MAPPINGS = {}
