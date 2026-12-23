"""The words of the day: ten cards, half for the user's level and half for the IELTS exam.

The words are in daily_words.txt. The cards of a day are saved, so they stay the same until midnight, and the next
day brings words that were not shown before. When all words of a list were shown, the oldest ones come back.
"""
import random
from datetime import date
from pathlib import Path
from typing import NamedTuple

EXAM = "IELTS"
CARDS_EACH = 5               # from the list of the user's level, and the same number from the exam list


class Card(NamedTuple):
    list: str                # A2, B1, B2, C1 or IELTS
    word: str
    part: str
    meaning: str             # in easy English
    example: str
    chinese: str             # the page shows these two only after a click
    example_chinese: str


def _read_cards(text):
    cards, heading = [], ""
    for number, line in enumerate(text.splitlines(), 1):
        line = line.strip()
        if line.startswith("=="):
            heading = line.strip("= ")
        elif line and not line.startswith("#"):
            parts = [part.strip() for part in line.split("|")]
            if len(parts) != 6 or not all(parts) or not heading:
                raise ValueError(f"daily_words.txt, line {number}: a word needs 6 parts with | between them.")
            word, part, meaning, example, chinese, example_chinese = parts
            cards.append(Card(heading, word, part, meaning, example, chinese, example_chinese))
    return cards


CARDS = _read_cards(Path(__file__).with_name("daily_words.txt").read_text(encoding="utf-8"))


class Daily:
    def __init__(self, store, cards=None, rng=random):
        self.store = store
        self.cards = {(card.list, card.word.lower()): card for card in cards or CARDS}
        self.rng = rng

    def today(self, level, day=None):
        """The cards of a day: first the words for the level, then the exam words."""
        day = (day or date.today()).isoformat()
        return [card for name in (level, EXAM) for card in self._cards_of(name, day)]

    def _cards_of(self, name, day):
        chosen = self._saved(name, day)
        if chosen:
            return chosen
        shown = self.store.daily_history(name)                          # word: the last day it was on a card
        mine = {item["word"].lower() for item in self.store.words()}    # these are in My words and come back in the quiz there
        words = [card for (heading, _), card in self.cards.items() if heading == name]
        self.rng.shuffle(words)
        words.sort(key=lambda card: (shown.get(card.word.lower(), ""), card.word.lower() in mine))      # new words first, then the oldest
        self.store.save_daily(day, name, [card.word for card in words[:CARDS_EACH]])
        return self._saved(name, day)

    def _saved(self, name, day):
        return [self.cards[name, word.lower()] for word in self.store.daily_words(day, name) if (name, word.lower()) in self.cards]

    def find(self, word):
        """The card of a word, or None."""
        return next((card for (_, key), card in self.cards.items() if key == word.strip().lower()), None)

    def seen(self):
        """Every word that was on a card until now, the newest first."""
        words = [(name, word.lower()) for name, word in self.store.daily_seen()]
        return [self.cards[key] for key in dict.fromkeys(words) if key in self.cards]
