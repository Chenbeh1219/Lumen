"""Checks the UK voice: what it says, how the page gets it, and what happens if something is missing.

    .venv\\Scripts\\python.exe -m unittest tests.test_voice
"""
import hashlib
import io
import sys
import tarfile
import tempfile
import unittest
import warnings
import wave
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
warnings.filterwarnings("ignore", message=".*httpx2.*")
from fastapi.testclient import TestClient  # noqa: E402

import run  # noqa: E402
from lumen import config, voice  # noqa: E402
from lumen.server import create_app  # noqa: E402
from lumen.store import Store  # noqa: E402


class AsSpoken(unittest.TestCase):
    def test_words_with_two_sounds(self):
        for text, spoken in (
            ("Use “for” with a time.", "ewes  for  with a time."), ("People use it.", "People ewes it."), ("How do you use it?", "How do you ewes it?"),
            ("What is the use of this?", "What is the use of this?"), ("It's no use.", "It's no use."), ("I used to swim.", "I used to swim."),
            ("I read it last week.", "I red it last week."), ("Did you read it yesterday?", "Did you read it yesterday?"),
            ("I like to read what I wrote yesterday.", "I like to read what I wrote yesterday."), ("I read every day.", "I read every day."),
            ("Excuse me!", "excuze me!"),
        ):
            with self.subTest(text):
                self.assertEqual(voice.as_spoken(text), spoken)

    def test_money_years_and_titles(self):
        for text, spoken in (
            ("It costs £3.50.", "It costs 3 pounds 50."), ("It is £1.", "It is 1 pound."), ("$1,200", "1,200 dollars"), ("€20.00", "20 euros"),
            ("in 1995", "in 19 95"), ("in 2024.", "in 20 24."), ("in 2005", "in 2005"), ("in 1900", "in 1900"), ("the 1990s", "the 19 nineties"),
            ("the 80s", "the eighties"), ("1250 people", "1250 people"), ("2,019 people", "2,019 people"), ("at 19:30", "at 19:30"),
            ("Dr. Smith’s car", "Dr Smith's car"), ("你好 means hello", "   means hello"),
        ):
            with self.subTest(text):
                self.assertEqual(voice.as_spoken(text), spoken)


class Page(unittest.TestCase):
    """The server, with a stand-in for the voice."""

    def setUp(self):
        self.speaker = mock.Mock(ready=True, say=mock.Mock(return_value=b"RIFF sound"))
        self.store = Store(":memory:")
        self.client = self.enterContext(TestClient(create_app(self.store, mock.Mock(), wake_ai=False, speaker=self.speaker),
                                                   base_url=f"http://127.0.0.1:{config.PORT}"))

    def test_reads_a_sentence(self):
        reply = self.client.post("/api/voice", json={"text": "Hello.", "speed": 0.75})
        self.assertEqual((reply.status_code, reply.headers["content-type"], reply.content), (200, "audio/wav", b"RIFF sound"))
        self.speaker.say.assert_called_once_with("Hello.", 0.75)

    def test_problems_are_explained(self):
        self.speaker.say.side_effect = voice.VoiceError("The UK voice did not start.")
        reply = self.client.post("/api/voice", json={"text": "Hello."})
        self.assertEqual((reply.status_code, reply.json()), (503, {"error": "The UK voice did not start."}))
        self.speaker.say.side_effect = ZeroDivisionError
        with self.assertLogs("lumen", "ERROR"):
            self.assertIn("couldn't read that aloud", self.client.post("/api/voice", json={"text": "Hello."}).json()["error"])
        for body in ({"text": ""}, {"text": "a" * 1001}, {"text": "Hi", "speed": 9}):
            self.assertEqual(self.client.post("/api/voice", json=body).status_code, 422)
        self.assertEqual(self.client.post("/api/voice", json={"text": "Hi"}, headers={"origin": "https://evil.example"}).status_code, 403)

    def test_loads_only_when_it_is_chosen(self):
        self.client.put("/api/settings", json={"voice": "Microsoft David", "level": "B2"})
        self.speaker.load.assert_not_called()
        self.assertEqual(self.client.put("/api/settings", json={"voice": voice.NAME}).json()["voice"], "cori")
        self.client.get("/api/settings")                  # gives the loading a moment
        self.speaker.load.assert_called_once_with()


class Files(unittest.TestCase):
    def setUp(self):
        self.folder = Path(self.enterContext(tempfile.TemporaryDirectory())) / "models" / "cori"
        self.enterContext(mock.patch.object(config, "VOICE_FOLDER", self.folder))
        self.enterContext(mock.patch("builtins.print"))
        self.pack = io.BytesIO()
        with tarfile.open(fileobj=self.pack, mode="w:bz2") as files:
            for name in (*run.VOICE_FILES, "espeak-ng-data/not_needed"):
                item = tarfile.TarInfo(f"{run.VOICE_PACK}/{name}")
                item.size = len(name)
                files.addfile(item, io.BytesIO(name.encode()))

    def download(self, checksum):
        class Reply:
            raise_for_status = staticmethod(lambda: None)
            iter_bytes = staticmethod(lambda size: iter([self.pack.getvalue()]))
        stream = mock.MagicMock()
        stream.return_value.__enter__.return_value = Reply
        with mock.patch.object(run.httpx, "stream", stream), mock.patch.object(run, "VOICE_SHA256", checksum):
            run.get_voice()
        return stream.call_count

    def test_keeps_only_the_files_it_needs(self):
        right = hashlib.sha256(self.pack.getvalue()).hexdigest()
        self.assertEqual(self.download(right), 1)
        self.assertEqual(sorted(file.name for file in self.folder.iterdir()), sorted(run.VOICE_FILES))
        self.assertEqual([file.name for file in self.folder.parent.iterdir()], ["cori"])
        self.assertEqual(self.download(right), 0, "it should not download twice")

    def test_a_changed_file_is_not_used(self):
        self.download("0" * 64)
        self.assertEqual(list(self.folder.parent.iterdir()), [])

    def test_missing_files_are_explained(self):
        speaker = voice.Speaker(self.folder)
        self.assertFalse(speaker.ready)
        with self.assertRaisesRegex(voice.VoiceError, "Start Lumen again to download it"):
            speaker.say("Hello.")


@unittest.skipUnless(voice.Speaker().ready, "the UK voice is not on this PC")
class RealVoice(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.speaker = voice.Speaker()

    def seconds(self, text, speed=1.0):
        with wave.open(io.BytesIO(self.speaker.say(text, speed))) as sound:
            self.assertEqual((sound.getnchannels(), sound.getsampwidth()), (1, 2))
            return sound.getnframes() / sound.getframerate()

    def test_speaks_british_english(self):
        self.assertTrue(1 < self.seconds("Could you say that again, please?") < 5)
        slow, fast = (sum(self.seconds("I will give it back to you tomorrow morning.", speed) for _ in range(3)) for speed in (0.75, 1.15))
        self.assertGreater(slow, fast * 1.3)                    # exactly 1.53, but the voice speaks a little differently each time
        for word, sounds in (("later", "lˈeɪtə"), ("bath", "bˈaθ"), ("schedule", "ʃˈɛdjuːl"), ("can't", "kˈɑːnt")):
            self.assertEqual(self.speaker._sounds(word), sounds)
        for nothing in ("", "…", "你好"):
            self.assertRaises(voice.VoiceError, self.speaker.say, nothing)


if __name__ == "__main__":
    unittest.main()
