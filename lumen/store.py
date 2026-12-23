"""Saves chats, mistakes and words in one file on this PC (data/lumen.db)."""
import json
import sqlite3
import threading
import time
import uuid
from pathlib import Path

TABLES = """
CREATE TABLE IF NOT EXISTS chats (
    id TEXT PRIMARY KEY, mode TEXT NOT NULL, topic TEXT NOT NULL, title TEXT NOT NULL,
    created REAL NOT NULL, updated REAL NOT NULL,
    summary TEXT NOT NULL DEFAULT '', summary_upto INTEGER NOT NULL DEFAULT 0);
CREATE TABLE IF NOT EXISTS messages (
    id INTEGER PRIMARY KEY, chat_id TEXT NOT NULL REFERENCES chats(id) ON DELETE CASCADE,
    role TEXT NOT NULL, text TEXT NOT NULL, extra TEXT NOT NULL DEFAULT '{}', created REAL NOT NULL);
CREATE INDEX IF NOT EXISTS messages_by_chat ON messages(chat_id, id);
CREATE TABLE IF NOT EXISTS mistakes (
    id INTEGER PRIMARY KEY, message_id INTEGER, wrong TEXT NOT NULL, right TEXT NOT NULL, why TEXT NOT NULL,
    kind TEXT NOT NULL, created REAL NOT NULL);
CREATE TABLE IF NOT EXISTS words (
    id INTEGER PRIMARY KEY, word TEXT NOT NULL UNIQUE COLLATE NOCASE, meaning TEXT NOT NULL, example TEXT NOT NULL,
    part TEXT NOT NULL, sound TEXT NOT NULL, source TEXT NOT NULL, level INTEGER NOT NULL DEFAULT 0,
    due REAL NOT NULL, created REAL NOT NULL);
CREATE TABLE IF NOT EXISTS daily (
    day TEXT NOT NULL, list TEXT NOT NULL, place INTEGER NOT NULL, word TEXT NOT NULL, PRIMARY KEY (day, list, place));
CREATE TABLE IF NOT EXISTS quiz_rounds (
    id INTEGER PRIMARY KEY, kind TEXT NOT NULL, step TEXT NOT NULL, day TEXT NOT NULL, items TEXT NOT NULL DEFAULT '[]',
    finished INTEGER NOT NULL DEFAULT 0, score INTEGER NOT NULL DEFAULT 0, summary TEXT NOT NULL DEFAULT '{}');
CREATE TABLE IF NOT EXISTS settings (name TEXT PRIMARY KEY, value TEXT NOT NULL);
"""

DAY = 86400
# Days until a word comes back, after 0, 1, 2... correct answers in a row
REVIEW_AFTER = [0, 1, 3, 7, 14, 30, 60]

DEFAULT_SETTINGS = {
    "level": "B1",              # how hard Lumen's English is: A2, B1, B2 or C1
    "answer_length": "auto",    # answers in Chat: short, auto (Lumen decides) or detailed
    "corrections": True,        # check every message for mistakes
    "online_facts": True,       # look up facts and words online
    "speak_replies": False,     # read answers aloud in Chat (always on in Speak)
    "voice": "",                # "" = automatic, "cori" = the UK voice on this PC, or the name of a browser voice
    "voice_speed": 1.0,
    "check_before_send": False, # show spoken words first, so they can be edited
    "shortcuts": [],            # the user's own names for websites
}


class Store:
    def __init__(self, file):
        if file != ":memory:":
            Path(file).parent.mkdir(parents=True, exist_ok=True)
        self._lock = threading.Lock()
        self._db = sqlite3.connect(file, check_same_thread=False)
        self._db.row_factory = sqlite3.Row
        self._db.execute("PRAGMA foreign_keys = ON")
        self._db.executescript(TABLES)

    def close(self):
        self._db.close()

    def _read(self, sql, *values):
        with self._lock:
            return [dict(row) for row in self._db.execute(sql, values)]

    def _write(self, sql, *values):
        with self._lock, self._db:
            return self._db.execute(sql, values)

    # ---- settings ----

    def settings(self):
        saved = {row["name"]: json.loads(row["value"]) for row in self._read("SELECT * FROM settings")}
        return DEFAULT_SETTINGS | {name: value for name, value in saved.items() if name in DEFAULT_SETTINGS}

    def save_settings(self, changes):
        for name, value in changes.items():
            self._write("INSERT INTO settings VALUES (?, ?) ON CONFLICT(name) DO UPDATE SET value = excluded.value",
                        name, json.dumps(value))
        return self.settings()

    # ---- chats ----

    def new_chat(self, mode, title, topic=""):
        chat_id, now = uuid.uuid4().hex, time.time()
        title = " ".join(title.split())
        self._write("INSERT INTO chats (id, mode, topic, title, created, updated) VALUES (?, ?, ?, ?, ?, ?)",
                    chat_id, mode, topic, title if len(title) <= 60 else title[:59] + "…", now, now)
        return self.chat(chat_id)

    def chat(self, chat_id):
        found = self._read("SELECT * FROM chats WHERE id = ?", chat_id)
        return found[0] if found else None

    def chats(self, limit=100):
        return self._read("SELECT id, mode, title, updated FROM chats ORDER BY updated DESC LIMIT ?", limit)

    def delete_chat(self, chat_id):
        return self._write("DELETE FROM chats WHERE id = ?", chat_id).rowcount > 0

    def add_message(self, chat_id, role, text, **extra):
        now = time.time()
        message_id = self._write("INSERT INTO messages (chat_id, role, text, extra, created) VALUES (?, ?, ?, ?, ?)",
                                 chat_id, role, text, json.dumps(extra, ensure_ascii=False), now).lastrowid
        self._write("UPDATE chats SET updated = ? WHERE id = ?", now, chat_id)
        return message_id

    def message(self, message_id):
        found = self._read("SELECT id, chat_id, role, text, extra FROM messages WHERE id = ?", message_id)
        return found[0] | {"extra": json.loads(found[0]["extra"])} if found else None

    def replace_message(self, message_id, text, **extra):
        self._write("UPDATE messages SET text = ?, extra = ? WHERE id = ?", text, json.dumps(extra, ensure_ascii=False), message_id)

    def update_extra(self, message_id, **changes):
        found = self._read("SELECT extra FROM messages WHERE id = ?", message_id)
        if found:
            extra = json.loads(found[0]["extra"]) | changes
            self._write("UPDATE messages SET extra = ? WHERE id = ?", json.dumps(extra, ensure_ascii=False), message_id)

    def messages(self, chat_id, after=0):
        rows = self._read("SELECT id, role, text, extra FROM messages WHERE chat_id = ? AND id > ? ORDER BY id",
                          chat_id, after)
        return [row | {"extra": json.loads(row["extra"])} for row in rows]

    def save_summary(self, chat_id, summary, upto):
        self._write("UPDATE chats SET summary = ?, summary_upto = ? WHERE id = ?", summary, upto, chat_id)

    # ---- mistakes ----

    def add_mistakes(self, message_id, mistakes):
        for item in mistakes:
            self._write("INSERT INTO mistakes (message_id, wrong, right, why, kind, created) VALUES (?, ?, ?, ?, ?, ?)",
                        message_id, item["wrong"], item["right"], item["why"], item["kind"], time.time())

    def forget_mistakes(self, message_id):
        """The user says a correction was wrong, so it should not count."""
        self._write("DELETE FROM mistakes WHERE message_id = ?", message_id)
        self.update_extra(message_id, correction=None)

    def recent_mistakes(self, limit=6):
        return self._read("SELECT wrong, right, why, kind FROM mistakes ORDER BY id DESC LIMIT ?", limit)

    def weak_points(self, days=30, limit=3):
        return self._read("SELECT kind, COUNT(*) AS times FROM mistakes WHERE created > ? AND kind != 'other' "
                          "GROUP BY kind ORDER BY times DESC, MAX(id) DESC LIMIT ?", time.time() - days * DAY, limit)

    # ---- words of the day ----

    def save_daily(self, day, name, words):
        with self._lock, self._db:
            self._db.executemany("INSERT OR IGNORE INTO daily (day, list, place, word) VALUES (?, ?, ?, ?)",
                                 [(day, name, place, word) for place, word in enumerate(words)])

    def daily_words(self, day, name):
        return [row["word"] for row in self._read("SELECT word FROM daily WHERE day = ? AND list = ? ORDER BY place", day, name)]

    def daily_history(self, name):
        """{word: the last day it was on a card}"""
        return {row["word"]: row["day"] for row in self._read(
            "SELECT lower(word) AS word, MAX(day) AS day FROM daily WHERE list = ? GROUP BY lower(word)", name)}

    def daily_seen(self):
        return [(row["list"], row["word"]) for row in self._read("SELECT list, word FROM daily ORDER BY day DESC, list, place")]

    # ---- words ----

    def add_word(self, word, meaning, example="", part="", sound="", source=""):
        now = time.time()
        self._write("INSERT INTO words (word, meaning, example, part, sound, source, due, created) "
                    "VALUES (?, ?, ?, ?, ?, ?, ?, ?) ON CONFLICT(word) DO NOTHING",
                    word, meaning, example, part, sound, source, now, now)
        return self._read("SELECT * FROM words WHERE word = ?", word)[0]

    def words(self):
        return self._read("SELECT * FROM words ORDER BY created DESC, id DESC")

    def word(self, word_id):
        found = self._read("SELECT * FROM words WHERE id = ?", word_id)
        return found[0] if found else None

    def due_words(self):
        return self._read("SELECT * FROM words WHERE due <= ? ORDER BY due", time.time())

    def delete_word(self, word_id):
        return self._write("DELETE FROM words WHERE id = ?", word_id).rowcount > 0

    def review_word(self, word_id, correct):
        """A correct answer makes the word come back later, a wrong one makes it come back soon."""
        word = self.word(word_id)
        if not word:
            return None
        level = min(word["level"] + 1, len(REVIEW_AFTER) - 1) if correct else 0
        wait = REVIEW_AFTER[level] * DAY if correct else 10 * 60
        self._write("UPDATE words SET level = ?, due = ? WHERE id = ?", level, time.time() + wait, word_id)
        return self.word(word_id)

    # ---- quiz ----

    def _quizzes(self, where, *values):
        return [row | {"items": json.loads(row["items"]), "summary": json.loads(row["summary"])}
                for row in self._read(f"SELECT * FROM quiz_rounds WHERE {where} ORDER BY id", *values)]

    def add_quiz(self, kind, step, day):
        return self.quiz(self._write("INSERT INTO quiz_rounds (kind, step, day) VALUES (?, ?, ?)", kind, step, day).lastrowid)

    def quiz(self, round_id):
        found = self._quizzes("id = ?", round_id)
        return found[0] if found else None

    def last_quiz(self, kind, step, day):
        found = self._quizzes("kind = ? AND step = ? AND day = ?", kind, step, day)
        return found[-1] if found else None

    def quizzes(self):
        return self._quizzes("1 = 1")

    def save_quiz(self, round_id, items, score=0, summary=None):
        """With a summary, the round is finished."""
        self._write("UPDATE quiz_rounds SET items = ?, score = ?, summary = ?, finished = ? WHERE id = ?", json.dumps(items, ensure_ascii=False),
                    score, json.dumps(summary or {}, ensure_ascii=False), summary is not None, round_id)

    def quiz_days(self):
        """The days on which the user finished something on the Quiz page."""
        return [row["day"] for row in self._read("SELECT DISTINCT day FROM quiz_rounds WHERE finished = 1 ORDER BY day")]

    def quiz_level(self):
        found = self._read("SELECT value FROM settings WHERE name = 'quiz_level'")
        return json.loads(found[0]["value"]) if found else None
