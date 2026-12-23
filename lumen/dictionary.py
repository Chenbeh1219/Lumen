"""The English to Chinese dictionary. It reads data/dictionary.db, which build_dictionary.py makes.

Nothing here needs the AI or the internet.
"""
import json
import re
import sqlite3
import threading
from pathlib import Path

from .forms import corrected

FORM_NAMES = {"p": "past tense", "d": "past participle", "i": "-ing form", "3": "he/she/it form",
              "r": "comparative", "t": "superlative", "s": "plural"}
FORM_PARTS = {"p": "verb", "d": "verb", "i": "verb", "3": "verb", "r": "adjective", "t": "adjective", "s": "noun"}
LETTERS = "abcdefghijklmnopqrstuvwxyz"
COMMON = 50_000          # words with a higher number are rare and never offered as a spelling


def tidy(text):
    """What the user typed, the way words are written in the file."""
    text = text.replace("’", "'").replace("‘", "'").lower()
    return " ".join(text.split()).strip(" .,!?;:\"“”()")


def clean_sound(sound):
    """The pronunciation without the old typing marks in the data: "i^ˈzæktli" is "igˈzæktli", and ".infəˈmeiʃən" is "ˌinfəˈmeiʃən"."""
    sound = re.sub(r"\\+ː?", "əː", sound).replace("^", "g").replace("є", "ɛ").replace("ε", "ɛ").replace(". ", ", ").replace("ˌˈ", ", ˈ")
    return sound.replace(".", "ˌ") if "ˈ" in sound else sound


def _one_change(word):
    """Every spelling that is one typing mistake away."""
    parts = [(word[:i], word[i:]) for i in range(len(word) + 1)]
    for left, right in parts:
        if right:
            yield left + right[1:]
            for letter in LETTERS:
                yield left + letter + right[1:]
        if len(right) > 1:
            yield left + right[1] + right[0] + right[2:]
        for letter in LETTERS:
            yield left + letter + right


class Dictionary:
    def __init__(self, file):
        self._file, self._db, self._common = Path(file), None, None
        self._lock = threading.Lock()

    @property
    def ready(self):
        return self._db is not None or self._file.is_file()

    def close(self):
        with self._lock:
            if self._db:
                self._db.close()
            self._db = None

    def _read(self, sql, *values):
        with self._lock:
            if self._db is None:
                self._db = sqlite3.connect(f"{self._file.resolve().as_uri()}?mode=ro", uri=True, check_same_thread=False)
                self._db.row_factory = sqlite3.Row
            return self._db.execute(sql, values).fetchall()

    # ---- looking up a word ----

    def _row(self, key):
        found = self._read("SELECT * FROM entries WHERE key = ?", key)
        return found[0] if found else None

    def _find(self, key):
        # People also type "well known" for "well-known", or the other way round
        options = dict.fromkeys((key, key.replace("-", " "), key.replace(" ", "-"), key.replace(" ", "")))
        rows = [row for row in map(self._row, options) if row]
        if rows:
            return next((row for row in rows if row["senses"] != "[]"), rows[0])
        form = self._read("SELECT key FROM forms WHERE form = ?", key)
        return self._row(form[0]["key"]) if form else None

    def _sentences(self, key):
        return [dict(row) for row in self._read(
            "SELECT id, english, chinese FROM examples JOIN sentences ON sentence = id WHERE key = ? ORDER BY number", key)]

    def look_up(self, text):
        """Everything the page shows about a word, or None if it is not in the dictionary."""
        key = tidy(text)
        row = self._find(key) if key else None
        if not row:
            return None
        codes = [part.split(":", 1) for part in row["forms"].split("/") if ":" in part]
        forms = corrected(row["key"], [{"name": FORM_NAMES[code], "word": form} for code, form in codes if code in FORM_NAMES])
        base = next((form for code, form in codes if code == "0" and form.lower() != row["key"]), None)
        kinds = next((form for code, form in codes if code == "1"), "")
        entry = {"word": row["word"], "sound": clean_sound(row["sound"]), "chinese": self._chinese(row["chinese"]),
                 "senses": json.loads(row["senses"]), "forms": forms, "base": None,
                 "sentences": self._sentences(row["key"])}
        if text.strip() == row["key"] and any("as" not in sense for sense in entry["senses"]):
            entry["word"] = row["key"]                   # "polish" and "Polish" are different words
            entry["senses"].sort(key=lambda sense: "as" in sense)
        base_row = self._row(base.lower()) if base else None
        if base_row:
            # "ran" is a verb, so the verb meanings of "run" come first
            part = FORM_PARTS.get(kinds[:1])
            senses = sorted(json.loads(base_row["senses"]), key=lambda sense: sense["part"] != part)
            entry["base"] = {"word": base_row["word"], "names": [FORM_NAMES[kind] for kind in kinds if kind in FORM_NAMES],
                             "chinese": self._chinese(base_row["chinese"]), "senses": senses}
            entry["forms"] = corrected(row["key"], [])   # the others belong to the base word
            entry["sentences"] = entry["sentences"] or self._sentences(base_row["key"])
        return entry

    @staticmethod
    def _chinese(text):
        """Splits "n. 苹果" into its parts. Lines like "[医] ..." are only used in one subject."""
        lines = []
        for line in text.splitlines():
            subject = re.match(r"\[([^\]]+)\]\s*(.+)", line)
            part = re.match(r"([a-z]+\.)\s*(.+)", line)
            if subject:
                lines.append({"part": "", "subject": subject[1], "text": subject[2]})
            elif part:
                lines.append({"part": part[1], "subject": "", "text": part[2]})
            else:
                lines.append({"part": "", "subject": "", "text": line})
        return lines

    # ---- suggestions ----

    def suggest(self, text, limit=8):
        """Words that start with what was typed. If there are only a few rare ones, also words with a similar spelling."""
        key = tidy(text)
        if not key:
            return {"words": [], "similar": []}
        rows = self._read("SELECT key, place FROM entries WHERE key >= ? AND key < ? ORDER BY key != ?, place LIMIT ?",
                          key, key + "\U0010ffff", key, limit)
        found = [row["key"] for row in rows]
        typed_a_common_word = rows and rows[0]["key"] == key and rows[0]["place"] <= COMMON
        similar = self.similar(key) if len(found) < 3 and not typed_a_common_word else []
        return {"words": [self._short(word) for word in found],
                "similar": [self._short(word) for word in similar if word not in found]}

    def _short(self, key):
        row = self._row(key)
        lines = [line["text"] for line in self._chinese(row["chinese"]) if not line["subject"]]
        lines += [sense["chinese"] for sense in json.loads(row["senses"]) if sense.get("chinese")] if not lines else []
        chinese = lines[0] if lines else ""
        return {"word": row["word"], "chinese": "；".join(chinese.split("；")[:3])}

    def similar(self, text, limit=5):
        """Common words with nearly the same spelling, for "recieve" or "neccesary"."""
        word = tidy(text)
        if not re.fullmatch(r"[a-z][a-z'-]{1,24}", word):
            return []
        if self._common is None:
            self._common = {row["key"]: row["place"] for row in
                            self._read("SELECT key, place FROM entries WHERE place <= ?", COMMON)}
        near = set(_one_change(word))
        found = sorted((near & self._common.keys()) - {word}, key=self._common.get)
        if len(found) < 3 and len(word) > 4:
            wanted = {option for option in self._common if abs(len(option) - len(word)) <= 2}
            two = {option for first in near for option in _one_change(first) if option in wanted}
            # Mistakes are rarely in the first letter
            found += sorted(two - set(found) - {word}, key=lambda option: (option[0] != word[0], self._common[option]))
        return found[:limit]

    # ---- saving to My words ----

    def for_word_list(self, text):
        """The first meaning of a word, ready for Store.add_word()."""
        entry = self.look_up(text)
        if not entry:
            return None
        senses = entry["senses"] or (entry["base"] or {}).get("senses") or []
        chinese = entry["chinese"][0]["text"] if entry["chinese"] else ""
        first = senses[0] if senses else {"part": "", "meaning": chinese, "examples": []}
        example = next(iter(first["examples"]), "") or next((item["english"] for item in entry["sentences"]), "")
        return {"word": entry["word"], "meaning": first["meaning"], "example": example, "part": first["part"],
                "sound": entry["sound"] and f"/{entry['sound']}/", "source": "dictionary"}
