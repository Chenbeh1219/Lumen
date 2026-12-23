"""Finds checked facts, so answers do not depend on the AI's memory.

- grammar(), whole_answer(), rule_for(): notes about common English questions, from english_notes.txt
- word_form(): plurals, past tenses and comparatives, from the dictionary on this PC
- define(): a dictionary entry, from the dictionary on this PC or else from a website
- facts(): the start of a Wikipedia page

Only a short topic or one word is ever sent online, never the conversation. That can be turned off
on the Settings page, and everything else in the app still works without internet.
"""
import re
import sqlite3
import time
import urllib.parse
from pathlib import Path
from typing import NamedTuple

import httpx

from . import config, forms
from .dictionary import Dictionary

HEADERS = {"User-Agent": "local-english-tutor/1.0 (personal use)"}
SMALL_WORDS = {"the", "a", "an", "of", "in", "on", "and", "or", "to", "for", "is", "are", "was", "were", "how",
               "what", "who", "when", "where", "why", "which", "does", "do", "did", "history", "list", "between"}
# Things people ask about something. "Tokyo population" should lead to the page about Tokyo.
DETAILS = {"population", "capital", "height", "size", "age", "area", "location", "president", "leader", "founder", "inventor",
           "author", "winner", "date", "birthday", "biography", "fact", "meaning", "definition", "currency", "language", "flag",
           "distance", "speed", "temperature", "cause", "origin", "number", "length", "weight", "color", "colour"}

_remembered = {}      # earlier results, so the same thing is not asked twice
_wait_until = {}      # sites that asked for a pause


async def _get_json(url, params=None):
    key = (url, tuple(sorted((params or {}).items())))
    if key in _remembered:
        return _remembered[key]
    site = urllib.parse.urlsplit(url).hostname
    if time.monotonic() < _wait_until.get(site, 0):
        raise httpx.HTTPError(f"{site} asked for a pause")
    async with httpx.AsyncClient(headers=HEADERS, timeout=6, follow_redirects=True) as client:
        response = await client.get(url, params=params)
    if response.status_code == 429:
        pause = response.headers.get("retry-after", "")
        _wait_until[site] = time.monotonic() + (int(pause) if pause.isdigit() else 30)
    response.raise_for_status()
    if len(_remembered) >= 200:
        _remembered.pop(next(iter(_remembered)))
    _remembered[key] = response.json()
    return _remembered[key]


# ---- English ----

ABOUT_ENGLISH = re.compile(r"\b(?:differen\w*|vs|versus|correct\w*|incorrect|right|wrong|grammar\w*|sentences?|words?|say|"
                           r"mean\w*|use|using|tenses?|rules?|explain\w*|confus\w*|understand|plurals?|singular)\b|^ \S+(?: \S+)? or \S+(?: \S+)? $")
ASKS_IF_RIGHT = re.compile(r"\b(?:correct|incorrect|right|wrong|mistakes?|grammatical\w*)\b|\b(?:can|could|should|do|must) (?:i|we|you) say\b|\bis it\b.*\bor\b")
# Words that only ask. If a question has nothing else besides the words of a note, the note is the whole answer.
ASKING = set("""a about am an and any are ask both bit can clearly confuse confused confusing correct could did differ difference differences
    different do does easy english exactly explain for form forms get grammar have hello help hey hi how i in is just know language learn lumen
    make me mean meaning meanings means need of ok okay one or please question quick quickly right rule rules say should simple simply so
    sure teach tell that's the them there to understand us use used uses using versus vs want way we what what's whats when where which why
    with word words would you don't dont can't cant not between don""".split())


class Note(NamedTuple):
    fits: list       # (kind, parts) for each "?" line. The file explains them
    text: str        # checked, so the user sees it word for word
    easy: str        # an easier explanation, for "I still don't understand"
    more: list       # more correct examples

    @property
    def examples(self):
        return "\n".join(f"- “{example}”" for example in self.more)


def _read_notes(text):
    notes = []
    for block in re.split(r"\n\s*\n", text):
        lines = [line.strip() for line in block.splitlines() if line.strip() and not line.startswith("#")]
        fits = []
        for line in (line[1:].strip() for line in lines if line.startswith("?")):
            kind = {"=": "term", "!": "mistake", "~": "hint"}.get(line[0], "words")
            parts = line if kind == "words" else line[1:]
            fits.append((kind, [[form.strip().strip('"') for form in part.split("/")] for part in parts.split("+")]))
        body = "\n".join(line for line in lines if line[0] not in "?*+")
        easy = "\n".join(line[1:].strip() for line in lines if line.startswith("*"))
        if body and fits:
            more = re.findall(r'"([^"]+)"', " ".join(line for line in lines if line.startswith("+")))
            notes.append(Note(fits, *(re.sub(r'"([^"]*)"', r"“\1”", part) for part in (body, easy)), more))
    return notes


ENGLISH_NOTES = _read_notes(Path(__file__).with_name("english_notes.txt").read_text(encoding="utf-8"))


def _fitting(question):
    """(letters that fit, kind, words left over, note) for each note that fits, the best match first."""
    text = f" {' '.join(re.findall(r"[^\W_]+(?:'[^\W_]+)*", question.lower().replace('’', "'").replace('‘', "'")))} "
    allowed = {"term"} | ({"words"} if ABOUT_ENGLISH.search(text) else set()) | ({"mistake"} if ASKS_IF_RIGHT.search(text) else set())
    found = []
    for note in ENGLISH_NOTES:
        best = None
        for kind, parts in note.fits:
            forms = [max((form for form in part if f" {form} " in text), key=len, default="") for part in parts]
            size = sum(map(len, forms))
            if kind in allowed and all(forms) and (not best or size > best[0]):
                rest = text
                for form in sorted(forms, key=len, reverse=True):
                    rest = rest.replace(f" {form} ", "  ")
                best = (size, kind, rest.split(), note)
        if best:
            found.append(best)
    return sorted(found, key=lambda each: -each[0])


def grammar(question):
    """Up to two checked notes about the English that a question asks about, the best match first."""
    return [note for *_, note in _fitting(question)[:2]]


def whole_answer(question):
    """The note that answers all of a question, or None: "borrow or lend?" but not "write a story with borrow and lend"."""
    for _, kind, rest, note in _fitting(question)[:1]:
        about_one_word = re.search(r"\bof (?!(?:a|an|the)\b)\w", " ".join(rest))      # "the past tense of make"
        if kind != "mistake" and ASKING.issuperset(rest) and not about_one_word:
            return note
    return None


def rule_for(question):
    """The note for a question such as "Is 'I am agree' correct?" or "Which is right, less people or fewer people?", or None."""
    for _, kind, rest, note in _fitting(question)[:1]:
        if kind == "mistake" or (kind == "words" and "or" in rest and ASKS_IF_RIGHT.search(question.lower())):
            return note
    return None


def is_mistake(note, text, kinds=("mistake",)):
    """Does the text have a mistake that the note warns about?"""
    text = f" {' '.join(re.findall(r"[^\W_]+(?:'[^\W_]+)*", text.lower().replace('’', "'")))} "
    return any(kind in kinds and all(any(f" {form} " in text for form in part) for part in parts) for kind, parts in note.fits)


def typical_mistakes(text):
    """The notes about mistakes that a text seems to have. The text can still be right: "He is married with two children"."""
    return [note for note in ENGLISH_NOTES if is_mistake(note, text, ("mistake", "hint"))]


def note_in(answer):
    """The note that an earlier answer showed, or None."""
    return next((note for note in ENGLISH_NOTES if any(part and part in answer for part in (note.text, note.easy, note.examples))), None)


# ---- words ----

DICTIONARY = Dictionary(config.DICTIONARY_FILE)
OLD_MEANING = re.compile(r"^\([^)]*\b(?:archaic|obsolete|dated|rare|historical|now chiefly)\b[^)]*\)", re.I)


def word_form(question):
    """The answer to a question such as "What is the past tense of teach?", or None."""
    try:
        return forms.answer(question, DICTIONARY) if DICTIONARY.ready else None
    except sqlite3.Error:
        return None


def wrong_forms(text):
    """{"childs": "“childs” is wrong. The plural of “child” is “children”."} for the wrong forms in a text."""
    try:
        return forms.mistakes(text, DICTIONARY) if DICTIONARY.ready else {}
    except sqlite3.Error:
        return {}


async def define(word, online=True):
    """A real dictionary entry, or None if the word is not found."""
    word = word.strip().lower().replace("’", "'")
    if not re.fullmatch(r"[a-z][a-z' -]{0,40}", word):
        return None
    return _from_this_pc(word) or (await _from_the_web(word) if online else None)


def _from_this_pc(word):
    try:
        found = DICTIONARY.look_up(word) if DICTIONARY.ready else None
    except sqlite3.Error:
        return None
    base = (found or {}).get("base") or {}
    senses = (found or {}).get("senses") or base.get("senses")
    if not senses:
        return None
    meanings = [{"part": sense["part"], "meaning": sense["meaning"], "example": next(iter(sense["examples"]), "")} for sense in senses[:5]]
    if base:
        meanings.insert(0, {"part": senses[0]["part"], "meaning": f"{' or '.join(base['names']) or 'a form'} of “{base['word']}”", "example": ""})
    return {"word": found["word"], "sound": found["sound"] and f"/{found['sound']}/", "meanings": meanings,
            "source": {"title": f"Dictionary: {found['word']}", "url": "https://en-word.net/lemma/" + urllib.parse.quote(base.get("word") or found["word"])}}


async def _from_the_web(word):
    try:
        entries = await _get_json("https://api.dictionaryapi.dev/api/v2/entries/en/" + urllib.parse.quote(word))
        kinds = []
        for item in (item for entry in entries for item in entry.get("meanings", [])):
            usable = [each for each in item.get("definitions", []) if each.get("definition") and not OLD_MEANING.match(each["definition"])]
            if usable:
                kinds.append((len(item["definitions"]), item.get("partOfSpeech", ""), usable[0]))
        kinds.sort(key=lambda kind: -kind[0])          # the main use of a word has the most definitions
        if not kinds:
            return None
        sounds = [entries[0].get("phonetic")] + [item.get("text") for item in entries[0].get("phonetics", [])]
        return {"word": entries[0].get("word", word), "sound": next(filter(None, sounds), ""),
                "meanings": [{"part": part, "meaning": best["definition"], "example": best.get("example", "")} for _, part, best in kinds[:3]],
                "source": {"title": f"Dictionary: {word}", "url": f"https://en.wiktionary.org/wiki/{urllib.parse.quote(word)}"}}
    except (httpx.HTTPError, ValueError, LookupError, TypeError, AttributeError):
        return None


# ---- the world ----

def _stems(text):
    return {re.sub(r"(?<=\w{3})s$", "", word) for word in re.findall(r"[^\W_]+", text.lower()) if word not in SMALL_WORDS}


def _key_words(text):
    every = _stems(text)
    return every - DETAILS or every


def _best_part(text, title, question, size=1400):
    """The first half of the space is for the start of the page. The rest is for sentences about the question."""
    if len(text) <= size:
        return text
    sentences = re.split(r"(?<=[.!?])\s+(?=[A-Z\"“])", text)
    asked = _stems(question) - _stems(title)
    beginning = [i for i in range(len(sentences)) if sum(map(len, sentences[:i + 1])) <= size // 2]
    fitting = [i for i, sentence in enumerate(sentences) if _stems(sentence) & asked]
    chosen, length = set(), 0
    for i in (*beginning, *fitting, *range(len(sentences))):
        if i not in chosen and length + len(sentences[i]) <= size:
            chosen.add(i)
            length += len(sentences[i]) + 1
    return " ".join(sentences[i] for i in sorted(chosen)) or text[:size]


async def _pages(search, wanted, question):
    """The Wikipedia pages that are really about the topic. A wrong page is worse than no page:
    "Capital punishment in Australia" does not name the capital city."""
    params = {"action": "query", "generator": "search", "gsrsearch": search, "gsrlimit": 5, "prop": "extracts|info",
              "inprop": "url", "exintro": 1, "explaintext": 1, "exlimit": "max", "format": "json", "formatversion": 2}
    data = await _get_json("https://en.wikipedia.org/w/api.php", params)
    found = {}
    for page in sorted(data.get("query", {}).get("pages", []), key=lambda page: page.get("index", 99)):
        title, text = page.get("title", ""), (page.get("extract") or "").strip()
        if not text or "(disambiguation)" in title or "may refer to" in text[:200]:
            continue
        name = _key_words(title)
        if not name <= wanted:
            name = _key_words(re.sub(r"\s*\(.*?\)$", "", title))
        name = frozenset(name)
        # Only the best page for one name: "Tokyo" is the city, and "Tokyo!" is a film
        if name and name <= wanted and len(name) >= 0.6 * len(wanted) and name not in found:
            found[name] = {"title": title, "url": page.get("fullurl", ""), "text": _best_part(text, title, question)}
    return [found[name] for name in sorted(found, key=len, reverse=True)[:2]]


async def facts(topic, question=""):
    """Short notes from Wikipedia about a topic.

    Returns None if Wikipedia could not be reached, and [] if nothing fitted.
    """
    wanted = _key_words(topic)
    if not wanted:
        return []
    main_words = " ".join(word for word in topic.split() if _stems(word) & wanted)
    try:
        notes = await _pages(topic, wanted, f"{topic} {question}")
        if not notes and main_words and main_words.lower() != topic.lower():
            notes = await _pages(main_words, wanted, f"{topic} {question}")      # "Capital of Australia" is on the page "Australia"
        return notes
    except (httpx.HTTPError, ValueError):
        return None
