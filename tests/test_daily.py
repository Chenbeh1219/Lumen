"""Checks the words of the day: the word file, how the cards are chosen, and the two addresses that the page uses.

    .venv\\Scripts\\python.exe -m unittest discover tests
"""
import random
import re
import sys
import unittest
import warnings
from collections import Counter
from datetime import date, timedelta
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
warnings.filterwarnings("ignore", message=".*httpx2.*")
from fastapi.testclient import TestClient  # noqa: E402

from lumen import config, daily, launcher  # noqa: E402
from lumen.dictionary import Dictionary  # noqa: E402
from lumen.server import create_app  # noqa: E402
from lumen.store import Store  # noqa: E402

CHINESE = re.compile(r"[\u3000-\u303f\u4e00-\u9fff\uff00-\uffef]")
LEVELS = ("A2", "B1", "B2", "C1")
MONDAY = date(2026, 12, 21)


def card(name, word):
    return daily.Card(name, word, "noun", f"the meaning of {word}", f"This is {word}.", "意思", "例句。")


class WordFile(unittest.TestCase):
    def test_every_list_has_enough_words(self):
        size = Counter(card.list for card in daily.CARDS)
        self.assertEqual(set(size), {*LEVELS, daily.EXAM})
        self.assertGreaterEqual(min(size.values()), 60, size)                # at least 12 days without the same word
        words = Counter(card.word.lower() for card in daily.CARDS)
        self.assertEqual([word for word, times in words.items() if times > 1], [])

    def test_the_english_side_has_no_chinese(self):
        for card in daily.CARDS:
            with self.subTest(card.word):
                self.assertIsNone(CHINESE.search(f"{card.word} {card.part} {card.meaning} {card.example}"))
                self.assertTrue(CHINESE.search(card.chinese) and CHINESE.search(card.example_chinese))
                self.assertRegex(card.example, r"^[A-Z“].*[.!?]$")
                self.assertRegex(card.example_chinese, r"[。！？]$")
                self.assertNotIn(card.word.lower(), re.findall(r"[a-z'-]+", card.meaning.lower()))       # a word never explains itself

    def test_a_broken_line_is_named(self):
        with self.assertRaisesRegex(ValueError, "line 2"):
            daily._read_cards("== A2 ==\nborrow | verb | to take something and give it back")
        with self.assertRaisesRegex(ValueError, "line 1"):
            daily._read_cards("a | b | c | d | e | f")                       # a word before the first heading


class Choosing(unittest.TestCase):
    def setUp(self):
        self.store = Store(":memory:")
        self.addCleanup(self.store.close)
        self.cards = [card(name, f"{name.lower()}{number}") for name in ("B1", "B2", daily.EXAM) for number in range(12)]
        self.daily = daily.Daily(self.store, self.cards, random.Random(1))

    def words(self, level="B1", day=MONDAY):
        return [card.word for card in self.daily.today(level, day)]

    def test_ten_cards_that_stay_all_day(self):
        cards = self.daily.today("B1", MONDAY)
        self.assertEqual([card.list for card in cards], ["B1"] * 5 + ["IELTS"] * 5)
        self.assertEqual(len({card.word for card in cards}), 10)
        self.assertEqual(self.daily.today("B1", MONDAY), cards)
        again = daily.Daily(self.store, self.cards, random.Random(99))       # after a restart
        self.assertEqual(again.today("B1", MONDAY), cards)

    def test_another_level_changes_only_the_first_half(self):
        before, other = self.words("B1"), self.words("B2")
        self.assertTrue(all(word.startswith("b2") for word in other[:5]))
        self.assertEqual(before[5:], other[5:])
        self.assertEqual(self.words("B1"), before)

    def test_new_words_come_first_and_then_the_oldest(self):
        days = [self.words(day=MONDAY + timedelta(days=number))[:5] for number in range(4)]
        self.assertEqual(len({*days[0], *days[1]}), 10)
        new = {card.word for card in self.cards if card.list == "B1"} - {*days[0], *days[1]}
        self.assertEqual(len(new), 2)
        self.assertEqual({*days[2][:2]}, new)                                # the last two new words, and then the first day's words
        self.assertLessEqual({*days[2][2:]}, {*days[0]})
        self.assertLessEqual({*days[0]} - {*days[2]}, {*days[3]})

    def test_words_from_my_words_come_later(self):
        for number in range(7):
            self.store.add_word(f"B1{number}", "a meaning")                  # capital letters make no difference
        self.assertEqual({*self.words()[:5]}, {f"b1{number}" for number in range(7, 12)})

    def test_seen_words(self):
        self.assertEqual(self.daily.seen(), [])
        first = self.words()
        second = self.words(day=MONDAY + timedelta(days=1))
        seen = [card.word for card in self.daily.seen()]
        self.assertEqual({*seen[:10]}, {*second})                            # the newest first
        self.assertEqual({*seen}, {*first, *second})
        self.assertEqual(len(seen), len({*seen}))

    def test_a_word_that_left_the_file_is_no_problem(self):
        gone = self.words()[0]
        later = daily.Daily(self.store, [card for card in self.cards if card.word != gone])
        self.assertEqual(len(later.today("B1", MONDAY)), 9)
        self.assertNotIn(gone, [card.word for card in later.seen()])


class Server(unittest.TestCase):
    def setUp(self):
        self.store = Store(":memory:")
        self.addCleanup(self.store.close)
        app = create_app(self.store, launcher.Launcher({}, {}, lambda target: None), wake_ai=False, dictionary=Dictionary("no such file"))
        self.client = self.enterContext(TestClient(app, base_url=f"http://127.0.0.1:{config.PORT}"))

    def test_the_cards_of_today(self):
        found = self.client.get("/api/daily").json()
        self.assertEqual((found["level"], len(found["cards"])), ("B1", 10))
        self.assertIn(f"{date.today().day} {date.today():%B}", found["day"])
        self.assertEqual({*found["cards"][0]}, {"list", "word", "part", "meaning", "example", "chinese", "example_chinese", "sound", "saved"})
        self.assertFalse(any(card["saved"] or card["sound"] for card in found["cards"]))          # there is no dictionary here
        self.client.put("/api/settings", json={"level": "C1"})
        self.assertEqual([card["list"] for card in self.client.get("/api/daily").json()["cards"]], ["C1"] * 5 + ["IELTS"] * 5)

    def test_save_a_card(self):
        first = self.client.get("/api/daily").json()["cards"][0]
        saved = self.client.post("/api/daily/save", json={"word": first["word"]}).json()
        self.assertEqual((saved["word"], saved["meaning"], saved["example"]), (first["word"], first["meaning"], first["example"]))
        self.assertIsNone(CHINESE.search(str(saved)))
        self.client.post("/api/daily/save", json={"word": first["word"].upper()})
        self.assertEqual(len(self.store.words()), 1)
        self.assertEqual([card["saved"] for card in self.client.get("/api/daily").json()["cards"]], [True] + [False] * 9)

    def test_other_words_can_not_be_saved_here(self):
        reply = self.client.post("/api/daily/save", json={"word": "xylophonist"})
        self.assertEqual(reply.status_code, 404)
        self.assertIn("can't find that card", reply.text)
        self.assertEqual(self.client.post("/api/daily/save", json={"word": ""}).status_code, 422)


if __name__ == "__main__":
    unittest.main()
