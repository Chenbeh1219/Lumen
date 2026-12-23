"""Talks to the AI model that Ollama runs on this PC."""
import json
import os
import shutil
import subprocess
import time
from pathlib import Path

import httpx

from . import config

KEEP_LOADED = "10m"    # keep the model in memory between messages, so replies start fast


class AIError(Exception):
    """A problem with the local AI. The text is written for the user, not for a log."""


def _client(read_seconds=120):
    # trust_env=False: a VPN or proxy must not get in the way of a local address
    return httpx.AsyncClient(
        base_url=config.OLLAMA_URL, trust_env=False,
        timeout=httpx.Timeout(10, connect=3, read=read_seconds))


def _explain(status, detail):
    """Turn an error from Ollama into something the user can act on."""
    low = detail.lower()
    if status == 404:
        return AIError(f"The AI model {config.MODEL} is not on this PC yet. "
                       f"In a terminal, run: ollama pull {config.MODEL}")
    if "memory" in low or "cuda" in low or "allocate" in low:
        return AIError("Your PC does not have enough free memory for the AI right now. "
                       "Close games or other big apps, then try again.")
    return AIError(f"The local AI had a problem (error {status}). Please try again.")


async def _chat(messages, *, temperature, max_tokens, schema=None):
    """Yield pieces of the model's reply as they arrive."""
    body = {
        "model": config.MODEL,
        "messages": messages,
        "stream": True,
        "think": False,
        "keep_alive": KEEP_LOADED,
        "options": {"temperature": temperature, "top_p": 0.8, "top_k": 20,
                    "num_ctx": config.CONTEXT_TOKENS, "num_predict": max_tokens},
    }
    if schema:
        body["format"] = schema
    try:
        async with _client() as client:
            async with client.stream("POST", "/api/chat", json=body) as response:
                if response.status_code != 200:
                    detail = (await response.aread()).decode("utf-8", "replace")
                    raise _explain(response.status_code, detail)
                async for line in response.aiter_lines():
                    if not line.strip():
                        continue
                    data = json.loads(line)
                    if data.get("error"):
                        raise _explain(500, str(data["error"]))
                    piece = data.get("message", {}).get("content", "")
                    if piece:
                        yield piece
                    if data.get("done"):
                        return
    except httpx.ConnectError:
        raise AIError("The local AI is not running. Open Ollama from the Start menu, "
                      "then try again.") from None
    except httpx.TimeoutException:
        raise AIError("The AI took too long to answer. Close games or other big apps, "
                      "then try again.") from None
    except httpx.HTTPError:
        raise AIError("The connection to the local AI was cut. Please try again.") from None
    except json.JSONDecodeError:
        raise AIError("The local AI sent a reply I could not read. Please try again.") from None


async def stream_text(messages, *, temperature=0.6, max_tokens=500):
    async for piece in _chat(messages, temperature=temperature, max_tokens=max_tokens):
        yield piece


async def ask_json(messages, schema, *, max_tokens=400, temperature=0):
    """Ask for an answer that follows a JSON schema. Tries again once if it was cut off."""
    for limit in (max_tokens, max_tokens * 2):
        text = "".join([piece async for piece in _chat(
            messages, temperature=temperature, max_tokens=limit, schema=schema)])
        try:
            return json.loads(text)
        except json.JSONDecodeError:
            continue
    raise AIError("The AI's reply was incomplete. Please try again.")


async def status():
    """Is Ollama running, and does it have the model we need?"""
    try:
        async with _client(read_seconds=5) as client:
            tags = (await client.get("/api/tags")).json().get("models", [])
    except (httpx.HTTPError, ValueError):
        return {"running": False, "model_ready": False, "model": config.MODEL}
    names = {item.get("name", "") for item in tags}
    wanted = config.MODEL if ":" in config.MODEL else f"{config.MODEL}:latest"
    return {"running": True, "model_ready": wanted in names, "model": config.MODEL}


async def warm_up():
    """Load the model into memory before the first message."""
    body = {"model": config.MODEL, "messages": [], "keep_alive": KEEP_LOADED,
            "options": {"num_ctx": config.CONTEXT_TOKENS}}
    try:
        async with _client(read_seconds=180) as client:
            return (await client.post("/api/chat", json=body)).status_code == 200
    except httpx.HTTPError:
        return False


def free_memory():
    """Give the graphics memory back when Lumen closes, for example to a game."""
    try:
        httpx.post(f"{config.OLLAMA_URL}/api/generate", json={"model": config.MODEL, "keep_alive": 0}, timeout=3, trust_env=False)
    except httpx.HTTPError:
        pass


def is_running():
    try:
        return httpx.get(f"{config.OLLAMA_URL}/api/version", timeout=2, trust_env=False).is_success
    except httpx.HTTPError:
        return False


def start_ollama(wait_seconds=25):
    """Start Ollama in the background if it is installed but not running."""
    if is_running():
        return True
    usual_place = Path(os.getenv("LOCALAPPDATA", "")) / "Programs" / "Ollama" / "ollama.exe"
    program = shutil.which("ollama") or (str(usual_place) if usual_place.is_file() else None)
    if not program:
        return False
    subprocess.Popen([program, "serve"], stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                     stderr=subprocess.DEVNULL,
                     creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    deadline = time.monotonic() + wait_seconds
    while time.monotonic() < deadline:
        if is_running():
            return True
        time.sleep(0.5)
    return False
