"""Turns speech into text with Whisper, on this PC. The recording is never saved or sent anywhere."""
import io
import os
import re
import threading
import wave

import numpy as np

from . import config

RATE = 16000
SHORTEST, LONGEST = 0.4, 120      # seconds
QUIET = 0.004                     # below this there is no real speech
UNSURE = 0.55                     # below this the words are probably wrong

# What Whisper sometimes writes when it hears only noise
NOISE = re.compile(r"^(thanks? (you )?(for|so) (watching|much).*|please subscribe.*|you|bye\.?|\.+|)$", re.I)


class SpeechError(Exception):
    """A problem with the recording. The text is written for the user."""


class Listener:
    def __init__(self, file=config.WHISPER_FILE):
        self._file = file
        self._model = None
        self._lock = threading.Lock()

    @property
    def ready(self):
        return self._file.is_file()

    def _load(self):
        if not self.ready:
            raise SpeechError("The speech file is missing, so I can't listen yet. "
                              "Close Lumen and start it again to download it.")
        if self._model is None:
            from pywhispercpp.model import Model
            self._model = Model(str(self._file), n_threads=min(8, os.cpu_count() or 4), redirect_whispercpp_logs_to=None,
                                print_progress=False, print_realtime=False)
        return self._model

    @staticmethod
    def _window(seconds):
        """Whisper normally reads 30 seconds (1500 steps) even for a short sentence. Reading only
        what was recorded, plus a little extra, gives the same words much faster."""
        return min(1500, int(seconds * 50) + 128)

    @staticmethod
    def _samples(recording):
        try:
            with wave.open(io.BytesIO(recording)) as sound:
                if (sound.getnchannels(), sound.getsampwidth(), sound.getframerate()) != (1, 2, RATE):
                    raise SpeechError("I can't read this kind of recording. Please reload the page and try again.")
                samples = np.frombuffer(sound.readframes(sound.getnframes()), dtype=np.int16)
        except (wave.Error, EOFError):
            raise SpeechError("The recording was damaged. Please try again.") from None
        return samples.astype(np.float32) / 32768

    def hear(self, recording, language="en"):
        """Return {"text", "sure"}. "sure" is False when the words should be checked first."""
        samples = self._samples(recording)
        seconds = len(samples) / RATE
        if seconds < SHORTEST:
            raise SpeechError("That was too short. Click the microphone, speak, and click it again when you finish.")
        if seconds > LONGEST:
            raise SpeechError("That recording is too long. Please keep it under two minutes.")
        # Loudness of the loudest half second, so a pause at the start does not matter
        size = RATE // 2
        loudest = max(float(np.sqrt(np.mean(samples[i:i + size] ** 2))) for i in range(0, len(samples), size))
        if loudest < QUIET:
            raise SpeechError("I couldn't hear anything. Check that the right microphone is on, then try again.")
        with self._lock:                                  # one recording at a time
            segments = self._load().transcribe(samples, language=language, no_context=True, extract_probability=True,
                                               audio_ctx=self._window(seconds))
        words = " ".join(re.sub(r"\[[^\]]*\]|\([^)]*\)|\*[^*]*\*|♪", "", part.text).strip() for part in segments)
        words = re.sub(r"\s+", " ", words).strip()
        if NOISE.match(words):
            raise SpeechError("I couldn't understand that. Please speak a little closer to the microphone.")
        chances = [part.probability for part in segments if part.probability == part.probability]
        return {"text": words, "sure": not chances or float(np.mean(chances)) >= UNSURE}
