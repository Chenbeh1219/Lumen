"""Checks the dictionary with a tiny one made for the test, so no download is needed.

    .venv\\Scripts\\python.exe -m unittest discover tests
"""
import gzip
import json
import sqlite3
import sys
import tempfile
import unittest
import warnings
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
warnings.filterwarnings("ignore", message=".*httpx2.*")
from fastapi.testclient import TestClient  # noqa: E402

import build_dictionary as builder  # noqa: E402
from lumen import config, launcher  # noqa: E402
from lumen.dictionary import Dictionary, clean_sound  # noqa: E402
from lumen.server import create_app  # noqa: E402
from lumen.store import Store  # noqa: E402


def sense(part, meaning, *examples):
    return {"part": part, "meaning": meaning, "examples": list(examples)}


ENTRIES = [
    ("run", "run", "rʌn", "n. 跑；赛跑\nvi. 跑；奔跑\n[计] 运行",
     [sense("verb", "move fast on foot", "Don't run!"), sense("noun", "a race")],
     "p:ran/i:running/d:run/3:runs", 200),
    ("ran", "ran", "ræn", "run的过去式", [], "0:run/1:p", 100_003),
    ("polish", "Polish", "", "vt. 擦亮", [sense("noun", "the language of Poland") | {"as": "Polish"}, sense("verb", "make shiny")],
     "", 4000),
    ("polished", "polished", "", "polish的过去式", [], "0:polish/1:p", 100_009),
    ("receive", "receive", "riˈsiːv", "vt. 收到；接到", [sense("verb", "get something")], "p:received", 600),
    ("necessary", "necessary", "", "adj. 必要的", [sense("adjective", "needed")], "", 500),
    ("necesary", "necesary", "", "必要的", [], "", 100_008),
    ("well known", "well known", "", "众所周知", [], "", 100_010),
    ("well-known", "well-known", "", "adj. 众所周知的", [sense("adjective", "famous")], "", 3000),
    ("rune", "rune", "", "n. 古代北欧文字", [], "", 40_000),
    ("runic", "runic", "", "adj. 古代北欧文字的", [], "", 100_005),
]


class Sounds(unittest.TestCase):
    def test_old_typing_marks_are_replaced(self):
        for old, new in (("i^ˈzæktli", "igˈzæktli"), (".infəˈmeiʃən", "ˌinfəˈmeiʃən"), ("ˈiːkəu.sistəm", "ˈiːkəuˌsistəm"), ("ˈriəlaizˌˈriː-", "ˈriəlaiz, ˈriː-"),
                         ("liːd. led", "liːd, led"), ("ˈp\\\\ːməntli", "ˈpəːməntli"), ("ˈkєəful", "ˈkɛəful"), ("rʌn", "rʌn"), ("", "")):
            self.assertEqual(clean_sound(old), new)


class WithSmallDictionary(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.file = Path(folder.name) / "dictionary.db"
        db = sqlite3.connect(self.file)
        db.executescript(builder.TABLES)
        db.executemany("INSERT INTO entries VALUES (?, ?, ?, ?, ?, ?, ?)",
                       [(*row[:4], json.dumps(row[4], ensure_ascii=False), *row[5:]) for row in ENTRIES])
        db.execute("INSERT INTO forms VALUES ('received', 'receive')")
        db.execute("INSERT INTO sentences VALUES (7, 'I run every day.', '我每天跑步。')")
        db.execute("INSERT INTO examples VALUES ('run', 0, 7)")
        db.commit()
        db.close()
        self.dictionary = Dictionary(self.file)
        self.addCleanup(self.dictionary.close)
        self.store = Store(":memory:")
        app = create_app(self.store, launcher.Launcher({}, {}, print), wake_ai=False, dictionary=self.dictionary)
        self.client = self.enterContext(TestClient(app, base_url=f"http://127.0.0.1:{config.PORT}"))

    def test_a_word_has_chinese_english_and_examples(self):
        entry = self.dictionary.look_up("  Run! ")
        self.assertEqual(entry["chinese"][0], {"part": "n.", "subject": "", "text": "跑；赛跑"})
        self.assertEqual(entry["chinese"][2], {"part": "", "subject": "计", "text": "运行"})
        self.assertEqual(entry["senses"][0]["meaning"], "move fast on foot")
        self.assertEqual(entry["sentences"], [{"id": 7, "english": "I run every day.", "chinese": "我每天跑步。"}])
        self.assertIn({"name": "past tense", "word": "ran"}, entry["forms"])

    def test_other_forms_lead_to_the_base_word(self):
        ran = self.dictionary.look_up("ran")
        self.assertEqual((ran["base"]["word"], ran["base"]["names"]), ("run", ["past tense"]))
        self.assertEqual(ran["sentences"][0]["english"], "I run every day.")
        self.assertEqual(self.dictionary.look_up("received")["word"], "receive")
        self.assertEqual(self.dictionary.look_up("well known")["word"], "well-known")

    def test_the_right_meaning_comes_first(self):
        self.assertEqual(self.dictionary.look_up("polished")["base"]["senses"][0]["meaning"], "make shiny")
        polish = self.dictionary.look_up("polish")
        self.assertEqual((polish["word"], polish["senses"][0]["meaning"]), ("polish", "make shiny"))
        self.assertEqual(self.dictionary.look_up("Polish")["word"], "Polish")

    def test_suggestions_put_common_words_first(self):
        found = self.dictionary.suggest("ru")
        self.assertEqual([item["word"] for item in found["words"]], ["run", "rune", "runic"])
        self.assertEqual(found["words"][0]["chinese"], "跑；赛跑")
        self.assertEqual(found["similar"], [])

    def test_wrong_spelling_is_understood(self):
        for wrong, right in {"recieve": "receive", "neccesary": "necessary", "nesessary": "necessary"}.items():
            with self.subTest(wrong):
                found = self.dictionary.suggest(wrong)
                self.assertEqual(found["words"], [])
                self.assertEqual(found["similar"][0]["word"], right)
                self.assertEqual(self.client.get("/api/dictionary", params={"word": wrong}).json()["similar"][0], right)
        # A misspelled word that is in the data still leads to the right one
        self.assertEqual(self.dictionary.suggest("necesary")["similar"][0]["word"], "necessary")
        self.assertEqual(self.client.get("/api/dictionary", params={"word": "necesary"}).json()["similar"], ["necessary"])

    def test_strange_input_is_safe(self):
        for text in ("%", "'; DROP TABLE entries; --", "苹果", "...", "x" * 60, "\U0010ffff"):
            with self.subTest(text):
                self.assertIsNone(self.dictionary.look_up(text))
                self.assertEqual(self.dictionary.suggest(text)["words"], [])
                self.assertEqual(self.client.get("/api/dictionary", params={"word": text}).json()["entry"], None)
        self.assertEqual(self.client.get("/api/dictionary", params={"word": "x" * 61}).status_code, 422)

    def test_saving_a_word_works_without_the_ai(self):
        saved = self.client.post("/api/dictionary/save", json={"word": "run"})
        self.assertEqual(saved.status_code, 200, saved.text)
        self.assertEqual((saved.json()["meaning"], saved.json()["example"]), ("move fast on foot", "Don't run!"))
        self.client.post("/api/dictionary/save", json={"word": "run"})
        self.assertEqual(len(self.store.words()), 1)
        self.assertTrue(self.client.get("/api/dictionary", params={"word": "run"}).json()["saved"])
        self.assertEqual(self.client.post("/api/dictionary/save", json={"word": "qqqq"}).status_code, 404)

    def test_missing_dictionary_is_explained(self):
        app = create_app(Store(":memory:"), launcher.Launcher({}, {}, print), wake_ai=False,
                         dictionary=Dictionary(self.file.with_name("missing.db")))
        with TestClient(app, base_url=f"http://127.0.0.1:{config.PORT}") as client:
            reply = client.get("/api/dictionary", params={"word": "run"})
        self.assertEqual(reply.status_code, 503)
        self.assertIn(r".venv\Scripts\python.exe build_dictionary.py", reply.json()["error"])


class Building(unittest.TestCase):
    def test_chinese_is_tidy(self):
        self.assertEqual(builder.tidy_chinese(r"a. 美丽的, 好的\nad. 很\na. 美丽的, 好的"), "adj. 美丽的；好的\nadv. 很")

    @unittest.skipUnless(sys.platform == "win32", "uses Windows")
    def test_chinese_becomes_simplified(self):
        self.assertEqual(builder.simplified("我們試試看！"), "我们试试看！")
        self.assertEqual(builder.simplified("他看著我。這是著名的書。"), "他看着我。这是著名的书。")
        self.assertEqual(builder.simplified("𠮷"), "𠮷")

    def test_own_explanations_are_complete(self):
        small = builder.read_small_words()
        self.assertGreater(len(small), 150)
        for word, senses in small.items():
            for item in senses:
                self.assertTrue(item["part"] and item["chinese"] and item["meaning"] and item["examples"][0], word)

    def test_wordnet_examples_must_use_the_word(self):
        data = """<r><LexicalEntry><Lemma writtenForm="big" partOfSpeech="a"/><Sense synset="1"/></LexicalEntry>
          <Synset id="1"><Definition>above average size</Definition><Example>a large city</Example>
          <Example>"a big car"</Example></Synset></r>"""
        with tempfile.TemporaryDirectory() as folder:
            file = Path(folder) / "small.xml.gz"
            file.write_bytes(gzip.compress(data.encode()))
            self.assertEqual(builder.read_wordnet(file)["big"], [sense("adjective", "above average size", "a big car")])


if __name__ == "__main__":
    unittest.main()
