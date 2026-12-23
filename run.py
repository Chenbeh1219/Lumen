"""Start Lumen:  python run.py

Then the chat opens in your browser. Keep this window open while you use it.
"""
import argparse
import ctypes
import hashlib
import logging
import socket
import sys
import tarfile
import webbrowser

try:
    import httpx
    import uvicorn

    from lumen import config
except ModuleNotFoundError as missing:
    sys.exit(f"Lumen needs the package “{missing.name}”.\n"
             "Double-click “Start Lumen.bat”, which installs everything, or run:\n"
             r"  .venv\Scripts\python.exe -m pip install -r requirements.txt")

SPEECH_URL = "https://huggingface.co/ggerganov/whisper.cpp/resolve/main/" + config.WHISPER_FILE.name
SPEECH_SHA256 = "ae85e4a935d7a567bd102fe55afc16bb595bdb618e11b2fc7591bc08120411bb"
VOICE_PACK = "vits-piper-en_GB-cori-medium"
VOICE_URL = f"https://github.com/k2-fsa/sherpa-onnx/releases/download/tts-models/{VOICE_PACK}.tar.bz2"
VOICE_SHA256 = "49c9a5361bbdd95d7ca9687c4de11e5908481f65e7c7c368960df79949fdac2b"
VOICE_FILES = ("en_GB-cori-medium.onnx", "tokens.txt", "MODEL_CARD")


def download(what, url, sha256, target, without_it):
    """Download a file and check that it is complete and unchanged. Returns True if it worked."""
    print(f"Downloading {what}, only once...")
    target.parent.mkdir(exist_ok=True)
    unfinished = target.with_suffix(".part")
    check = hashlib.sha256()
    try:
        with httpx.stream("GET", url, follow_redirects=True, timeout=30) as response, open(unfinished, "wb") as file:
            response.raise_for_status()
            for block in response.iter_bytes(1 << 20):
                file.write(block)
                check.update(block)
                print(f"\r  {file.tell() / 1e6:.0f} MB", end="", flush=True)
        print()
        if check.hexdigest() != sha256:
            raise OSError("the file is damaged")
        unfinished.replace(target)
        return True
    except (httpx.HTTPError, OSError) as problem:
        unfinished.unlink(missing_ok=True)
        print(f"\nThe download did not work ({problem}). {without_it} Start Lumen again to retry.")
        return False


def get_speech_file():
    if not config.WHISPER_FILE.is_file():
        download("the speech recognition file (190 MB)", SPEECH_URL, SPEECH_SHA256, config.WHISPER_FILE, "You can still type.")


def get_voice():
    """The UK voice. Lumen needs only three files from the package."""
    folder = config.VOICE_FOLDER
    if all((folder / name).is_file() for name in VOICE_FILES):
        return
    pack = folder.with_name("cori.tar.bz2")
    if not download("the UK English voice (67 MB)", VOICE_URL, VOICE_SHA256, pack, "Lumen can still use the voices of your browser."):
        return
    print("Unpacking the voice...")
    folder.mkdir(exist_ok=True)
    with tarfile.open(pack) as files:
        for name in VOICE_FILES:
            unfinished = folder / f"{name}.part"
            unfinished.write_bytes(files.extractfile(f"{VOICE_PACK}/{name}").read())
            unfinished.replace(folder / name)
    pack.unlink()


def is_free(port):
    """Try to use the port, not to connect to it: another program that hangs would not answer."""
    with socket.socket() as test:
        try:
            test.bind((config.HOST, port))
            return True
        except OSError:
            return False


def already_running(port):
    """Is it Lumen that uses this port? Lumen gives its settings at once, but its status can wait for the AI."""
    try:
        reply = httpx.get(f"http://{config.HOST}:{port}/api/settings", timeout=2, trust_env=False)
        return "voice_speed" in reply.json()
    except (httpx.HTTPError, ValueError, TypeError):
        return False


def choose_port(first, how_many=10):
    """The usual port, or the next free one if another program uses it. Also says if Lumen is already running there."""
    for port in range(first, first + how_many):
        if is_free(port):
            return port, False
        if already_running(port):
            return port, True
    sys.exit(f"Other programs are using the ports {first} to {first + how_many - 1}. "
             "Put a line such as LUMEN_PORT=9100 in a file called .env, then try again.")


def when_window_closes(action):
    """Closing the window stops Python at once, without the normal shutdown. Windows allows a few seconds for this."""
    if sys.platform != "win32":
        return None

    @ctypes.WINFUNCTYPE(ctypes.c_int, ctypes.c_uint)
    def closing(event):
        if event == 2:              # CTRL_CLOSE_EVENT
            action()
        return 0                    # then stop as usual
    ctypes.windll.kernel32.SetConsoleCtrlHandler(closing, 1)
    return closing


class Server(uvicorn.Server):
    """Opens the browser when the page is ready."""
    open_browser = True

    async def startup(self, sockets=None):
        await super().startup(sockets=sockets)
        if self.started:
            address = f"http://{config.HOST}:{config.PORT}"
            print(f"\nLumen is ready: {address}\nKeep this window open. Press Ctrl+C here to stop.\n", flush=True)
            if self.open_browser:
                webbrowser.open(address)


def main():
    options = argparse.ArgumentParser(description="Start the Lumen English tutor.")
    options.add_argument("--no-browser", action="store_true", help="do not open the browser")
    chosen = options.parse_args()
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    logging.basicConfig(level=logging.WARNING, format="%(levelname)s: %(message)s")

    port, running = choose_port(config.PORT)
    if running:
        address = f"http://{config.HOST}:{port}"
        print(f"Lumen is already running: {address}")
        if not chosen.no_browser:
            webbrowser.open(address)
        return
    if port != config.PORT:
        print(f"Another program is using port {config.PORT}, so Lumen uses {port} this time.")
        config.PORT = port

    get_speech_file()
    get_voice()
    from lumen import llm
    from lumen.server import create_app
    handler = when_window_closes(llm.free_memory)      # noqa: F841  Windows needs it for as long as Lumen runs
    server = Server(uvicorn.Config(create_app(), host=config.HOST, port=config.PORT, log_level="warning",
                                   timeout_graceful_shutdown=2))
    server.open_browser = not chosen.no_browser
    try:
        server.run()
    except KeyboardInterrupt:
        pass
    print("Lumen has stopped.")


if __name__ == "__main__":
    main()
