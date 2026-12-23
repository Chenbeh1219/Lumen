"""Settings for Lumen.

Every value can be changed in a file called .env (see .env.example), so nothing
private is ever written in the code.
"""
import os
from pathlib import Path

from dotenv import load_dotenv

VERSION = 3          # the same number is in web/js/api.js. So the page notices if an older Lumen is still running after an update
ROOT = Path(__file__).resolve().parent.parent
load_dotenv(ROOT / ".env")


def _whole_number(name, default):
    raw = os.getenv(name, "").strip()
    if not raw:
        return default
    if not raw.isdigit():
        raise SystemExit(f"{name} in .env must be a whole number, but it is {raw!r}.")
    return int(raw)


# Only this computer can reach the chat page, because it can open apps and files.
HOST = "127.0.0.1"
PORT = _whole_number("LUMEN_PORT", 8765)

OLLAMA_URL = os.getenv("OLLAMA_URL", "").strip().rstrip("/") or "http://127.0.0.1:11434"
MODEL = os.getenv("LUMEN_MODEL", "").strip() or "qwen3.5:4b"

# How much text the model reads at once, in tokens. More needs more graphics memory.
CONTEXT_TOKENS = _whole_number("LUMEN_CONTEXT", 8192)

WEB_DIR = ROOT / "web"
DATA_FILE = ROOT / "data" / "lumen.db"
DICTIONARY_FILE = ROOT / "data" / "dictionary.db"      # made by build_dictionary.py
WHISPER_FILE = ROOT / "models" / "ggml-small-q5_1.bin"
VOICE_FOLDER = ROOT / "models" / "cori"

MAX_MESSAGE = 2000     # characters in one chat message
MAX_WRITING = 6000     # characters in one essay or email
