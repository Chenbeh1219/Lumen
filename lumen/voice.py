"""Reads English aloud with a natural British voice. It runs on this PC, so the text is not sent anywhere.

1. as_spoken() writes the text the way people say it, for example "£3.50" as "3 pounds 50".
2. espeak-ng turns the words into British sounds, for example "later" into "lˈeɪtə".
3. Cori, a voice made from free audiobooks (LibriVox), speaks these sounds.
"""
import ctypes
import io
import re
import threading
import unicodedata
import wave
from pathlib import Path

import numpy as np

from . import config

NAME = "cori"                                        # the "voice" setting for this voice
MODEL, TOKENS = "en_GB-cori-medium.onnx", "tokens.txt"
MONEY = {"£": "pounds", "$": "dollars", "€": "euros"}
TENS = dict(zip("23456789", ("twenties", "thirties", "forties", "fifties", "sixties", "seventies", "eighties", "nineties")))
# The noun "use" ends with the sound of "bus", the verb "use" with the sound of "is"
USE = re.compile(r"((?:\b(?:the|a|no|any|this|its|his|her|their|my|your|our|of|in|for|such|other|another|first|main|new|good|"
                 r"correct|wrong|common|daily|everyday)|'s)\s+)?\buse\b(\s+of\b)?", re.I)
PAST = re.compile(r"\b(?:yesterday|ago|last (?:night|week|month|year|summer|winter|spring|autumn|\w+day))\b", re.I)
READ_NOW = re.compile(r"\b(?:to|did|didn't|do|does|don't|will|won't|can|can't|could|should|must|would|may|might|let's)\b(?:\W+\w+){0,2}\W+read\b", re.I)


class VoiceError(Exception):
    """A problem with reading aloud. The text is written for the user."""


def _money(match):
    sign, whole, cents = match.groups()
    name = MONEY[sign] if whole != "1" else MONEY[sign].rstrip("s")
    return f"{whole} {name}" + (f" {cents}" if cents and cents != "00" else "")


def as_spoken(text):
    """The text as a person would say it. A few words are written like another word with the right sound."""
    text = text.replace("’", "'").replace("…", ".")
    text = re.sub(r"\b(Mr|Mrs|Ms|Dr|St)\.", r"\1", text)
    text = re.sub(r"([£$€])(\d[\d,]*)(?:\.(\d\d))?\b", _money, text)
    text = re.sub(r"\b(1[1-9]|20)?([2-9])0s\b", lambda year: f"{year[1] or ''} {TENS[year[2]]}".strip(), text)       # the 1990s
    text = re.sub(r"\b(1[5-9]|20)([1-9]\d)\b(?![,.:]\d)", r"\1 \2", text)                                           # in 1995
    text = USE.sub(lambda word: word[0] if word[1] or word[2] else "ewes", text)
    text = re.sub(r"\bexcuse me\b", "excuze me", text, flags=re.I)
    if PAST.search(text) and not READ_NOW.search(text):
        text = re.sub(r"\bread\b", "red", text, flags=re.I)
    return re.sub(r"[“”‘\"()\u2e80-\u9fff]", " ", text)


class Speaker:
    def __init__(self, folder=config.VOICE_FOLDER):
        self.folder = folder
        self._voice = self._espeak = None
        self._lock = threading.Lock()                # neither program can do two things at once

    @property
    def ready(self):
        return (self.folder / MODEL).is_file() and (self.folder / TOKENS).is_file()

    def load(self):
        """Takes a few seconds the first time, so Lumen does it early if the user has chosen this voice."""
        with self._lock:
            self._load()

    def _load(self):
        if self._voice:
            return
        if not self.ready:
            raise VoiceError("The UK voice is not on this PC yet. Start Lumen again to download it.")
        try:
            import espeakng_loader
            import sherpa_onnx

            espeak = ctypes.CDLL(espeakng_loader.get_library_path())
            espeak.espeak_Initialize.argtypes = [ctypes.c_int, ctypes.c_int, ctypes.c_char_p, ctypes.c_int]
            espeak.espeak_TextToPhonemes.argtypes = [ctypes.POINTER(ctypes.c_char_p), ctypes.c_int, ctypes.c_int]
            espeak.espeak_TextToPhonemes.restype = ctypes.c_char_p
            data = str(Path(espeakng_loader.get_data_path()).parent).encode()
            # 1 = only return data, 0x8000 = report a problem instead of closing Python. "en" is British English.
            if espeak.espeak_Initialize(1, 0, data, 0x8000) <= 0 or espeak.espeak_SetVoiceByName(b"en") != 0:
                raise RuntimeError("espeak-ng did not start")
            # Calmer than usual (0.667 and 0.8), because single words are clearer then: "think", not "sink"
            vits = sherpa_onnx.OfflineTtsVitsModelConfig(model=str(self.folder / MODEL), tokens=str(self.folder / TOKENS),
                                                         noise_scale=0.4, noise_scale_w=0.5)
            voice = sherpa_onnx.OfflineTts(sherpa_onnx.OfflineTtsConfig(
                model=sherpa_onnx.OfflineTtsModelConfig(vits=vits, num_threads=4, provider="cpu")))
        except (ImportError, OSError, RuntimeError, AttributeError) as problem:
            raise VoiceError("The UK voice did not start. You can choose another voice on the Settings page.") from problem
        self._espeak, self._voice = espeak, voice

    def _sounds(self, text):
        """The sounds of a text. The punctuation stays, because it decides the pauses and the melody."""
        result = ""
        # A mark inside a number, such as 7:30 or 3.5, is not the end of a part
        for part, marks in re.findall(r"((?:[^.,;:!?]|[.,:](?=\d))*)([.,;:!?]*)", as_spoken(text)):
            rest, spoken = ctypes.c_char_p(part.strip().encode()), []
            while rest.value:
                spoken.append(self._espeak.espeak_TextToPhonemes(ctypes.byref(rest), 1, 2).decode())     # UTF-8 in, IPA out
            if words := re.sub(r"\([a-z-]+\)", "", " ".join(spoken)).strip():
                result += words + marks[:1] + " "
        return unicodedata.normalize("NFD", result.strip())

    def say(self, text, speed=1.0):
        """The text as a recording (WAV)."""
        with self._lock:
            self._load()
            sounds = self._sounds(text)
            if not sounds:
                raise VoiceError("There is nothing to read aloud.")
            import sherpa_onnx
            settings = sherpa_onnx.GenerationConfig()
            # Each sound has a shortest length, so the voice changes its speed less than it is told to.
            # Measured: time = 0.6 / speed + 0.4. This gives the time that the user expects: 1 / speed.
            settings.speed = 0.6 / (1 / speed - 0.4)
            settings.phoneme_codepoints = [[ord(sound) for sound in sounds]]
            made = self._voice.generate("", settings)
        samples = np.asarray(made.samples, dtype=np.float32)
        if not len(samples):
            raise VoiceError("I couldn't read that aloud. Please try again.")
        samples = samples / max(float(np.abs(samples).max()), 0.1) * 0.8         # the same loudness for every sentence
        recording = io.BytesIO()
        with wave.open(recording, "wb") as file:
            file.setnchannels(1)
            file.setsampwidth(2)
            file.setframerate(made.sample_rate)
            file.writeframes((samples * 32767).astype("<i2").tobytes())
        return recording.getvalue()
