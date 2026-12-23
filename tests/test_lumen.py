"""Checks Lumen without the AI, without internet and without opening anything on the PC.

    .venv\\Scripts\\python.exe -m unittest discover tests
"""
import asyncio
import io
import json
import re
import socket
import sys
import tempfile
import threading
import time
import unittest
import warnings
import wave
from datetime import datetime
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
warnings.filterwarnings("ignore", message=".*httpx2.*")
from fastapi.testclient import TestClient  # noqa: E402

import run  # noqa: E402
from lumen import brain, coach, config, forms, launcher, llm, lookup, prompts, quicktools, speech  # noqa: E402
from lumen.server import create_app  # noqa: E402
from lumen.store import DAY, Store  # noqa: E402

APPS = {name: f"id.{name}" for name in (
    "Calculator", "Notepad", "Sticky Notes", "OneNote", "Visual Studio Code", "Microsoft Word", "Google Chrome",
    "Microsoft Edge", "Python 3.15", "Python 3.15 (64-bit)", "Steam", "Genshin Impact", "WhatsApp", "Camera", "Clock",
    "Settings", "File Explorer", "Outlook", "Defragment and Optimize Drives")}


class Opened(unittest.TestCase):
    """Commands that open things."""

    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        home = Path(folder.name)
        for name in ("Documents", "Downloads", "Music"):
            (home / name).mkdir()
        for name in ("biology notes.docx", "history report.pdf", "history report old.pdf", "setup.exe", "script.py"):
            (home / "Documents" / name).write_text("x")
        self.enterContext(mock.patch.object(Path, "home", return_value=home))
        self.started, self.shortcuts = [], []
        self.launcher = launcher.Launcher(APPS, {n: home / n for n in ("Documents", "Downloads", "Music")},
                                          self.started.append, lambda: self.shortcuts)

    def opened(self, message):
        self.started.clear()
        result = self.launcher.command(message)
        if result is None:
            return None
        return [target.name for target in self.started] or {choice.name for choice in result.choices}

    def test_clear_commands_open_one_thing(self):
        for message, name in {
            "open youtube": "YouTube", "Can you open Spotify for me, please?": "Spotify", "open youtub": "YouTube",
            "launch calculater": "Calculator", "open vs code": "Visual Studio Code", "open word": "Microsoft Word",
            "open whatsapp": "WhatsApp", "run steam": "Steam", "go to github.com": "github.com", "open my music": "Music",
            "open wifi settings": "Wi-Fi", "open downloads": "Downloads", "打开YouTube": "YouTube", "buka gmail": "Gmail",
            "open youtube in chrome": "YouTube", "watch a movie on netflix": "Netflix", "open camera": "Camera",
            "open defragment and optimize drives": "Defragment and Optimize Drives",
        }.items():
            with self.subTest(message):
                self.assertEqual(self.opened(message), [name])

    def test_unclear_commands_ask(self):
        self.assertEqual(self.opened("open python"), {"Python 3.15", "Python 3.15 (64-bit)"})
        self.assertEqual(self.opened("open notes"), {"Notepad", "Sticky Notes", "OneNote"})
        self.assertEqual(self.opened("open a game"), {"Steam", "Genshin Impact", "Roblox", "Poki"})
        self.assertEqual(self.opened("open gaming websites"), {"Steam Store", "Roblox", "Poki", "CrazyGames"})
        self.assertEqual(self.opened("open the browser"), {"Google Chrome", "Microsoft Edge"})
        for message in ("i want to check my email", "can you check my e-mails please", "read my mail", "open my inbox"):
            self.assertEqual(self.opened(message), {"Gmail", "Outlook"}, message)
        self.assertEqual(self.opened("check my gmail"), ["Gmail"])

    def test_working_in_an_app_opens_it(self):
        self.assertEqual(self.opened("i need to write something in word"), ["Microsoft Word"])
        self.assertEqual(self.opened("I want to type some notes in Notepad"), ["Notepad"])
        for message in ("write something in english", "write a letter in word for my boss", "write something in my style", "do my homework"):
            self.assertIsNone(self.opened(message), message)

    def test_checking_a_text_is_not_opening_the_inbox(self):
        for message in ("check my email: Dear sir, I am sick.", "can you check my email to my teacher", "check my essay", "i read an email"):
            self.assertIsNone(self.opened(message), message)

    def test_normal_english_is_not_a_command(self):
        for message in ("I want to go to the shop", "I want to go to sleep", "go to school", "start a quiz", "open a bank account",
                        "open source software is good", "visit my grandmother", "Yesterday I go to school", "run every day",
                        "show me how to use the present perfect", "play it on spotify", "google is a big company",
                        "Let's start the lesson", "I like to watch videos on YouTube", "open"):
            with self.subTest(message):
                self.assertIsNone(self.opened(message))

    def test_searches(self):
        for message, address in {
            "search youtube for lofi & chill": "https://www.youtube.com/results?search_query=lofi%20%26%20chill",
            "play faded on youtube": "https://www.youtube.com/results?search_query=faded",
            "google best laptop": "https://www.google.com/search?q=best%20laptop",
            "search for cheap flights": "https://www.google.com/search?q=cheap%20flights",
            "open youtube and search for cats": "https://www.youtube.com/results?search_query=cats",
        }.items():
            with self.subTest(message):
                self.opened(message)
                self.assertEqual(self.started[0].where, address)

    def test_several_at_once(self):
        self.assertEqual(self.opened("open youtube, notepad and gmail"), ["YouTube", "Notepad", "Gmail"])

    def test_settings_it_cannot_change(self):
        result = self.launcher.command("turn on bluetooth")
        self.assertIn("can't change that", result.text)
        self.assertEqual(self.started[0].where, "ms-settings:bluetooth")

    def test_files(self):
        self.assertEqual(self.opened("open the file biology notes"), ["biology notes.docx"])
        self.assertEqual(self.opened("open history report.pdf"), ["history report.pdf"])
        self.assertEqual(self.opened("open the document about history"), {"history report.pdf", "history report old.pdf"})

    def test_own_shortcuts_win(self):
        self.shortcuts.append({"name": "School", "url": "https://school.example"})
        self.assertEqual(self.opened("open school"), ["School"])

    def test_only_web_addresses(self):
        for name in ("javascript:alert(1)", "file:///C:/Windows", "https://google.com@evil.example", "ms-msdt:/id", r"\\server\share\x.exe"):
            with self.subTest(name):
                self.assertFalse(self.launcher.find(name).targets)

    def test_programs_found_as_files_are_never_run(self):
        with mock.patch.object(launcher.os, "startfile") as start, mock.patch.object(launcher.subprocess, "Popen") as show:
            self.launcher._start = launcher._start
            for message in ("open setup.exe", "open script.py"):
                self.assertIn("did not run it", self.launcher.command(message).text)
            start.assert_not_called()
            self.assertEqual([call.args[0][:2] for call in show.call_args_list], [["explorer", "/select,"]] * 2)

    def test_names_from_the_ai(self):
        self.assertTrue(self.launcher.open_by_name("YouTube", "i want to watch youtube").opened)
        self.assertTrue(self.launcher.open_by_name("biology notes", "show me my biology notes").opened)
        guessed = self.launcher.open_by_name("Spotify", "i want to relax")
        self.assertFalse(guessed.opened)
        self.assertEqual(guessed.text, "Do you want me to open Spotify?")
        self.assertTrue(self.launcher.open_by_name("Spotify", "Do you want me to open Spotify? yes").opened)
        unknown = self.launcher.open_by_name("Zxqw", "open zxqw")
        self.assertEqual(unknown.choices[0].where, "https://www.google.com/search?q=Zxqw")

    def test_failure_is_reported(self):
        def fail(_):
            raise OSError
        self.launcher._start = fail
        self.assertEqual(self.launcher.command("open youtube").text, "Windows could not open YouTube.")


class ExactAnswers(unittest.TestCase):
    def test_answers(self):
        now = datetime(2026, 12, 22, 9, 5)
        for message, text in {
            "What time is it?": "It's 9:05 AM.", "what's the date today": "Today is Tuesday, 22 December 2026.",
            "what is 15% of 200?": "15% of 200 = 30", "12 x 12": "12 x 12 = 144", "1,200 / 4": "1,200 / 4 = 300",
            "0.1+0.2": "0.1+0.2 = 0.3", "10/0": "You can't divide by zero.", "2^10": "2^10 = 1,024",
        }.items():
            self.assertEqual(quicktools.answer(message, now), text)
        for message in ("22/12/2026", "what time is it in London", "what is love", "9**9**9**9", "__import__('os')", "3 apples", ""):
            self.assertIsNone(quicktools.answer(message, now), message)


class Facts(unittest.TestCase):
    def found(self, topic, *titles):
        pages = [{"title": title, "extract": f"About {title}.", "index": i, "fullurl": "https://x"} for i, title in enumerate(titles)]

        async def reply(*_):
            return {"query": {"pages": pages}}
        with mock.patch.object(lookup, "_get_json", reply):
            return [note["title"] for note in asyncio.run(lookup.facts(topic))]

    def test_only_pages_about_the_topic(self):
        self.assertEqual(self.found("Capital of Australia", "Capital punishment in Australia", "Australia", "Sydney"), ["Australia"])
        self.assertEqual(self.found("Tokyo population", "Population", "Greater Tokyo Area", "Tokyo"), ["Tokyo"])
        self.assertEqual(self.found("Eiffel Tower", "Eiffel Tower", "Gustave Eiffel", "Tower"), ["Eiffel Tower"])
        self.assertEqual(self.found("Zorblax Quentin", "Quentin Tarantino", "Quentin"), [])
        self.assertEqual(self.found("Population", "Population", "World population"), ["Population"])

    def test_one_page_for_each_name(self):
        self.assertEqual(self.found("Tokyo", "Tokyo", "Tokyo!", "Tokyo (album)"), ["Tokyo"])
        self.assertEqual(self.found("Mercury (planet)", "Mercury (element)", "Mercury (planet)"), ["Mercury (planet)"])

    def test_searches_again_with_the_main_words(self):
        searches = []

        async def reply(_, params):
            searches.append(params["gsrsearch"])
            pages = [{"title": "Australia", "extract": "Its capital is Canberra."}] if params["gsrsearch"] == "Australia" else []
            return {"query": {"pages": pages}}
        with mock.patch.object(lookup, "_get_json", reply):
            self.assertEqual(asyncio.run(lookup.facts("Capital of Australia"))[0]["text"], "Its capital is Canberra.")
        self.assertEqual(searches, ["Capital of Australia", "Australia"])

    def test_long_pages_keep_the_sentences_about_the_question(self):
        text = "Australia is a country. " + "It has many animals and plants. " * 80 + "Canberra is the capital. " + "Sport is popular. " * 40
        part = lookup._best_part(text, "Australia", "capital of australia")
        self.assertTrue(part.startswith("Australia is a country."))
        self.assertIn("Canberra is the capital.", part)
        self.assertLessEqual(len(part), 1400)

    def test_no_internet_is_not_the_same_as_nothing_found(self):
        async def fail(*_):
            raise lookup.httpx.HTTPError("offline")
        with mock.patch.object(lookup, "_get_json", fail):
            self.assertIsNone(asyncio.run(lookup.facts("Tokyo")))


class EnglishNotes(unittest.TestCase):
    def test_the_right_note_is_found(self):
        for question, start in {
            "what is the difference between borrow and lend": "“Borrow”", "since or for, which is correct?": "Use “since”",
            "is it an university or a university": "Choose by the SOUND", "Is 'advice' countable?": "Uncountable nouns",
            "Which is correct: 'I have been to Japan last year' or 'I went to Japan last year'?": "With a finished time",
            "Should I say 'in Monday' or 'on Monday'?": "Use “on” with days", "Can I say 'I am agree'?": "“Agree” is a verb",
            "explain present perfect": "The present perfect is", "what’s the difference between its and it’s": "“Its” shows",
            "I don't understand -ed and -ing adjectives": "The -ed form", "how do i make plurals": "Most nouns take -s",
            "is 'two childs' correct?": "Most nouns take -s", "is news singular or plural?": "“People” and “police”", "what is the plural of trousers": "“Shoes”", "is 'She don't has any money' right": "In the present simple",
        }.items():
            found = lookup.grammar(question)
            self.assertTrue(found and found[0].text.startswith(start), f"{question} -> {found and found[0].text[:60]}")

    def test_other_questions_get_no_note(self):
        for question in ("what should i say in my speech tomorrow", "let me know how to use sugar to make a cake", "explain what medicine should i take",
                         "what do you think, how can i use my time better", "thank you very much, now explain photosynthesis",
                         "how do i open settings and turn on bluetooth, use easy words", "which words do i use in an article about my job",
                         "what do most of the people in japan say about it", "i really want to use this very good book, explain chapter 1",
                         "does he have a car", "how do i make friends", "what is a good name for an app", "i used to live in china",
                         "how can i get a job", "when will i arrive in penang", "how do i use excel", "what does resilient mean",
                         "help me write an email to my boss about work", "rewrite this sentence", "how tall is mount everest",
                         "can you explain me", "my friend said me that he hates me", "we discussed about the plan"):
            self.assertEqual(lookup.grammar(question), [], question)

    def test_a_note_is_the_whole_answer_only_if_nothing_else_is_asked(self):
        for question in ("when do i use say and when tell", "borrow or lend?", "a or an", "can you explain the past simple to me please",
                         "what does used to mean", "difference between in and on", "teach me about conditionals", "when should i use a comma",
                         "how do i make plurals", "what is the plural of trousers", "is police singular or plural", "plural of news",
                         "what is the difference between see, look and watch", "difference between trip, travel and journey", "how do i use articles a, an, the", "how to use a, an and the",
                         "when should i use would and could", "how to use although", "when do i use have been", "what is the difference between used to and be used to",
                         "how do i use however in a sentence", "difference between at the end and in the end", "why do we say in the morning but at night"):
            self.assertIsNotNone(lookup.whole_answer(question), question)
        for question in ("write a story with borrow and lend", "give me one more example", "i still don't understand the present perfect",
                         "what's the past tense of teach", "what is the past tense of make", "teach me 5 phrasal verbs", "test me on the passive voice",
                         "Can I say 'I am agree'?", "i have been gone", "i have been to japan, what should i write about it", "write a sentence with although", "however i use it, my phone is slow", "could you tell me what you would do", "what is the difference between a cat and a dog"):
            self.assertIsNone(lookup.whole_answer(question), question)

    def test_typical_mistakes_help_to_correct_a_message(self):
        for message, words in (("i live here since two years", "“for” with a length of time"), ("do you know where is the station", "normal word order"),
                               ("she dont like it", "doesn't"), ("please open the light", "turn on"), ("although it rained but we went", "“although” and “but”")):
            with self.subTest(message):
                self.assertTrue(any(words in note.text for note in lookup.typical_mistakes(message)))
        for message in ("I have lived here for two years.", "Do you know where the station is?", "She doesn't like it.", "One of my friends is a doctor."):
            self.assertEqual(lookup.typical_mistakes(message), [], message)

    def test_every_note_can_be_found_and_is_well_written(self):
        self.assertGreater(len(lookup.ENGLISH_NOTES), 130)
        for note in lookup.ENGLISH_NOTES:
            for kind, parts in note.fits:
                for form in parts[0] if kind == "term" else parts[0][:1]:
                    words = " and ".join([form, *(part[0] for part in parts[1:])])
                    if kind == "hint":
                        self.assertIn(note, lookup.typical_mistakes(words))
                        self.assertNotIn("hint", [found[1] for found in lookup._fitting(f"is this correct: {words}?")])
                        continue
                    question = {"term": f"please explain {words}", "words": f"what is the difference between {words}"}.get(kind, f"is this correct: {words}?")
                    self.assertIn(note, lookup.grammar(question), question)
            self.assertTrue(note.more, f"no more examples: {note.text[:60]}")
            self.assertLessEqual(note.easy.count("\n"), 4, note.easy)
            self.assertFalse(re.search(r'"|“[^”]*“|”[^“]*”|\s\s', note.easy), note.easy)
            self.assertLess(len(note.text), 800, note.text[:60])
            for text in (note.text, *note.more):
                self.assertNotIn('"', text, "a quotation mark is missing")
                self.assertEqual(text.count("“"), text.count("”"), text[:60])


class WordForms(unittest.TestCase):
    """Questions such as "What is the past tense of teach?". The word list on the PC has mistakes, so this one has them too."""
    WORDS = {"teach": ("verb", "p:taught d:taught i:teaching 3:teaches"), "work": ("verb noun", "p:worked d:worked i:working 3:works s:works"),
             "eat": ("verb", "p:ate d:eaten i:eating 3:eats"), "give": ("verb", "p:gave d:given i:giving"), "put": ("verb", "p:put d:put i:putting"),
             "bite": ("verb noun", "p:bit d:bit s:bites"), "learn": ("verb", "p:learned d:learned"), "china": ("noun", "s:chinas"),
             "sheep": ("noun", "s:sheeps"), "homework": ("noun", "s:homeworks"), "quiz": ("noun", ""), "child": ("noun", "s:children"),
             "person": ("noun", "s:persons"), "people": ("noun", "s:peoples"), "hundred": ("noun", "s:hundreds"), "trousers": ("noun", "s:trousers"),
             "foot": ("noun verb", "s:feet 3:foots p:footed d:footed"), "baby": ("noun", "s:babies"), "scenery": ("noun", "s:sceneries"),
             "good": ("adjective", "r:better t:best"), "tall": ("adjective", "r:taller t:tallest"), "likely": ("adjective", "t:likeliest"),
             "polite": ("adjective", "r:politer t:politest"), "expensive": ("adjective", ""), "dead": ("adjective", ""), "curious": ("adjective", "r:curiouser")}
    BASES = {"taught": "teach", "went": "go", "children": "child", "better": "good", "teaches": "teach", "sheeps": "sheep"}
    ready = True

    def look_up(self, word):
        from lumen.dictionary import FORM_NAMES
        if word in self.BASES:
            return {"word": word, "senses": [], "forms": [], "base": {"word": self.BASES[word]}}
        if word not in self.WORDS:
            return None
        parts, codes = self.WORDS[word]
        listed = [{"name": FORM_NAMES[code[0]], "word": code[2:]} for code in codes.split()]
        return {"word": word, "senses": [{"part": part} for part in parts.split()], "forms": forms.corrected(word, listed), "base": None}

    def ask(self, question):
        with mock.patch.object(lookup, "DICTIONARY", self):
            found = lookup.word_form(question)
        return found and found["text"]

    def test_verbs(self):
        self.assertEqual(self.ask("What is the past tense of 'teach'?"),
                         "The past tense of “teach” is “taught”.\n\nAll three forms: teach, taught, taught. It is an irregular verb.")
        for question, words in {"past tense of work": "work, worked, worked. It is a regular verb", "whats the past participle of eat": "is “eaten”",
                                "past tense of to put": "is “put”", "past tense of give up": "give up, gave up, given up", "the third form of bite": "is “bitten”",
                                "past tense of taught": "“Taught” is already the past tense of “teach”", "past participle of learn": "“learned” or “learnt”",
                                "past tense of teaches": "The past tense of “teach” is “taught”", "past tense of can": "is “could”", "past tense of are": "is “were”",
                                "what is the -ing form of put?": "The -ing form of “put” is “putting”."}.items():
            self.assertIn(words, self.ask(question) or "", question)

    def test_plurals(self):
        for question, words in {"What is the plural of “sheep”?": "is also “sheep”", "plural of child": "“children”: one child, two children", "plural of quiz": "“quizzes”",
                                "can you tell me the plural of homework please": "“Homework” is uncountable", "plural of a person": "“people”: one person, two people",
                                "plural of people": "“People” is already plural", "what is the singular of children": "“child”: one child, two children",
                                "plural of hundred": "“two hundred people”", "plural of this": "is “these”"}.items():
            self.assertIn(words, self.ask(question) or "", question)

    def test_comparatives(self):
        for question, words in {"comparative of good": "good, better, the best", "superlative of tall": "is “the tallest”", "comparative of likely": "“likelier”",
                                "comparative of polite": "“more polite” or “politer”", "comparative of expensive": "more expensive, the most expensive",
                                "comparative of curious": "is “more curious”", "superlative of better": "“Better” is already the comparative of “good”"}.items():
            self.assertIn(words, self.ask(question) or "", question)

    def test_other_questions_go_to_the_ai(self):
        for question in ("what is the past tense", "what was the past of china", "plural of trousers", "plural of the", "plural of sheeps", "comparative of dead",
                         "write a story with the past tense of teach", "past tense of teach and how do i use it", "past tense of xyzzy", "the plural of teach"):
            self.assertIsNone(self.ask(question), question)
        with mock.patch.object(lookup, "DICTIONARY", mock.Mock(ready=False)):
            self.assertIsNone(lookup.word_form("past tense of teach"))

    def test_wrong_forms_in_a_message(self):
        with mock.patch.object(lookup, "DICTIONARY", self):
            for text, facts in {"The childs teached me.": {"childs": "“childs” is wrong. The plural of “child” is “children”.",
                                                           "teached": "“teached” is wrong. The past tense of “teach” is “taught”, and the past participle is “taught”."},
                                "MY FOOTS HURT": {"foots": "“foots” is wrong. The plural of “foot” is “feet”."},
                                "two sheeps, many homeworks": {"sheeps": "“sheeps” is wrong. The plural of “sheep” is “sheep”.",
                                                               "homeworks": "“homeworks” is wrong. “homework” is uncountable, so it has no plural."},
                                "the babys like the sceneries": {"babys": "“babys” is wrong. The plural of “baby” is “babies”.",
                                                                 "sceneries": "“sceneries” is wrong. “scenery” is uncountable, so it has no plural."},
                                "The company foots the bill. She works and teaches.": {}, "the child's quizzes, the children's babies": {}}.items():
                self.assertEqual(lookup.wrong_forms(text), facts)
            asked = []

            async def ask(messages, *_, **__):
                asked.append(messages[-1]["content"])
                return {"language": "english", "corrected": "The children depend on me.", "mistakes": []}
            with mock.patch.object(llm, "ask_json", ask):
                asyncio.run(coach.check("The childs depends of me."))
        self.assertIn("The plural of “child” is “children”.\n\nSay “depend on”", asked[0])      # the exact fact, then the note about "depend"
        self.assertNotIn("Most nouns take -s", asked[0])

    def test_the_real_dictionary(self):
        if not lookup.DICTIONARY.ready:
            self.skipTest("the dictionary is not on this PC")
        listed = {(form["name"], form["word"]) for word in ("sheep", "water", "quiz", "lay", "gossip", "beat") for form in lookup.DICTIONARY.look_up(word)["forms"]}
        self.assertLessEqual({("plural", "sheep"), ("plural", "quizzes"), ("past tense", "laid"), ("past tense", "gossiped"), ("past participle", "beaten")}, listed)
        self.assertFalse({("plural", "sheeps"), ("plural", "waters"), ("past tense", "gossipped")} & listed)
        right = """across princess address stomachs buses cactuses knives leaves works studies researches news series means viruses photos glasses hundred
            needed seed speed hanged lighted learned costed strived stopped travelled planned panicked visited tied discuss canvass codes squids
            canceled traveled signaled quarreled worshiped hyphenated paralleled misspelled My teacher is Mr Childs"""
        self.assertEqual(lookup.wrong_forms(right), {})
        wrong = "goed buyed payed writed catched cutted stoped prefered lifes shelfs tooths mens citys boxs informations luggages potatos thiefs"
        self.assertEqual(set(lookup.wrong_forms(wrong)), set(wrong.split()))


class Words(unittest.TestCase):
    def test_the_dictionary_on_this_pc_comes_first(self):
        class Here:
            ready = True

            @staticmethod
            def look_up(word):
                senses = [{"part": "verb", "meaning": "move with your legs", "examples": ["Run!"]}]
                return {"run": {"word": "run", "sound": "rʌn", "senses": senses, "base": None},
                        "ran": {"word": "ran", "sound": "", "senses": [], "base": {"word": "run", "names": ["past tense"], "senses": senses}}}.get(word)

        async def website(*_):
            raise AssertionError("The website is not needed")
        with mock.patch.object(lookup, "DICTIONARY", Here), mock.patch.object(lookup, "_get_json", website):
            run, ran = (asyncio.run(lookup.define(word)) for word in (" Run ", "ran"))
            self.assertIsNone(asyncio.run(lookup.define("unknown", online=False)))
        self.assertEqual((run["sound"], run["meanings"]), ("/rʌn/", [{"part": "verb", "meaning": "move with your legs", "example": "Run!"}]))
        self.assertEqual([item["meaning"] for item in ran["meanings"]], ["past tense of “run”", "move with your legs"])

    def test_the_website_gives_the_main_meaning(self):
        def item(part, *meanings):
            return {"partOfSpeech": part, "definitions": [{"definition": meaning} for meaning in meanings]}

        async def reply(*_):
            return [{"word": "lend", "meanings": [item("noun", "The lumbar region; loin.")]},
                    {"word": "lend", "meanings": [item("verb", "(archaic) To give.", "To let someone use something for a time.", "To help.")]}]
        with mock.patch.object(lookup, "DICTIONARY", mock.Mock(ready=False)), mock.patch.object(lookup, "_get_json", reply):
            found = asyncio.run(lookup.define("lend"))
        self.assertEqual(found["meanings"][0], {"part": "verb", "meaning": "To let someone use something for a time.", "example": ""})


def correction(corrected, *mistakes, language="english"):
    return {"language": language, "corrected": corrected, "mistakes": [
        dict(zip(("wrong", "right", "why", "kind"), item)) for item in mistakes]}


class Corrections(unittest.TestCase):
    def test_real_mistake(self):
        found = coach._verified("yesterday i go home", correction("Yesterday I went home.", ("go", "went", "It is past.", "verb tense")))
        self.assertEqual(found["mistakes"][0]["right"], "went")
        self.assertEqual(found["parts"], [["same", "Yesterday I "], ["removed", "go"], ["added", "went"], ["same", " home"], ["same", "."]])

    def test_small_things_are_ignored(self):
        self.assertIsNone(coach._verified("i dont know", correction("I don't know.", ("i", "I", "Capital letter.", "spelling"))))

    def test_digits_are_not_a_mistake(self):
        self.assertIsNone(coach._verified("teach me 3 words", correction("Teach me three words.", ("3", "three", "Use words.", "other"))))
        found = coach._verified("he have 3 cat", correction("He has three cats.", ("have", "has", "He needs “has”.", "verb form"),
                                                               ("cat", "cats", "More than one.", "singular / plural"), ("3", "three", "Use words.", "other")))
        self.assertEqual([item["right"] for item in found["mistakes"]], ["has", "cats"])
        self.assertNotIn(["removed", "3"], found["parts"])

    def test_made_up_mistakes_are_dropped(self):
        found = coach._verified("She like tea", correction("She likes tea", ("like", "likes", "She needs -s.", "verb form"),
                                                           ("teas", "tea", "Made up.", "other")))
        self.assertEqual(len(found["mistakes"]), 1)

    def test_every_mistake_must_change_the_sentence(self):
        for before, after, pairs, expected in (
            ("my friend said me that he hates me", "My friend told me that he hates me.", [("said", "told"), ("me", "")], [("said", "told")]),
            ("can i say can you borrow me your book", "Can I say, can you lend me your book?", [("borrow", "lend"), ("can you", "can I")],
             [("borrow", "lend")]),
            ("teach me words about weather", "Teach me words about the weather.", [("about", "the")], [("about", "about the")]),
            ("i went to cinema", "I went to the cinema.", [("", "the")], [("", "the")]),
            ("he go to school and she go home", "He goes to school and she goes home.", [("go", "goes")], [("go", "goes")]),
            ("i dont know what should i do", "I don't know what I should do.", [("should i", "I should")], [("should i", "I should")]),
        ):
            with self.subTest(before):
                found = coach._verified(before, correction(after, *((wrong, right, "Why.", "other") for wrong, right in pairs)))
                self.assertEqual([(item["wrong"], item["right"]) for item in found["mistakes"]], expected)

    def test_leaving_words_out_is_not_a_correction(self):
        for before, after in (("It depends of course on the weather.", "It depends on the weather."), ("He is married with two children.", "He has two children.")):
            self.assertIsNone(coach._verified(before, correction(after)), before)
        for before, after in (("he told to me", "He told me"), ("i want to make a party", "I want to have a party"), ("i want return back", "I want to return"),
                              ("i very like it of course", "I really like it")):
            self.assertIsNotNone(coach._verified(before, correction(after)), before)
        learned = "i learned a lot of knowledge here", correction("I learned a lot here")
        self.assertIsNone(coach._verified(*learned))
        self.assertIsNotNone(coach._verified(*learned, rules="Say “gain knowledge”."))         # a checked rule explains it

    def test_an_answer_is_not_a_correction(self):
        self.assertIsNone(coach._verified("how can i speak better", correction("Practise with a friend every single day")))

    def test_short_broken_sentence_is_still_corrected(self):
        self.assertIsNotNone(coach._verified("he dont has money", correction("He doesn't have any money")))

    def test_other_languages_become_english(self):
        found = coach._verified("我想去图书馆", correction("I want to go to the library", language="Chinese"))
        self.assertTrue(found["translation"])

    def test_essays_also_check_punctuation(self):
        reply = correction("However, I disagree.")
        self.assertIsNone(coach._verified("however I disagree", reply))
        self.assertIsNotNone(coach._verified("however I disagree", reply, formal=True))

    def test_splitting_keeps_every_letter(self):
        text = "First sentence. Second one!\n\nNew part, e.g. this \"quote.\" And 3.5 more?  " + "Long sentence here. " * 60
        pieces = coach.split_text(text)
        self.assertEqual("".join(pieces), text)
        self.assertTrue(all(len(piece) <= 370 for piece in pieces))

    def test_quiz_has_one_right_answer(self):
        store = Store(":memory:")
        self.addCleanup(store.close)
        store.add_word("resilient", "able to recover quickly", "She is resilient.")
        for level in range(40):
            words = store.words()
            question = coach.make_question(words[0] | {"level": level % 4}, words)
            if question["type"] == "choice":
                self.assertEqual(question["choices"].count("able to recover quickly"), 1)
                self.assertEqual(len(set(question["choices"])), 4)
            else:
                self.assertNotIn("resilient", question["question"].lower())


class Memory(unittest.TestCase):
    def test_words_come_back_later_each_time(self):
        store = Store(":memory:")
        self.addCleanup(store.close)
        word = store.add_word("bank", "a place for money")
        self.assertEqual(len(store.due_words()), 1)
        for days in (1, 3, 7):
            word = store.review_word(word["id"], True)
            self.assertAlmostEqual((word["due"] - time.time()) / DAY, days, places=2)
        self.assertEqual(store.due_words(), [])
        word = store.review_word(word["id"], False)
        self.assertEqual(word["level"], 0)
        self.assertLess(word["due"] - time.time(), 700)

    def test_saved_after_restart(self):
        with tempfile.TemporaryDirectory() as folder:
            file = Path(folder) / "data" / "lumen.db"
            store = Store(file)
            chat = store.new_chat("chat", "Hello")
            store.add_message(chat["id"], "user", "Hello")
            store.save_settings({"level": "C1"})
            store.close()
            again = Store(file)
            self.assertEqual(again.messages(chat["id"])[0]["text"], "Hello")
            self.assertEqual(again.settings()["level"], "C1")
            again.delete_chat(chat["id"])
            self.assertEqual(again.messages(chat["id"]), [])
            again.close()


def plan(**changes):
    return {"goal": "Know something.", "missing": "nothing", "action": "answer", "question": "", "options": [], "target": "",
            "search": "", "topic": "", "kind": "explain", "points": []} | changes


class WithFakeAI(unittest.TestCase):
    """The whole app, with a stand-in for the AI that gives prepared replies."""

    def setUp(self):
        self.plan, self.words, self.fix = plan(), ["Great question! ", "Use “since” ", "for a point in time."], correction("")
        self.asked, self.started, self.steps, self.needed = [], [], [], {}

        async def ask_json(messages, form, **_):
            self.asked.append(messages)
            if isinstance(self.plan, Exception):
                raise self.plan
            if form is brain.STEPS_FORM:
                return {"steps": self.steps.pop(0)}
            if form is brain.NEEDED_FORM:
                why = self.needed[messages[-1]["content"].rpartition("The number: ")[2]]
                return {"asked": "", "why": why, "needed": bool(why)}
            return self.fix if form is coach.CORRECTION_FORM else dict(self.plan)

        async def stream_text(messages, max_tokens=0, **_):
            self.asked.append(messages)
            self.longest = max_tokens
            for word in self.words:
                yield word

        async def status():
            return {"running": True, "model_ready": True, "model": "test"}

        async def nothing(*_):
            return None
        for place, name, fake in ((llm, "ask_json", ask_json), (llm, "stream_text", stream_text), (llm, "status", status),
                                  (lookup, "facts", nothing), (lookup, "define", nothing)):
            self.enterContext(mock.patch.object(place, name, fake))
        self.store = Store(":memory:")
        open_things = launcher.Launcher(APPS, {}, self.started.append, lambda: self.store.settings()["shortcuts"])
        self.client = self.enterContext(TestClient(create_app(self.store, open_things, wake_ai=False),
                                                   base_url=f"http://127.0.0.1:{config.PORT}"))

    def send(self, message, chat_id=None):
        reply = self.client.post("/api/chat", json={"message": message, "chat_id": chat_id})
        self.assertEqual(reply.status_code, 200, reply.text)
        events = [json.loads(line) for line in reply.text.splitlines()]
        self.chat_id = events[0]["chat_id"]
        return {event["type"]: event for event in events}

    def test_answer_without_filler(self):
        events = self.send("How can I learn faster?")
        self.assertEqual(events["answer"]["text"], "Use “since” for a point in time.")
        self.assertIn("done", events)

    def test_the_kind_and_the_length_of_an_answer(self):
        self.client.put("/api/settings", json={"corrections": False})            # so the last thing the AI was asked is the answer

        def told(kind, length):
            self.plan = plan(kind=kind, points=["what to do first", "how to stay calm"])
            self.assertEqual(self.client.put("/api/settings", json={"answer_length": length}).json()["answer_length"], length)
            self.send("i have my first job interview tomorrow")
            return self.asked[-1][0]["content"]
        for kind, length, words, points, longest in (
                ("short", "auto", "in 1 to 4 sentences", False, 450), ("language", "auto", "about 60 to 120 words", False, 600), ("language", "detailed", "about 120 to 200 words", False, 1200),
                ("language", "short", "in 1 to 4 sentences", False, 600), ("explain", "auto", "about 120 to 220 words", True, 900), ("write", "auto", "an email 60 to 130 words", True, 1000),
                ("short", "short", "in 1 to 4 sentences", False, 450), ("explain", "short", "in 1 to 4 sentences", False, 900), ("write", "short", "as short as possible", True, 1000),
                ("short", "detailed", "about 250 to 400 words", True, 900), ("explain", "detailed", "about 250 to 400 words", True, 1800), ("write", "detailed", "an email 120 to 220 words", True, 2000)):
            with self.subTest(kind=kind, length=length):
                text = told(kind, length)
                self.assertIn(words, text)
                self.assertEqual("what to do first; how to stay calm" in text, points)
                self.assertEqual(self.longest, longest)
        self.assertEqual(self.client.put("/api/settings", json={"answer_length": "very long"}).status_code, 422)
        self.assertEqual(self.client.get("/api/settings").json()["answer_length"], "detailed")

    def test_a_checked_note_can_be_detailed(self):
        note = lookup.whole_answer("what is the difference between borrow and lend")
        self.client.put("/api/settings", json={"answer_length": "detailed"})
        answer = self.send("what is the difference between borrow and lend")["answer"]
        self.assertTrue(answer["checked"])
        self.assertEqual(answer["text"], "\n\n".join((note.text, note.easy, note.examples)))

    def test_calculations_are_exact(self):
        self.client.put("/api/settings", json={"corrections": False})
        self.plan, question = plan(kind="calculate", goal="know the final price"), "a shirt costs RM80 and i get 25% off"
        right = [{"what": "price", "unit": "RM", "calculate": "80 * (1 - 25/100)"}]
        self.steps, self.words = [[{"what": "price", "unit": "RM", "calculate": "80 - 20"}], right, right], ["You pay ", "RM60."]
        events = self.send(question)
        self.assertIn("20 is not in the question", self.asked[-3][-1]["content"])        # the AI gets a second try
        self.assertNotIn("20 is not in the question", self.asked[-2][-1]["content"])     # and has to find the same result again
        self.assertIn("1. price: 80 × (1 − 25 ÷ 100) = RM60", self.asked[-1][0]["content"])
        self.assertEqual(events["goal"]["next"], "Calculating")
        self.assertEqual(events["answer"]["text"], "You pay RM60.\n\nHow to get it:\n- Price: 80 × (1 − 25 ÷ 100) = RM60")
        self.steps, self.words = [right, right], ["You pay RM20."]                              # a wrong number never stays in the answer
        self.client.put("/api/settings", json={"answer_length": "short"})
        self.assertEqual(self.send(question)["answer"]["text"], "Price: RM60.")

    def test_two_results_have_to_agree(self):
        self.client.put("/api/settings", json={"corrections": False, "answer_length": "short"})
        self.plan, question, self.words = plan(kind="calculate"), "a shirt costs RM80 and i get 25% off", ["Fine."]
        right, wrong, worse = ([{"what": "price", "unit": "RM", "calculate": text}] for text in ("80 * (1 - 25/100)", "80 * 25/100", "80 + 25"))
        for written, steps_left, sure in (([right, right, wrong], 1, True), ([wrong, right, right, wrong], 1, True), ([right, wrong, worse, [], [], [], []], 0, False)):
            self.steps = list(written)
            answer = self.send(question)["answer"]["text"]
            self.assertEqual((len(self.steps), prompts.NOT_SURE not in answer), (steps_left, sure), written)
        self.assertEqual(answer, f"Fine.\n\nHow to get it:\n- Price: 80 × (1 − 25 ÷ 100) = RM60\n\n{prompts.NOT_SURE}")

    def test_shows_the_result_that_came_most_often(self):
        self.client.put("/api/settings", json={"corrections": False, "answer_length": "short"})
        self.plan, self.words, self.needed = plan(kind="calculate"), ["Fine."], {"two": "There are two tickets."}
        question = "two tickets cost 54 dollars. a child pays half of the price for an adult. how much is the ticket for the child"
        weak, wrong = ([{"what": "price", "unit": "dollars", "calculate": text}] for text in ("54 / 3", "54 * 2 - 54 - 54"))
        for written, price in (([weak, weak, wrong, weak], "18 dollars"), ([weak, wrong, weak, []], "0 dollars")):          # 3 times 0.4 is more than 1
            self.steps = [*written, [], [], []][:7]
            answer = self.send(question)["answer"]["text"]
            self.assertIn(f"= {price}\n", answer)
            self.assertTrue(answer.endswith(prompts.NOT_SURE))

    def test_a_number_that_is_not_needed(self):
        self.client.put("/api/settings", json={"corrections": False})
        self.plan, self.words = plan(kind="calculate"), ["You lost 1,399."]
        self.steps, self.needed = [[{"what": "lost", "unit": "", "calculate": "3899 - 2500"}]] * 2, {"15": ""}
        answer = self.send("my iphone 15 cost 3899 and i sold it for 2500. how much did i lose")["answer"]["text"]
        self.assertEqual(answer, "You lost 1,399.\n\nHow to get it:\n- Lost: 3,899 − 2,500 = 1,399")

    def test_a_forgotten_number(self):
        self.client.put("/api/settings", json={"corrections": False, "answer_length": "short"})
        self.plan, self.words = plan(kind="calculate"), ["You have 1 hour 40 minutes."]
        question = "I finish work at 6:45 pm and the shop closes at 9 pm. The bus takes 35 minutes. How much time do I have in the shop?"
        forgets, right = ([{"what": "time in the shop", "unit": "minutes", "calculate": text}] for text in ("21:00 - 18:45", "21:00 - 18:45 - 0:35"))
        self.steps, self.needed = [forgets, right, forgets, right], {"35 minutes": "I come to the shop later. So the time is shorter."}
        self.assertEqual(self.send(question)["answer"]["text"], "You have 1 hour 40 minutes.")
        self.assertIn("The steps forget 35 minutes from the question, but it changes the answer: I come to the shop later. Keep the other steps", self.asked[-4][-1]["content"])
        self.assertTrue(self.asked[-3][-1]["content"].endswith("How much time do I have in the shop?"))          # once more from the beginning, and without the goal
        self.steps = [forgets] * 7                          # the same mistake again and again is no proof
        self.assertTrue(self.send(question)["answer"]["text"].endswith(f"= 135 minutes (2 hours 15 minutes)\n\n{prompts.NOT_SURE}"))

    def test_says_when_a_calculation_was_not_checked(self):
        self.client.put("/api/settings", json={"corrections": False})
        self.plan = plan(kind="calculate")
        self.steps = [[{"what": "price", "unit": "RM", "calculate": "about 60"}]] * 7
        answer = self.send("a shirt costs RM80 and i get 25% off")["answer"]
        self.assertEqual([len(asked) for asked in self.asked[1:8]], [2, 4, 6, 2, 4, 6, 2])          # two corrections, and then from the beginning
        self.assertTrue(answer["text"].endswith(prompts.NOT_CHECKED))
        self.assertIn("Work it out step by step", self.asked[-1][0]["content"])
        self.assertEqual(self.client.get(f"/api/chats/{self.chat_id}").json()["messages"][-1]["text"], answer["text"])

    def test_notices_that_the_user_is_lost(self):
        for message in ("i still don't understand", "I dont understand", "sorry, i didnt get it", "i do not really understand this", "I'm confused", "i am still confused",
                        "it is not clear", "explain it again", "can you explain that in a simpler way", "i cannot understand why", "still not understand", "I don’t get it",
                        "it isn't clear", "i can not understand"):
            self.assertTrue(brain._is_lost(message), message)
        for message in ("what does understand mean", "i understand now", "is it clear", "my parents don't understand me", "i don't understand my boss", "i don't get enough sleep",
                        "i don't understand why my friend hates me", "what is the difference between confused and confusing", "explain the present perfect",
                        "i don't understand the difference between borrow and lend", "yes", "no", "ok thanks", "can i get a coffee", "i can understand it", "no, i understand", "do you understand me", "did you get it"):
            self.assertFalse(brain._is_lost(message), message)
        self.assertTrue(brain._is_lost("i don't understand the difference between borrow and lend", note=lookup.whole_answer("borrow or lend?")))
        for answer, lost in (("no", True), ("No, not really.", True), ("sorry, no", True), ("yes", False), ("no problem", False)):
            self.assertEqual(brain._is_lost(answer, f"An explanation.\n\n{prompts.CLEARER}"), lost, answer)

    def test_explains_again_in_another_way(self):
        lost = "i still don't understand"
        self.send(lost)                                                      # nothing was explained yet
        self.assertNotIn("Anna and Ben", str(self.asked))
        note = lookup.whole_answer("what is the difference between borrow and lend")
        self.assertEqual(self.send("what is the difference between borrow and lend")["answer"]["text"], note.text)
        chat, before = self.chat_id, len(self.asked)
        first, second = self.send(lost, chat)["answer"], self.send("no", chat)["answer"]
        self.assertTrue(first["text"].startswith("Ben needs a pen") and first["checked"], first)
        self.assertTrue(second["text"].startswith(note.examples) and second["checked"], second)
        self.assertNotIn("What the user really wants", str(self.asked[before:]))
        third = self.send(lost, chat)["answer"]                              # everything checked was shown, so now the AI tries
        self.assertIn("use the names Anna and Ben", str(self.asked[before:]))
        self.assertFalse(third.get("checked"))

    def test_the_same_examples_are_not_shown_twice(self):
        self.send("what is the difference between borrow and lend")
        first = self.send("give me one more example", self.chat_id)["answer"]
        second = self.send("give me one more example", self.chat_id)["answer"]
        self.assertTrue(first["checked"] and "I borrowed two books" in first["text"])
        self.assertNotIn("I borrowed two books", second["text"])

    def test_feedback_is_about_the_corrected_text_and_its_length(self):
        self.fix = correction("Many students use AI every day.", ("student", "students", "Many is plural.", "plural"))
        exact = "Your text is too short: 6 words. This exam task needs at least 250."
        example, length = {"what": "No example.", "how": "Add one."}, {"what": "Only 6 words, but 250 are needed.", "how": "Add a reason for each side."}
        for kind, improve, points in (
                ("ielts2", [example], [exact, "No example."]), ("ielts2", [example, length], [exact, "No example."]), ("essay", [example], ["No example."])):
            self.plan = {"good": ["Clear."], "improve": improve, "answers_task": "Not yet."}
            reply = self.client.post("/api/writing", json={"text": "Many student use AI every day.", "kind": kind, "task": "AI at school"})
            feedback = [json.loads(line) for line in reply.text.splitlines()][-2]
            self.assertEqual([item["what"] for item in feedback["improve"]], points)
            if length in improve:
                self.assertEqual(feedback["improve"][0]["how"], "Add a reason for each side.")
            self.assertEqual(self.asked[-1][1]["content"], "Many students use AI every day.")
            self.assertEqual("too short" in self.asked[-1][0]["content"], kind == "ielts2")

    def test_opens_its_own_pages(self):
        for message, page in (("open the dictionary", "dictionary"), ("Open my words.", "words"), ("show me my word list", "words"), ("show my saved words", "words"), ("go to the speaking page", "speak"),
                              ("can you open the write page please", "write"), ("open my cards", "cards"), ("words of the day", "cards"), ("Today's words", "cards"), ("flashcards", "cards"), ("show me the words of the day", "cards"), ("open the cards page", "cards"),
                              ("show me today's words", "cards"), ("open lumen's settings page", "settings"), ("open the chat page", "chat")):
            answer = self.send(message)["answer"]
            self.assertEqual((answer["page"], answer["go"]), (page, True), message)
        for message in ("open word", "open settings", "open cambridge dictionary", "open card", "open cards against humanity", "show me words about weather", "show me vocabulary", "show me the words", "open words", "open the page", "write a page about my dog"):
            self.assertIsNone(brain._own_page(message), message)
        self.plan = plan(action="open", target="Write page")
        self.assertEqual(self.send("take me to the place where you check texts")["answer"]["page"], "write")
        self.assertEqual(self.started, [])

    def test_no_buttons_for_things_it_cannot_do(self):
        self.plan = plan(action="ask", goal="check the user's essay", missing="the essay", question="Please paste your essay here so I can check it.",
                         options=["Paste the text", "Upload a file"])
        answer = self.send("i need to check my essay")["answer"]
        self.assertEqual((answer["options"], answer["page"]), ([], "write"))
        self.assertTrue(answer["text"].startswith("Please paste your essay here so I can check it. For a long text, the Write page"))
        saved = self.client.get(f"/api/chats/{self.chat_id}").json()["messages"][-1]
        self.assertEqual(saved["extra"]["page"], "write")
        self.plan = plan(action="ask", goal="summarize a text", missing="the text", question="Which text is it?", options=["Upload a file", "A web page"])
        answer = self.send("can you summarize it")["answer"]
        self.assertEqual((answer["text"], answer["options"], answer["page"]), ("Can you paste your text here?", [], ""))

    def test_the_ai_does_not_hear_the_name_of_the_level(self):
        for plan_ in (plan(), plan(action="chat")):
            self.plan = plan_
            self.send("i want to learn faster this year")
        asked = str(self.asked)
        self.assertTrue("Use everyday words and clear, simple sentences." in asked)
        self.assertFalse(re.search(r"\b(?:A2|B1|B2|C1)\b", asked))

    def test_knows_the_time_of_day(self):
        for hour, part in ((6, "morning"), (13, "afternoon"), (22, "evening"), (23, "night"), (2, "night")):
            self.assertEqual(brain._today(datetime(2026, 12, 22, hour, 35)), f"Tuesday, 22 December 2026, and it is {part} now")

    def test_a_sentence_after_filler_starts_with_a_capital_letter(self):
        for words, answer in ((["Sure, ", "would you like ", "milk?"], "Would you like milk?"), (["milk ", "is good."], "milk is good."), (["Sure!"], "Sure!")):
            self.words = words
            self.assertEqual(self.send("hello there my friend")["answer"]["text"], answer)

    def test_asks_when_something_is_missing(self):
        self.plan = plan(action="ask", question="Who is the email for?", options=["My teacher", "My boss", "My boss", ""])
        events = self.send("help me write an email")
        self.assertEqual((events["answer"]["text"], events["answer"]["options"]), ("Who is the email for?", ["My teacher", "My boss"]))

    def test_chatting_uses_its_own_instructions(self):
        self.plan = {"goal": "say hello", "missing": "nothing", "action": "chat"}
        self.words = ["Hi Sam! ", "What do you study?"]
        events = self.send("hi, my name is Sam")
        self.assertEqual(events["answer"]["text"], "Hi Sam! What do you study?")
        self.assertIn("just talking to you", self.asked[1][0]["content"])
        self.assertEqual(events["goal"]["text"], "")

    def test_a_checked_note_is_shown_word_for_word(self):
        events = self.send("what is the difference between borrow and lend")
        self.assertIn("“Borrow” = take something and give it back later", events["answer"]["text"])
        self.assertTrue(events["answer"]["checked"])
        self.assertEqual(len(self.asked), 1)                      # only the check of the user's English
        examples = self.send("ok, one more example please", self.chat_id)["answer"]
        self.assertIn("“I borrowed two books from the library.”", examples["text"])
        self.send("i don't understand", self.chat_id)             # now the AI explains it, with the same facts
        self.plan = plan(goal="understand the difference between borrow and lend")
        self.send("i still don't understand", self.chat_id)
        self.assertIn("Copy your example sentences from here", self.asked[-2][0]["content"])
        self.assertIn("My brother lent me his jacket.", self.asked[-2][0]["content"])

    def test_is_this_sentence_right(self):
        rule = "“Agree” is a verb"
        for message, correct, start in (
            ("can i say 'i am agree with you'", "I agree with you.", f"No, say “I agree with you”.\n\n{rule}"),
            ("which is correct: 'i am agree' or 'i agree'", "“I agree”", f"The right one is “I agree”.\n\n{rule}"),
            ("is 'i am agree' right?", "I am agree.", rule),          # the AI got it wrong, so only the checked rule is shown
        ):
            with self.subTest(message):
                self.plan = {"correct": correct}
                events = self.send(message)
                self.assertTrue(events["answer"]["text"].startswith(start), events["answer"]["text"])
                self.assertTrue(events["answer"]["checked"])

    def test_is_that_right_can_be_about_an_earlier_message(self):
        self.send("he suggested me to go")
        self.plan = plan(goal="know if 'I am agree' is correct") | {"correct": "I agree"}
        self.assertTrue(self.send("is it correct?", self.chat_id)["answer"]["text"].startswith("No, say “I agree”."))

    def test_words_in_quotes_are_a_question_not_a_mistake(self):
        self.plan, self.fix = {"correct": "I agree"}, correction("Is “I agree” right?", ("am agree", "agree", "It is a verb.", "verb form"))
        self.assertFalse(self.send("is 'I am agree' right?")["correction"]["checked"])
        self.assertEqual(self.store.recent_mistakes(), [])
        self.send("my teacher say 'I am agree' is wrong")
        self.assertIn("my teacher say “…” is wrong", self.asked[-1][-1]["content"])
        self.send("she said \"i goed home\" and left")                 # nothing is asked, so the quoted words are checked too
        self.assertIn("i goed home", self.asked[-1][-1]["content"])

    def test_the_second_one_is_not_a_word(self):
        self.send("what does the second one mean")
        self.assertEqual(len(self.asked), 3)                      # the AI works out what it is: think, answer, check
        self.asked.clear()
        self.send("what does last mean")
        self.assertEqual(len(self.asked), 2)                      # a real word needs no thinking: answer, check

    def test_a_question_mark_in_an_answer_does_not_stop_a_question(self):
        self.words = ["Ask yourself: when did it start?"]
        self.send("What is the difference between since and for?")
        self.plan = plan(action="ask", question="Who is the email for?")
        self.assertEqual(self.send("help me write an email", self.chat_id)["answer"]["text"], "Who is the email for?")

    def test_the_same_question_is_not_repeated(self):
        self.plan = plan(action="ask", question="Who is the email for?", missing="who the email is for")
        self.send("help me write an email")
        self.assertEqual(self.send("i don't know", self.chat_id)["answer"]["text"], "Use “since” for a point in time.")
        self.assertIn("who the email is for", self.asked[-2][0]["content"])      # so the answer says what was assumed

    def test_two_questions_in_a_row_are_the_limit(self):
        for number, message in enumerate(("help me with homework", "math", "geometry")):
            self.plan = plan(action="ask", question=f"Question {number}?")
            answer = self.send(message, self.chat_id if number else None)["answer"]["text"]
            self.assertEqual(answer, f"Question {number}?" if number < 2 else "Use “since” for a point in time.")
        self.plan = plan(action="ask", question="Something new?")
        self.assertEqual(self.send("fix it", self.chat_id)["answer"]["text"], "Something new?")

    def test_remembers_the_conversation(self):
        self.send("My cat is called Milo")
        self.asked.clear()
        self.send("What is my cat called?", self.chat_id)
        self.assertIn("Milo", str(self.asked[0]))            # when thinking
        self.assertIn("Milo", str(self.asked[1]))            # when answering

    def test_long_chats_keep_notes(self):
        chat = self.store.new_chat("chat", "Long")
        for number in range(30):
            self.store.add_message(chat["id"], "user" if number % 2 == 0 else "assistant", f"message {number}")
        self.words = ["The user has a cat called Milo."]
        asyncio.run(brain.Brain(self.store, None, None).tidy_memory(chat["id"]))
        self.assertEqual(self.store.chat(chat["id"])["summary"], "The user has a cat called Milo.")
        self.asked.clear()
        self.send("hello again my friend", chat["id"])
        self.assertIn("Milo", str(self.asked[0]))
        self.assertNotIn("message 3'", str(self.asked[0]))

    def test_nothing_is_forgotten_between_long_answers(self):
        """A message is either read again, or it is in the notes."""
        self.words, mind = ["Notes."], brain.Brain(self.store, None, None)
        for size, most in ((5, 1), (1300, 4), (2800, 10), (7000, 20)):
            chat, notes = self.store.new_chat("speak", "Long"), set()
            for number in range(40):
                self.store.add_message(chat["id"], "user" if number % 2 == 0 else "assistant", f"<{number}>" + "x" * (size if number % 2 else 30))
                if number % 2:                                                 # after every answer
                    asyncio.run(mind.tidy_memory(chat["id"]))
                    now = self.store.chat(chat["id"])
                    notes.add(now["summary_upto"])
                    left = self.store.messages(chat["id"], after=now["summary_upto"])
                    self.assertEqual("".join(turn["content"] for turn in mind._history(now, 10 ** 6)[0]), "".join(message["text"] for message in left), (size, number))
            self.assertLessEqual(len(notes) - 1, most, size)                       # and the AI does not write notes all the time

    def test_facts_that_cannot_be_checked(self):
        self.plan = plan(topic="Zorblax Quentin", goal="know who Zorblax Quentin is")
        self.client.put("/api/settings", json={"online_facts": False, "corrections": False})
        self.send("who is Zorblax Quentin")
        self.assertIn("Never guess a person", self.asked[-1][0]["content"])

    def test_live_questions_are_not_guessed(self):
        self.plan = plan(action="current", search="weather today")
        answer = self.send("will it rain today")["answer"]
        self.assertIn("can't see live information", answer["text"])
        self.assertEqual(self.started, [])
        self.client.post("/api/open", json={"id": answer["choices"][0]["id"], "chat_id": self.chat_id})
        self.assertEqual(self.started[0].where, "https://www.google.com/search?q=weather%20today")

    def test_opens_only_what_was_named(self):
        self.plan = plan(action="open", target="YouTube")
        self.assertEqual(self.send("i want to watch youtube")["answer"]["opened"][0]["name"], "YouTube")
        self.started.clear()
        answer = self.send("i am bored")["answer"]
        self.assertEqual((answer["text"], self.started), ("Do you want me to open YouTube?", []))
        self.assertTrue(self.send("yes", self.chat_id)["answer"]["opened"])

    def test_corrections_are_saved_and_can_be_removed(self):
        self.fix = correction("She likes tea", ("like", "likes", "Add -s after she.", "verb form"))
        event = self.send("She like tea")["correction"]
        self.assertEqual(self.client.get("/api/coach").json()["mistakes"][0]["right"], "likes")
        self.client.delete(f"/api/messages/{event['message_id']}/correction")
        self.assertEqual(self.client.get("/api/coach").json()["mistakes"], [])
        self.client.put("/api/settings", json={"corrections": False})
        self.assertNotIn("correction", self.send("She like tea"))

    def test_ai_problem_is_explained_and_can_be_repeated(self):
        self.plan = llm.AIError("The local AI is not running.")
        events = self.send("tell me something nice")
        self.assertEqual(events["error"]["text"], "The local AI is not running.")
        self.plan = plan()
        self.send("tell me something nice", self.chat_id)
        self.assertEqual([m["role"] for m in self.store.messages(self.chat_id)], ["user", "assistant"])

    def test_commands_work_without_the_ai(self):
        self.plan = llm.AIError("off")
        self.assertEqual(self.send("open notepad")["answer"]["text"], "Opening Notepad.")

    def test_speaking_practice(self):
        talk = self.client.post("/api/talks", json={"topic": "cafe"}).json()
        self.assertEqual(talk["messages"][0]["role"], "assistant")
        self.send("i want a coffee please", talk["id"])
        self.assertIn("Role play", self.asked[0][0]["content"])

    def test_the_kind_of_a_mistake_follows_from_the_words(self):
        """The Quiz page brings topics that the user often gets wrong, so the kind has to be right."""
        for wrong, right, named, kind in (
                ("noodle", "noodles", "word order", "singular / plural"), ("two baby", "two babies", "spelling", "singular / plural"), ("like", "likes", "verb form", "verb form"),
                ("should i", "i should", "verb form", "word order"), ("in monday", "on monday", "word choice", "preposition"), ("listen music", "listen to music", "missing word", "preposition"),
                ("a apple", "an apple", "spelling", "a / an / the"), ("", "the", "missing word", "a / an / the"), ("go", "went", "verb tense", "verb tense"),
                ("go", "went", "word order", "other"), ("very like it", "like it very much", "word order", "word order"), ("recieve", "receive", "spelling", "spelling")):
            self.assertEqual(coach._kind(wrong, right, named), kind, (wrong, right, named))
        self.fix = correction("My favourite food is noodles.", ("noodle", "noodles", "Use the plural for food.", "word order"))
        self.assertEqual(self.send("My favourite food is noodle.")["correction"]["correction"]["mistakes"][0]["kind"], "singular / plural")

    def talk(self, topic="free", **settings):
        self.client.put("/api/settings", json={"corrections": False} | settings)
        return self.client.post("/api/talks", json={"topic": topic}).json()["id"]

    def detail(self, message_id, status=200):
        reply = self.client.post(f"/api/messages/{message_id}/detail")
        self.assertEqual(reply.status_code, status, reply.text)
        return {event["type"]: event for event in map(json.loads, reply.text.splitlines())} if status == 200 else reply.json()

    def test_how_long_lumen_talks(self):
        """The user asked for full answers in a free talk. "Auto" gives a long answer to a real question."""
        self.words = ["That is nice. ", "Do you like it?"]
        for topic, length, message, kind in (
                ("free", "short", "I like football.", "short"), ("free", "short", "How can I speak better English?", "short"), ("cafe", "short", "A tea, please.", "short"),
                ("free", "auto", "I like football.", "auto"), ("free", "auto", "How are you?", "auto"), ("free", "auto", "How can I speak better English?", "question"),
                ("free", "detailed", "I like football.", "detailed"), ("free", "detailed", "tell me about japan", "question"),
                ("cafe", "auto", "What do you have for lunch?", "role"), ("cafe", "detailed", "A tea, please.", "long role")):
            with self.subTest(topic=topic, length=length, message=message):
                answer = self.send(message, self.talk(topic, answer_length=length))["answer"]
                self.assertIn(prompts.TALK[kind], self.asked[-1][0]["content"])
                self.assertEqual(self.longest, brain.TALK_SIZE[kind][0])
                self.assertEqual(answer["more"], length != "detailed" and kind != "question")
        self.assertEqual(set(brain.TALK_SIZE), set(prompts.TALK))
        for kind, text in prompts.TALK.items():
            example = text.partition("a good reply is:\n")[2].strip('"')
            if example:                                       # a small AI copies the length of the example
                self.assertEqual((example.count("?"), example[-1]), (1, "?"), kind)
                self.assertGreater(len(example.split()), brain.TALK_SIZE[kind][1] + 20, kind)

    def test_real_questions_and_small_talk(self):
        for message in ("How can I improve my English?", "how can i improve my english", "What do you think about social media?", "Tell me about Japan.", "Why is the sky blue?",
                        "I want to learn programming, but I don't know how to start.", "Hi Lumen, what is the best way to learn words?", "Can you explain the present perfect?",
                        "Can you give me some tips for the exam?", "I went to the beach. What should I do when it is so hot?", "How do I say this in English?"):
            self.assertTrue(brain._wants_to_know(message), message)
        for message in ("How are you?", "What about you?", "and how are you today?", "What's your name?", "I like pop music.", "Yes, I did.", "What do you do in your free time?",
                        "I was at school when it started to rain.", "I'm good, how about you?", "Do you like pizza?", "Can you hear me?", "What is your favourite food?",
                        "Where are you from?", "What’s up?", "My teacher asked why I was late."):
            self.assertFalse(brain._wants_to_know(message), message)

    def test_a_reply_ends_with_one_question(self):
        talk = self.talk()
        long = "word " * brain.TALK_SIZE["auto"][1]
        for words, text in ((["Really", "? ", long, "Do you", " like it", "?", " What", " else?"], f"Really? {long}Do you like it?"),       # an early question stays
                            ([long, "Did you say “why?”", " Or not?"], f"{long}Did you say “why?”"),
                            ([long, "Is it 5?", "5 or 6?\n\nOr more?"], f"{long}Is it 5?5 or 6?"),
                            ([long, "That is all."], f"{long}That is all.")):
            self.words = words
            self.assertEqual(self.send("I like football.", talk)["answer"]["text"], text)
        self.words = ["You are welcome. Bye!"]
        self.assertFalse(self.send("thank you, bye", talk)["answer"]["more"])                      # nobody needs a longer goodbye
        self.words = ["What is it? ", long, "Why? ", "Because."]                                   # an answer in the chat is never cut
        self.assertEqual(self.send("explain it")["answer"]["text"], "".join(self.words))

    def test_grammar_in_a_talk_is_checked(self):
        """Long answers about grammar would have mistakes, so the checked note is used here too."""
        note = lookup.whole_answer("what is the difference between borrow and lend")
        answer = self.send("What is the difference between borrow and lend?", self.talk())["answer"]
        self.assertEqual((answer["text"], answer["checked"], answer["more"]), (note.text, True, True))
        self.assertIn(note.easy, self.detail(answer["id"])["answer"]["text"])

    def test_more_detail(self):
        """The long version takes the place of the short one."""
        talk = self.talk(answer_length="short")
        self.words = ["Nice. Where?"]
        first, second = (self.send(message, talk)["answer"]["id"] for message in ("I like football.", "I play every day."))
        self.words = ["A long ", "reply."]
        answer = self.detail(first)["answer"]
        self.assertEqual((answer["id"], answer["text"], answer["more"]), (first, "A long reply.", False))
        self.assertIn(prompts.TALK["detailed"], self.asked[-1][0]["content"])
        self.assertEqual([turn["content"] for turn in self.asked[-1][1:]], [prompts.TOPICS[0][-1], "I like football."])           # as it was at that moment
        messages = self.store.messages(talk)
        self.assertEqual([message["text"] for message in messages[1:]], ["I like football.", "A long reply.", "I play every day.", "Nice. Where?"])
        self.assertEqual([message["extra"].get("more") for message in messages[1:]], [None, None, None, True])
        self.assertEqual(self.store.settings()["answer_length"], "short")
        for other in (first, messages[0]["id"], messages[1]["id"], 999):        # already long, the first line of the talk, the user's own message, nothing
            self.assertIn("longer version", self.detail(other, 404)["error"])
        self.assertEqual(self.client.post(f"/api/messages/{second}/detail", headers={"origin": "https://evil.example"}).status_code, 403)

    def test_more_detail_for_every_kind_of_answer(self):
        self.client.put("/api/settings", json={"corrections": False})
        self.words = ["That is nice. ", "Do you like it?"]
        for first, again, part in ((plan(kind="short"), plan(kind="short"), "about 250 to 400 words"), (plan(kind="write"), plan(kind="write"), "an email 120 to 220 words"),
                                   (plan(action="chat"), plan(action="chat"), prompts.TALK["detailed"]), (plan(), plan(action="ask", question="Which one?"), "about 250 to 400 words")):
            self.plan = first
            answer = self.send("it is about my school")["answer"]
            self.assertTrue(answer["more"], first)
            self.plan = again
            self.assertFalse(self.detail(answer["id"])["answer"]["more"])
            self.assertIn(part, self.asked[-1][0]["content"])
        self.client.put("/api/settings", json={"answer_length": "detailed"})
        self.plan = plan()
        self.assertFalse(self.send("it is about my school")["answer"]["more"])
        self.plan = plan(action="ask", question="Which one?")
        for message in ("what time is it", "open notepad", "open the dictionary", "which school is good"):          # there is nothing more to say
            self.assertFalse(self.send(message)["answer"].get("more"), message)

    def test_a_problem_keeps_the_short_answer(self):
        self.client.put("/api/settings", json={"corrections": False})
        answer = self.send("it is about my school")["answer"]
        self.plan = llm.AIError("The local AI is not running.")
        self.assertEqual(self.detail(answer["id"])["error"]["text"], "The local AI is not running.")
        kept = self.store.message(answer["id"])
        self.assertEqual((kept["text"], kept["extra"]), (answer["text"], {"more": True}))

    def test_other_websites_are_refused(self):
        body = {"message": "open calculator"}
        for headers in ({"origin": "https://evil.example"}, {"host": "evil.example"}, {"origin": "null"},
                        {"sec-fetch-site": "cross-site"}, {"host": f"evil.example:{config.PORT}"}):
            with self.subTest(headers):
                self.assertEqual(self.client.post("/api/chat", json=body, headers=headers).status_code, 403)
        self.assertNotEqual(self.client.post("/api/chat", content=json.dumps(body), headers={"content-type": "text/plain"}).status_code, 200)
        self.assertEqual(self.started, [])

    def test_bad_input_gets_a_clear_message(self):
        for path, body, words in (
            ("/api/chat", {"message": "   "}, "write something"), ("/api/chat", {"message": "a" * 3000}, "2000 characters"),
            ("/api/chat", {"message": "hi", "chat_id": "nope"}, "can't find that chat"), ("/api/open", {"id": "old"}, "earlier session"),
            ("/api/writing", {"text": "too short"}, "one full sentence"),
        ):
            reply = self.client.post(path, json=body)
            self.assertGreaterEqual(reply.status_code, 400)
            self.assertIn(words, reply.json()["error"])
        for url in ("not a site", "https://a@evil.example", "javascript:alert(1)"):
            reply = self.client.put("/api/settings", json={"shortcuts": [{"name": "x", "url": url}]})
            self.assertEqual(reply.status_code, 422, url)

    def test_private_files_are_not_served(self):
        for path in ("/../.env", "/%2e%2e/.env", "/..%5c.env", "/data/lumen.db", "/lumen/config.py"):
            self.assertEqual(self.client.get(path).status_code, 404, path)

    def test_the_page_notices_an_old_program(self):
        """After an update, the page is new at once, but the program that is still running is not."""
        self.assertEqual(self.client.get("/api/status").json()["version"], config.VERSION)
        self.assertIn(f"export const VERSION = {config.VERSION};", self.client.get("/js/api.js").text)

    def test_page_and_its_files_load(self):
        page = self.client.get("/")
        self.assertIn("default-src 'self'", page.headers["content-security-policy"])
        for path in ("/style.css", "/icon.svg", "/js/app.js", "/js/cards.js", "/js/recorder-worklet.js"):
            self.assertEqual(self.client.get(path).status_code, 200, path)


class Starting(unittest.TestCase):
    def setUp(self):
        self.other = self.enterContext(socket.socket())       # another program, which never answers
        self.other.bind((config.HOST, 0))
        self.other.listen()
        self.port = self.other.getsockname()[1]

    def test_takes_the_next_free_port(self):
        with mock.patch.object(run, "already_running", lambda port: False):
            port, running = run.choose_port(self.port)
        self.assertGreater(port, self.port)
        self.assertFalse(running)

    def test_finds_a_lumen_that_is_already_running(self):
        with mock.patch.object(run, "already_running", lambda port: port == self.port):
            self.assertEqual(run.choose_port(self.port), (self.port, True))

    def test_recognises_lumen_and_nothing_else(self):
        answers = {b'{"voice": "", "voice_speed": 1.0}': True, b'{"app": "something else"}': False, b"<html>Hello</html>": False, b"7": False}
        for answer, expected in answers.items():
            with socket.socket() as other:
                other.bind(("127.0.0.1", 0))
                other.listen()

                def serve():
                    connection, _ = other.accept()
                    with connection:
                        self.assertIn(b"GET /api/settings", connection.recv(4096))
                        connection.sendall(b"HTTP/1.1 200 OK\r\nConnection: close\r\nContent-Length: %d\r\n\r\n%s" % (len(answer), answer))
                worker = threading.Thread(target=serve)
                worker.start()
                self.assertEqual(run.already_running(other.getsockname()[1]), expected, answer)
                worker.join()

    def test_does_not_wait_long_for_a_program_that_hangs(self):
        with socket.socket() as silent:
            silent.bind(("127.0.0.1", 0))
            silent.listen()
            began = time.monotonic()
            self.assertFalse(run.already_running(silent.getsockname()[1]))
            self.assertLess(time.monotonic() - began, 4)

    def test_says_when_no_port_is_free(self):
        with mock.patch.object(run, "is_free", lambda port: False), mock.patch.object(run, "already_running", lambda port: False):
            with self.assertRaisesRegex(SystemExit, "LUMEN_PORT=9100"):
                run.choose_port(self.port)


class Hearing(unittest.TestCase):
    @staticmethod
    def recording(seconds, volume=0.0, rate=16000):
        file = io.BytesIO()
        with wave.open(file, "wb") as sound:
            sound.setnchannels(1), sound.setsampwidth(2), sound.setframerate(rate)
            sound.writeframes(b"".join(int(volume * 32767 * (-1) ** (i // 40)).to_bytes(2, "little", signed=True)
                                       for i in range(int(seconds * rate))))
        return file.getvalue()

    def test_problems_are_explained(self):
        ear = speech.Listener(Path("missing.bin"))
        for sound, words in ((self.recording(0.1), "too short"), (self.recording(2), "couldn't hear anything"),
                             (b"not sound", "damaged"), (self.recording(1, 0.5, 8000), "can't read"),
                             (self.recording(1, 0.5), "speech file is missing")):
            with self.assertRaises(speech.SpeechError) as problem:
                ear.hear(sound)
            self.assertIn(words, str(problem.exception))

    def test_noise_and_doubt(self):
        ear = speech.Listener(Path(__file__))
        for text, chance, expected in ((" Hello there. ", 0.9, {"text": "Hello there.", "sure": True}),
                                       ("Hello there.", 0.3, {"text": "Hello there.", "sure": False}),
                                       ("[BLANK_AUDIO]", 0.9, None), ("Thank you for watching!", 0.9, None)):
            ear._model = mock.Mock(transcribe=mock.Mock(return_value=[mock.Mock(text=text, probability=chance)]))
            if expected:
                self.assertEqual(ear.hear(self.recording(1, 0.5)), expected)
            else:
                self.assertRaises(speech.SpeechError, ear.hear, self.recording(1, 0.5))


if __name__ == "__main__":
    unittest.main()
