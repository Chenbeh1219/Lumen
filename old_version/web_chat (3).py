"""Local web interface for the trained next-word model."""

import argparse
import json
import re
import urllib.parse
import urllib.request
from functools import lru_cache
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from threading import Lock
from urllib.parse import urlsplit

import brain
from next_word_model import NextWordGPT


HERE = Path(__file__).resolve().parent
WEIGHTS = HERE / "next_word_model.json"
WIKIPEDIA_API = "https://en.wikipedia.org/w/api.php"
USER_AGENT = "LumenWordChat/1.0 (local educational chatbot) Python-urllib"
MODEL_LOCK = Lock()
MODEL = None
def classify_request(message):
    """Route common request types before using the small language model."""
    text = message.strip().lower()
    if re.fullmatch(r"(?:hi|hello|hey|good morning|good afternoon|good evening)[!. ]*", text):
        return "greeting"
    creative_patterns = (
        r"\b(write|make up|invent|compose|create)\b.*\b(story|poem|scene|dialogue|verse|song)\b",
        r"\b(continue|finish)\b.*\b(story|poem|scene|dialogue|verse)\b",
        r"\b(generate|write)\b.*\b(text|fiction|creative)\b",
    )
    if any(re.search(pattern, text) for pattern in creative_patterns):
        return "creative"
    return "research"


class ChatHandler(BaseHTTPRequestHandler):
    server_version = "LumenWordChat/1.0"

    def allowed_local_origin(self):
        origin = self.headers.get("Origin")
        if not origin:
            return None
        parsed = urlsplit(origin)
        if parsed.scheme == "http" and parsed.hostname in {"localhost", "127.0.0.1", "::1"}:
            return origin
        return None

    def send_bytes(self, content, content_type, status=200):
        encoded = content.encode("utf-8") if isinstance(content, str) else content
        self.send_response(status)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(encoded)))
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Cache-Control", "no-store")
        origin = self.allowed_local_origin()
        if origin:
            self.send_header("Access-Control-Allow-Origin", origin)
            self.send_header("Access-Control-Allow-Methods", "GET, POST, OPTIONS")
            self.send_header("Access-Control-Allow-Headers", "Content-Type")
            self.send_header("Vary", "Origin")
        self.end_headers()
        self.wfile.write(encoded)

    def send_json(self, payload, status=200):
        self.send_bytes(json.dumps(payload, ensure_ascii=False), "application/json; charset=utf-8", status)

    def do_OPTIONS(self):
        origin = self.allowed_local_origin()
        if not origin:
            self.send_bytes("Origin not allowed", "text/plain; charset=utf-8", 403)
            return
        self.send_response(204)
        self.send_header("Access-Control-Allow-Origin", origin)
        self.send_header("Access-Control-Allow-Methods", "GET, POST, OPTIONS")
        self.send_header("Access-Control-Allow-Headers", "Content-Type")
        self.send_header("Access-Control-Max-Age", "600")
        self.send_header("Vary", "Origin")
        self.end_headers()

    def do_GET(self):
        route = urlsplit(self.path).path
        static_files = {
            "/": ("index.html", "text/html; charset=utf-8"),
            "/index.html": ("index.html", "text/html; charset=utf-8"),
            "/style.css": ("style.css", "text/css; charset=utf-8"),
            "/app.js": ("app.js", "text/javascript; charset=utf-8"),
        }
        if route == "/api/status":
            self.send_json({"ready": MODEL is not None, "model": "Shakespeare and Alice next-token model"})
            return
        item = static_files.get(route)
        if item is None:
            self.send_bytes("Not found", "text/plain; charset=utf-8", 404)
            return
        filename, content_type = item
        self.send_bytes((HERE / filename).read_bytes(), content_type)

    def do_POST(self):
        if urlsplit(self.path).path != "/api/chat":
            self.send_json({"error": "Unknown endpoint."}, 404)
            return
        try:
            length = int(self.headers.get("Content-Length", "0"))
            if length < 1 or length > 60000:
                self.send_json({"error": "Please send a shorter message."}, 413)
                return
            body = json.loads(self.rfile.read(length).decode("utf-8"))
            question = str(body.get("message", "")).strip()
            if not question:
                self.send_json({"error": "Type a message first."}, 400)
                return
            if len(question) > 420:
                self.send_json({"error": "Please keep messages under 420 characters."}, 400)
                return

            if "application/json" not in self.headers.get("Content-Type", ""):
                self.send_json({"error": "Expected JSON."}, 415)
                return
            history = [
                {"role": item.get("role"), "text": str(item.get("text", ""))[:2000]}
                for item in body.get("history", [])[-8:]
                if isinstance(item, dict) and item.get("text")
            ]
            online = bool(body.get("online", True))
            if classify_request(question) == "creative" and not (online and brain.has_gemini()):
                with MODEL_LOCK:
                    story = MODEL.generate(question, count=20, temperature=0.82)
                self.send_json({"answer": "(Experimental tiny model, not factual)\n" + story, "sources": []})
            else:
                self.send_json(brain.answer(question, history, online))
        except (UnicodeDecodeError, json.JSONDecodeError, ValueError):
            self.send_json({"error": "I couldn't read that message. Please try again."}, 400)
        except BrokenPipeError:
            pass
        except Exception:
            self.send_json({"error": "The chat request failed. Please try again."}, 500)

    def log_message(self, format_string, *args):
        # Keep logs concise and avoid printing chat text.
        print(f"[{self.log_date_time_string()}] {format_string % args}", flush=True)


def main():
    parser = argparse.ArgumentParser(description="Run the local Lumen Word Chat website.")
    parser.add_argument("--port", type=int, default=8765)
    args = parser.parse_args()

    global MODEL
    if not WEIGHTS.exists():
        raise SystemExit(f"Model weights not found: {WEIGHTS}\nRun next_word_model.py first.")
    MODEL = NextWordGPT.load_weights(WEIGHTS)

    address = ("127.0.0.1", args.port)
    server = ThreadingHTTPServer(address, ChatHandler)
    print(f"Lumen Word Chat is ready at http://{address[0]}:{address[1]}/", flush=True)
    print("This prototype listens only on this computer.", flush=True)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("\nStopping Lumen Word Chat.", flush=True)
    finally:
        server.server_close()


if __name__ == "__main__":
    main()
