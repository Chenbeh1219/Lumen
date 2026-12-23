"""Checks the Quiz page: the questions, the level, the daily quiz, the topics, the games and the days in a row. No AI is needed.

    .venv\\Scripts\\python.exe -m unittest discover tests
"""
import json
import random
import re
import sys
import unittest
import warnings
from datetime import date, timedelta
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
warnings.filterwarnings("ignore", message=".*httpx2.*")
from fastapi import HTTPException  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402

from lumen import brain, config, launcher, prompts, quiz  # noqa: E402
from lumen.server import create_app  # noqa: E402
from lumen.store import Store  # noqa: E402

STEPS, TOPICS, PROBLEMS = quiz.read_questions(quiz.FILE.read_text(encoding="utf-8"))
QUESTIONS = [question for step in STEPS for question in step.questions]
SENTENCES = [sentence for step in STEPS for sentence in step.sentences]


def reply(item, question, knows=True):
    """What a student answers in each game, with or without a mistake."""
    if item["game"] == "judge":
        return "wrong" if (item["shows"] == question.trap) == knows else "right"
    if item["game"] == "order":
        return " ".join(question.words if knows else question.words[::-1])
    word = question.answers[0] if knows else question.wrong[-1]
    return question.sentence(word) if item["game"] == "pick" else word


class Questions(unittest.TestCase):
    """The file quiz_questions.txt. If you add a question and make a mistake, one of these tests says where it is."""

    def test_every_line_can_be_read(self):
        self.assertEqual(PROBLEMS, [])

    def test_there_is_enough_for_every_level(self):
        for level, name in enumerate(quiz.LEVELS, 1):
            steps = [step for step in STEPS if step.level == level]
            self.assertGreaterEqual(len(steps), 8, name)
            self.assertGreaterEqual(sum(len(step.sentences) for step in steps), 3 * quiz.TOTAL["order"], name)
        for step in STEPS:
            self.assertGreaterEqual(len(step.questions), quiz.TOTAL["step"] + 3, step.id)
            self.assertGreaterEqual(sum(bool(question.trap) for question in step.questions), 5, step.id)
            self.assertGreaterEqual(len(step.sentences), 2, step.id)
            self.assertTrue(step.title and step.example and step.rule, step.id)
            self.assertTrue(step.kinds and set(step.kinds) <= set(prompts.KINDS), step.id)

    def test_every_part_belongs_to_one_topic(self):
        self.assertEqual(sorted(name for topic in TOPICS for name in topic.steps), sorted(step.id for step in STEPS))
        self.assertEqual([sum(topic.group == group for topic in TOPICS) for group in ("Verbs", "Words", "Sentences")], [6, 6, 3])
        for topic in TOPICS:
            self.assertTrue(topic.title and topic.about and topic.sign, topic.id)
            self.assertIn(topic.helps, ("", *prompts.KINDS), topic.id)
        self.assertEqual(len({topic.title for topic in TOPICS}), len(TOPICS))

    def test_nothing_is_there_twice(self):
        self.assertEqual(len({step.id for step in STEPS}), len(STEPS))
        sentences = [question.sentence(question.answers[0]).lower() for question in (*QUESTIONS, *SENTENCES)]
        self.assertEqual([one for one in set(sentences) if sentences.count(one) > 1], [])

    def test_every_sentence_is_clean(self):
        for question in QUESTIONS:
            for word in (*question.answers, *question.wrong):
                sentence = question.sentence(word)
                self.assertRegex(sentence, r"^[A-Z“‘\d’'].*[.?!]$", question.key)
                self.assertNotRegex(sentence, r"  | [.,?!]|\w\(|[\[\]|*+_\"]", question.key)
            self.assertRegex(question.why, r"^.+[.?!”]$", question.key)

    def test_a_wrong_answer_is_never_right(self):
        for question in QUESTIONS:
            right = {question.sentence(word).lower() for word in question.answers}
            wrong = [question.sentence(word).lower() for word in question.wrong]
            self.assertFalse(right & set(wrong), question.key)
            self.assertEqual(len(set(wrong)), len(wrong), question.key)

    def test_every_order_that_is_right_can_be_built(self):
        """The words on the page are the same for every right order."""
        for sentence in SENTENCES:
            self.assertRegex(sentence.why, r"^.+[.?!”]$", sentence.key)
            self.assertTrue(4 <= len(sentence.words) <= 11, sentence.key)
            self.assertTrue(sentence.is_right(" ".join(sentence.words)), sentence.key)
            self.assertFalse(sentence.is_right(" ".join(sentence.words[::-1])), sentence.key)
            letters = lambda text: sorted(re.sub(r"[^a-z]", "", text.lower()))
            for answer in sentence.answers:
                self.assertRegex(answer, r"^[A-Z][^_{}]*[^\s_{},.?!][.?!]$", sentence.key)
                self.assertEqual(letters(answer), letters(sentence.answers[0]), sentence.key)
            self.assertEqual(len(set(sentence.answers)), len(sentence.answers), sentence.key)
            # A capital letter would show which word is the first one
            first = sentence.words[0]
            if not sentence.start:
                self.assertTrue(first[0].islower() or first in ("I", "I'm", "I'd"), sentence.key)

    def test_a_line_with_a_mistake_is_left_out_and_named(self):
        steps, topics, problems = quiz.read_questions("""
# a note
@@ Verbs
@ first | First topic | I am | am | - | one, nothing
@ short | Not enough
== A2
= one | Title | I am here. | verb form
> A "rule".
I [am] here. | *are | is
: Use "am" with "I".
I [am] there. | are
: only one wrong answer
I am everywhere. | is | are
: no gap
I [am] nowhere. | is | are
I [am] back. | Am | are
: the right answer is also wrong
I [-] go. | *- | to
: nothing can't be the mistake
~ I drink tea at_home. / at_home, I drink tea.
: The place can go first.
~ I drink tea at_home. / at_home, I drink milk.
: not the same words
~ I drink tea
: no mark at the end
== Z9
""")
        self.assertEqual([(len(step.questions), len(step.sentences)) for step in steps], [(1, 1)])
        self.assertEqual((steps[0].rule, steps[0].example), (("A “rule”.",), "I am here."))
        first = steps[0].questions[0]
        self.assertEqual((first.before, first.after, first.answers, first.wrong, first.trap, first.why),
                         ("I ", " here.", ("am",), ("are", "is"), "are", "Use “am” with “I”."))
        self.assertEqual(steps[0].sentences[0].answers, ("I drink tea at home.", "At home, I drink tea."))
        self.assertEqual([(topic.title, topic.steps, topic.group) for topic in topics], [("First topic", ("one",), "Verbs")])
        self.assertEqual(len(problems), 10)
        self.assertIn("Line 5", problems[0])

    def test_typed_answers(self):
        question = quiz.read_questions("== A2\n= a | A | a | spelling\nHe [isn't/is not] (be) here. | *aren't | no\n: Why.")[0][0].questions[0]
        for given in ("isn't", " Isn’t ", "is not", "IS  NOT", "isn't."):
            self.assertTrue(question.is_right(given), given)
        for given in ("", "is", "aren't", "isnt", "is-not"):
            self.assertFalse(question.is_right(given), given)

    def test_no_word(self):
        problems = quiz.read_questions("== A2\n= a | A | a | a / an / the\nI love [-] music[x]. | a | the\n: Why.")[2]
        self.assertEqual(len(problems), 1, "two gaps are not possible")
        question = quiz.read_questions("== A2\n= a | A | a | a / an / the\nI love [-] music. | *the | a\n: Why.")[0][0].questions[0]
        self.assertEqual((question.sentence("-"), question.sentence("the")), ("I love music.", "I love the music."))

    def test_the_games_fit_the_question(self):
        """A gap without a word, or a wrong order, is only clear in whole sentences."""
        for question in QUESTIONS:
            whole = "-" in (*question.answers, *question.wrong) or question.only_order
            self.assertEqual(question.games[0], "pick" if whole else "gap", question.key)
            self.assertEqual("mistake" in question.games, bool(question.trap) and not question.only_order, question.key)
        for step in STEPS:
            if step.id in ("order-1", "order-2"):
                self.assertFalse(any("mistake" in question.games for question in step.questions), step.id)

    def test_putting_words_in_order(self):
        steps = quiz.read_questions('== C1\n= a | A | a | word order\nI [am] here. | *is | are\n: Why.\n'
                                    '~ {Rarely} do we eat out these_days. / {Rarely} these_days do we eat out.\n: Why.\n'
                                    '~ in_the_morning, I drink tea. / I drink tea in_the_morning.\n: Why.')[0]
        rarely, tea = steps[0].sentences
        self.assertEqual((rarely.start, rarely.words, rarely.mark), ("Rarely", ("do", "we", "eat", "out", "these days"), "."))
        for given, right in (("do we eat out these days", True), ("these days do we eat out", True), ("we do eat out these days", False), ("", False)):
            self.assertEqual(rarely.is_right(given), right, given)
        self.assertEqual(rarely.built("we do eat out these days"), "Rarely we do eat out these days.")
        self.assertEqual(tea.answers, ("In the morning, I drink tea.", "I drink tea in the morning."))
        self.assertTrue(tea.is_right("in the morning I drink tea"))


class Level(unittest.TestCase):
    def test_answers_move_the_level(self):
        level, doubt = quiz.learn(2, 0.5, 2, "gap", True)
        self.assertGreater(level, 2)
        self.assertLess(doubt, 0.5)
        self.assertLess(quiz.learn(2, 0.5, 2, "gap", False)[0], 2)

    def test_a_surprise_moves_it_more(self):
        up = {hard: quiz.learn(2, 0.5, hard, "gap", True)[0] - 2 for hard in (1, 2, 3)}
        down = {hard: 2 - quiz.learn(2, 0.5, hard, "gap", False)[0] for hard in (1, 2, 3)}
        self.assertTrue(0 < up[1] < up[2] < up[3], up)
        self.assertTrue(down[1] > down[2] > down[3] > 0, down)
        self.assertLess(quiz.learn(2, 0.5, 2, "gap", True, quiz.COUNTS["step"])[0] - 2, up[2])
        self.assertLess(quiz.learn(2, 0.5, 2, "judge", True)[0] - 2, up[2], "a guess is right in every second case")

    def test_it_can_always_move(self):
        level, doubt = 2, 0.5
        for _ in range(300):
            level, doubt = quiz.learn(level, doubt, 2, "gap", True)
        self.assertEqual(doubt, quiz.LEAST_DOUBT)
        self.assertLessEqual(level, quiz.POSSIBLE[-1])

    def test_about_three_of_four_are_right_at_the_own_level(self):
        for level in (1, 2, 3, 4):
            self.assertAlmostEqual(quiz.chance(level, level, "gap"), 0.77, delta=0.03)
            for game in quiz.GAMES:
                self.assertTrue(0.5 < quiz.chance(level, level, game) < 0.9, game)

    def test_the_name_does_not_jump_up_and_down(self):
        self.assertEqual([quiz._shown(skill, 2) for skill in (0.9, 1.1, 1.7, 2, 2.5, 2.6, 2.7, 3.7)], [1, 2, 2, 2, 2, 2, 3, 4])
        self.assertEqual(quiz._shown(0, 1), 1)
        self.assertEqual(quiz._shown(5, 4), 4)


class Playing(unittest.TestCase):
    """The games, with a clock that the test can move."""

    def setUp(self):
        self.now = date(2026, 12, 23)
        self.store = Store(":memory:")
        self.quiz = quiz.Quiz(self.store, today=lambda: self.now, rng=random.Random(5))

    def play(self, kind, answer=lambda question, game: True, name=""):
        """Plays one round. `answer` says if the student knows the question. Returns the questions with the games, and the summary."""
        view, seen = self.quiz.start(kind, name), []
        while "item" in view:
            item = self.store.quiz(view["round"])["items"][-1]
            question = self.quiz.question[item["q"]]
            seen.append((question, item["game"]))
            knows = answer(question, item["game"])
            view = self.quiz.answer(view["round"], len(view["results"]), reply(item, question, knows))
            self.assertEqual(view["right"], bool(knows), item)
        return seen, view["summary"]

    def student(self, skill, seed=1):
        rng = random.Random(seed)
        return lambda question, game: rng.random() < quiz.chance(skill, question.level, game)

    def topic(self, name):
        return next(topic for group in self.quiz.home()["groups"] for topic in group["topics"] if topic["id"] == name)

    # ---- the level ----

    def test_the_first_page_asks_for_the_level(self):
        home = self.quiz.home()
        self.assertFalse(home["level"]["checked"])
        self.assertEqual((home["level"]["name"], home["streak"], home["mistakes"], home["tip"], home["today"]["results"]), ("B1", 0, 0, None, []))

    def test_level_check_from_the_bottom_to_the_top(self):
        for knows, name in ((False, "A2"), (True, "C1")):
            seen, summary = self.play("check", lambda question, game: knows)
            self.assertEqual((len(seen), summary["level"]["name"], summary["level"]["checked"]), (12, name, True))
            self.assertEqual(len({question.key for question, _ in seen}), 12)
            self.assertLessEqual({game for _, game in seen}, {"gap", "pick", "mistake"})
            self.assertEqual(sum(game == "mistake" for _, game in seen), 4)
        self.assertEqual(self.store.settings()["level"], "B1", "the level of the chat is the user's own choice")

    def test_level_check_finds_students_of_every_level(self):
        for skill in (1, 2, 3, 4):
            found = []
            for seed in range(12):
                self.quiz.rng = random.Random(seed)
                self.play("check", self.student(skill, seed))
                found.append(self.store.quiz_level()["skill"])
            self.assertAlmostEqual(sum(found) / len(found), skill, delta=0.45)

    def test_the_daily_quiz_follows_the_level(self):
        for name, skill in (("A2", 1), ("B1", 2), ("B2", 3), ("C1", 4)):
            self.quiz.set_level(name)
            levels, right = [], []
            for day in range(8):
                self.now += timedelta(days=1)
                seen, summary = self.play("daily", self.student(skill, day))
                levels += [question.level for question, _ in seen]
                right.append(summary["score"])
            self.assertAlmostEqual(sum(levels) / len(levels), skill, delta=0.65, msg=name)
            self.assertTrue(5.5 < sum(right) / len(right) < 9.4, (name, right))

    def test_a_student_who_gets_better_goes_up(self):
        self.quiz.set_level("A2")
        changes = []
        for _ in range(30):
            self.now += timedelta(days=1)
            changes.append(self.play("daily")[1]["change"])
        self.assertEqual(self.quiz.home()["level"]["name"], "C1")
        self.assertEqual((sum(changes), set(changes)), (3, {0, 1}), "one level at a time")

    def test_a_student_with_trouble_goes_down(self):
        self.quiz.set_level("C1")
        for _ in range(12):
            self.now += timedelta(days=1)
            self.play("daily", lambda question, game: False)
        self.assertEqual(self.quiz.home()["level"]["name"], "A2")

    def test_too_easy_and_too_hard(self):
        self.quiz.set_level("B1")
        before = self.store.quiz_level()["skill"]
        self.quiz.start("daily")
        self.quiz.set_level(change="harder")
        self.assertGreater(self.store.quiz_level()["skill"], before)
        self.assertEqual(self.store.last_quiz("daily", "", "2026-12-23")["items"], [], "the waiting question was for the old level")
        for _ in range(20):
            self.quiz.set_level(change="easier")
        self.assertEqual((self.store.quiz_level()["skill"], self.quiz.home()["level"]["name"]), (0, "A2"))

    # ---- the daily quiz ----

    def test_the_daily_quiz_mixes_topics_and_games(self):
        for level in quiz.LEVELS:
            self.now += timedelta(days=1)
            self.quiz.set_level(level)
            seen, summary = self.play("daily")
            self.assertEqual((len(seen), summary["score"], summary["results"]), (10, 10, [True] * 10))
            self.assertEqual(len({question.step for question, _ in seen}), 10, "ten different parts")
            games = [game for _, game in seen]
            self.assertLessEqual({"judge", "mistake", "order", "pick"}, set(games), level)
            self.assertTrue(set(games) & {"gap", "type"}, level)
            self.assertFalse(any(one == two == "order" for one, two in zip(games, games[1:])), level)

    def test_a_question_does_not_come_back_soon(self):
        self.quiz.set_level("B1")
        days = {}
        for day in range(14):
            self.now += timedelta(days=1)
            for question, _ in self.play("daily", self.student(2, day))[0]:
                days.setdefault(question, []).append(day)
        history = self.quiz._history()
        again = {question: seen for question, seen in days.items() if len(seen) > 1 and all(right for _, right, _ in history[question.key])}
        self.assertLessEqual(len(again), 4, "a question that was right does not come back for two weeks, or very seldom")
        self.assertTrue(all(second - first >= 5 for seen in again.values() for first, second in zip(seen, seen[1:])), again)

    def test_only_one_daily_quiz_a_day(self):
        self.quiz.set_level("B1")
        self.play("daily")
        with self.assertRaises(HTTPException) as caught:
            self.quiz.start("daily")
        self.assertEqual(caught.exception.status_code, 409)
        self.now += timedelta(days=1)
        self.assertEqual(self.quiz.start("daily")["results"], [])

    def test_every_round_goes_on_after_a_break(self):
        self.quiz.set_level("B1")
        for kind, name in (("daily", ""), ("check", ""), ("topic", "past"), ("step", "perfect-past"), ("order", ""), ("mistakes", "")):
            first = self.quiz.start(kind, name)
            second = self.quiz.answer(first["round"], 0, "?")
            again = self.quiz.start(kind, name)
            self.assertEqual((again["round"], again["results"], again["item"], again["total"]), (first["round"], [False], second["item"], first["total"]), kind)
        self.assertEqual(self.quiz.home()["today"]["results"], [False])

    def test_a_double_click_counts_once(self):
        self.quiz.set_level("B1")
        view = self.quiz.start("daily")
        first = self.quiz.answer(view["round"], 0, "?")
        level = self.store.quiz_level()
        self.assertEqual(self.quiz.answer(view["round"], 0, "something else"), first)
        self.assertEqual(self.store.quiz_level(), level)
        for round_id, number in ((view["round"], 5), (999, 0)):
            with self.assertRaises(HTTPException) as caught:
                self.quiz.answer(round_id, number, "?")
            self.assertEqual(caught.exception.status_code, 404)

    def test_a_wrong_answer_comes_back(self):
        self.quiz.set_level("B1")
        games = dict(self.play("daily", lambda question, game: False)[0])

        def due(days):
            self.now += timedelta(days=days)
            return set(self.quiz._due(self.quiz._history()))
        self.assertEqual(due(0), set(), "not on the same day")
        self.assertEqual(due(1), {question.key for question in games})
        back = [(question, game) for question, game in self.play("daily")[0] if question in games]
        self.assertGreaterEqual(len(back), 3)
        for question, game in back:
            if len(question.games) > 1:
                self.assertNotEqual(game, games[question], "with another game")
        key = back[0][0].key
        self.assertNotIn(key, due(2))
        self.assertIn(key, due(1), "3 days after the first right answer")

    def test_after_three_right_answers_a_question_is_learned(self):
        key, days = QUESTIONS[0].key, ("2026-12-01", "2026-12-02", "2026-12-05", "2026-12-12")
        history = {key: [(day, day != "2026-12-01", "gap") for day in days]}
        self.now = date(2027, 3, 1)
        self.assertEqual(self.quiz._due(history), [])
        self.assertEqual(self.quiz._due({key: history[key][:3]}), [key])
        self.assertEqual(self.quiz._due({key: history[key][1:]}), [], "it was never wrong")

    def test_mistakes_from_the_chats_come_more_often(self):
        def count():
            self.quiz.set_level("B1")
            found = 0
            for _ in range(12):
                self.now += timedelta(days=1)
                found += sum("preposition" in self.quiz.step[question.step].kinds for question, _ in self.play("daily")[0][:3])
            return found
        without = count()
        self.store.weak_points = lambda: [{"kind": "something new", "times": 9}, {"kind": "preposition", "times": 5}, {"kind": "verb tense", "times": 1}]
        self.assertEqual(self.quiz.home()["tip"], {"kind": "preposition", "topic": "prepositions"})
        few = [{"kind": "word order", "times": 2}]
        with mock.patch.object(self.store, "weak_points", lambda: few):
            self.assertIsNone(self.quiz.home()["tip"], "two mistakes are not often")
        self.store.save_settings({"quiz_level": None})
        self.assertGreater(count(), without)

    # ---- the games ----

    def test_typing_is_for_what_the_user_knows(self):
        easy = next(question for question in QUESTIONS if question.level == 2 and question.hint)
        hard = next(question for question in QUESTIONS if question.level == 4 and question.hint)
        self.assertEqual(self.quiz._item(easy, "gap", 4, {})["game"], "type")
        self.assertEqual(self.quiz._item(hard, "gap", 4, {})["game"], "gap")
        self.assertEqual(self.quiz._item(hard, "gap", 4, {hard.key: [("2026-12-01", True, "gap")]})["game"], "type")
        choice = self.quiz._item(hard, "gap", 4, {})
        self.assertEqual(sorted(choice["options"]), sorted([hard.answers[0], *hard.wrong]))
        self.assertNotIn(hard.trap, self.quiz._item(hard, "mistake", 4, {})["options"])

    def test_every_question_works_in_every_game(self):
        """The right answer is right, a wrong one is wrong, and the correction shows the right sentence."""
        for question in (*QUESTIONS, *SENTENCES):
            for game in question.games:
                item = self.quiz._item(question, game, 0, {})
                self.assertEqual(item["game"], game, question.key)
                if game == "order":
                    self.assertFalse(question.is_right(" ".join(item["options"])), "the words are not in the right order from the beginning")
                for knows in (True, False):
                    given = reply(item, question, knows)
                    item["given"], item["right"] = given, self.quiz._is_right(item, question, given)
                    self.assertEqual(item["right"], knows, (question.key, game))
                    solution = self.quiz._solution(item, question)
                    self.assertEqual(solution["sentence"], question.answers[0] if game == "order" else question.sentence(question.answers[0]))
                    shown = " ".join("".join(text for kind, text in solution["marked"] if kind != "removed").split())
                    self.assertEqual(re.sub(r" (?=[.,!?])", "", shown).lower(), solution["sentence"].lower(), (question.key, game))
                    self.assertFalse(any(text == "-" for _, text in solution["marked"]), question.key)

    def test_the_users_own_right_answer_is_shown(self):
        went = next(question for question in QUESTIONS if "was going" in question.answers)
        item = {"q": went.key, "game": "type", "given": "was going", "right": True}
        self.assertIn("Yesterday I was going to the cinema", self.quiz._solution(item, went)["sentence"])
        milk = next(sentence for sentence in SENTENCES if sentence.answers[0] == "There isn't any milk in the fridge.")
        item = {"q": milk.key, "game": "order", "given": "in the fridge there isn't any milk", "right": True}
        self.assertEqual(self.quiz._solution(item, milk)["sentence"], "In the fridge, there isn't any milk.")

    # ---- the topics ----

    def test_every_topic_and_every_part_is_open(self):
        """The user asked for this: nothing is locked."""
        for level in ("A2", "C1"):
            self.quiz.set_level(level)
            for topic in TOPICS:
                self.assertEqual(self.quiz.start("topic", topic.id)["total"], 8)
            for step in STEPS:
                seen, _ = self.play("step", name=step.id)
                self.assertEqual((len({question.key for question, _ in seen}), {question.step for question, _ in seen}), (8, {step.id}))
        for kind in ("topic", "step"):
            with self.assertRaises(HTTPException) as caught:
                self.quiz.start(kind, "nothing")
            self.assertEqual(caught.exception.status_code, 404)

    def test_a_topic_follows_the_level(self):
        for level, highest in (("A2", 2), ("B1", 3), ("C1", 4)):
            self.quiz.set_level(level)
            found = [question.level for topic in ("past", "if", "order") for question, _ in self.play("topic", self.student(quiz.LEVELS.index(level) + 1), topic)[0]]
            self.assertLessEqual(max(found), highest, level)
        self.quiz.set_level("A2")
        self.assertEqual({question.level for question, _ in self.play("topic", name="reported")[0]}, {3}, "this topic has only one part")

    def test_the_topic_about_word_order_has_sentences_to_build(self):
        self.quiz.set_level("B1")
        self.assertGreaterEqual(sum(game == "order" for _, game in self.play("topic", name="order")[0]), 5)

    def test_progress_grows_to_100(self):
        self.quiz.set_level("C1")                                               # so both parts count from the beginning
        topic = self.topic("passive")
        self.assertEqual((topic["percent"], topic["new"], [part["new"] for part in topic["parts"]]), (0, True, [True, True]))
        before, rounds = 0, 0
        while before < 100:
            rounds += 1
            progress = self.play("topic", name="passive")[1]["progress"]
            self.assertEqual((progress["title"], progress["before"]), ("Passive", before))
            self.assertGreater(progress["after"], before)
            before = progress["after"]
        self.assertLessEqual(rounds, 5)
        self.assertEqual((self.topic("passive")["percent"], self.topic("passive")["new"]), (100, False))
        self.play("topic", name="passive")                                      # it can still be played

    def test_a_part_also_helps_its_topic(self):
        self.quiz.set_level("B1")
        summary = self.play("step", self.student(9), "past-simple")[1]
        self.assertEqual((summary["title"], summary["progress"]["title"]), ("Past simple", "Past tenses"))
        self.assertGreater(summary["progress"]["after"], 0)
        known = next(part for part in self.topic("past")["parts"] if part["id"] == "past-simple")
        self.assertEqual((known["known"], known["level"]), (summary["score"], "A2"))

    def test_new_questions_come_first(self):
        self.quiz.set_level("B1")
        first, second = (self.play("step", name="articles")[0] for _ in range(2))
        questions = lambda seen: {question for question, _ in seen}
        self.assertLessEqual(len(questions(first) & questions(second)), 2)

    # ---- sentences to build, and the user's own mistakes ----

    def test_put_words_in_order(self):
        for level, skill in (("A2", 1), ("B1", 2), ("B2", 3), ("C1", 4)):
            self.setUp()                                                        # nothing is known yet
            self.quiz.set_level(level)
            seen = []
            for _ in range(3):
                round_seen, summary = self.play("order")
                self.assertEqual(({game for _, game in round_seen}, len(round_seen), summary["progress"]), ({"order"}, 8, None))
                seen += [question for question, _ in round_seen]
            self.assertEqual(len(set(seen)), 24, "three rounds without the same sentence twice")
            self.assertAlmostEqual(sum(question.level for question in seen) / 24, skill, delta=0.7, msg=level)

    def test_my_mistakes(self):
        self.quiz.set_level("B1")
        with self.assertRaises(HTTPException) as caught:
            self.quiz.start("mistakes")
        self.assertEqual(caught.exception.status_code, 409)
        left = iter([True] * 7 + [False] * 3)
        self.play("daily", lambda question, game: next(left))
        self.assertEqual(self.quiz.home()["mistakes"], 3)
        level = self.store.quiz_level()["skill"]
        left = iter([True, False, True])
        seen, summary = self.play("mistakes", lambda question, game: next(left))
        self.assertEqual((len(seen), summary["score"], self.quiz.home()["mistakes"]), (3, 2, 1))
        self.assertEqual(self.store.quiz_level()["skill"], level, "the user has seen these answers before")
        self.play("mistakes")
        self.assertEqual(self.quiz.home()["mistakes"], 0)

    def test_a_mistake_that_was_practised_somewhere_else(self):
        self.quiz.set_level("B1")
        left = iter([True] * 8 + [False] * 2)
        self.play("daily", lambda question, game: next(left))
        view = self.quiz.start("mistakes")                                     # stops after the first of two
        self.quiz.answer(view["round"], 0, "?")
        self.quiz._mistakes = lambda history, skill: []
        with self.assertRaises(HTTPException) as caught:
            self.quiz.start("mistakes")
        self.assertEqual(caught.exception.status_code, 409)

    def test_mistakes_far_above_the_level_can_wait(self):
        self.play("check", lambda question, game: question.level < 3)
        waiting = [self.quiz.question[key].level for key in self.quiz._mistakes(self.quiz._history(), 1)]
        self.assertTrue(all(level < 3 for level in waiting), waiting)

    # ---- days in a row ----

    def test_days_in_a_row(self):
        self.quiz.set_level("B1")
        for days, streak in ((0, 1), (1, 2), (1, 3), (2, 1)):
            self.now += timedelta(days=days)
            _, summary = self.play("daily")
            self.assertEqual((summary["streak"], summary["first_today"], self.quiz.home()["streak"]), (streak, True, streak))
        self.assertFalse(self.play("step", name="perfect-past")[1]["first_today"])
        self.now += timedelta(days=1)
        self.assertEqual(self.quiz.home()["streak"], 1, "today can still be played")
        self.now += timedelta(days=1)
        self.assertEqual(self.quiz.home()["streak"], 0)

    def test_every_round_keeps_the_streak(self):
        self.quiz.set_level("B1")
        self.play("topic", name="articles")
        home = self.quiz.home()
        self.assertEqual((home["streak"], self.store.quiz_days(), home["today"]["finished"]), (1, ["2026-12-23"], False))

    def test_playing_over_midnight_counts_for_the_first_day(self):
        self.quiz.set_level("B1")
        def answer(question, game):
            self.now = date(2026, 12, 24)
            return True
        _, summary = self.play("daily", answer)
        self.assertEqual((summary["streak"], self.store.quiz_days()), (1, ["2026-12-23"]))
        self.assertEqual(self.play("daily", answer)[1]["streak"], 2)

    # ---- results from before ----

    def test_a_question_that_is_gone_makes_no_trouble(self):
        self.quiz.set_level("B1")
        view = self.quiz.start("daily")
        self.quiz.answer(view["round"], 0, "?")
        gone = {item["q"].replace("“", '"').replace("”", '"').removeprefix("~ ") for item in self.store.quiz(view["round"])["items"]}
        lines = quiz.FILE.read_text(encoding="utf-8").splitlines()
        kept = [line for line in lines if line.split("|")[0].split(" / ")[0].removeprefix("~ ").strip() not in gone]
        self.assertEqual(len(lines) - len(kept), 2)
        smaller = quiz.Quiz(self.store, "\n".join(kept), lambda: self.now)
        self.assertEqual(len(smaller.question), len(QUESTIONS) + len(SENTENCES) - 2)
        self.assertEqual(len(smaller.start("daily")["results"]), 1)
        self.assertEqual(smaller.home()["mistakes"], 0)

    def test_a_round_from_the_old_page_goes_on(self):
        """The first version of this page had other games. Its level, results and days are kept."""
        self.store.save_settings({"quiz_level": {"skill": 2.2, "doubt": 0.4, "shown": 2, "checked": True}})
        a_bus, order = (next(question for question in QUESTIONS if question.key.startswith(start)) for start in ("He goes to school by [-] bus", "Lily [is always] happy"))
        old = self.store.add_quiz("step", "a-an", "2026-12-22")
        self.store.save_quiz(old["id"], [{"q": a_bus.key, "game": "mistake", "options": ["-", "the"], "given": "", "right": False}] * 8, 0, {"kind": "step", "step": "a-an", "stars": 0})
        today = self.store.add_quiz("daily", "", "2026-12-23")
        self.store.save_quiz(today["id"], [{"q": a_bus.key, "game": "gap", "options": ["a", "-", "the"], "given": "a", "right": False},
                                           {"q": order.key, "game": "mistake", "options": ["is always", "does always"], "given": "", "right": None}])
        home = self.quiz.home()
        self.assertEqual((home["level"]["name"], home["streak"], home["mistakes"], home["today"]["results"]), ("B1", 1, 1, [False]))
        view = self.quiz.start("daily")
        self.assertEqual((view["round"], view["results"]), (today["id"], [False]))
        self.assertNotEqual(self.store.quiz(today["id"])["items"][-1]["game"], "mistake", "this game does not fit a wrong order")
        self.assertEqual(self.play("daily")[1]["results"], [False] + [True] * 9)


class Addresses(unittest.TestCase):
    """What the page in the browser sends and gets."""

    def setUp(self):
        self.store = Store(":memory:")
        self.client = self.enterContext(TestClient(create_app(self.store, launcher.Launcher({}, {}, print, lambda: []), wake_ai=False),
                                                   base_url=f"http://127.0.0.1:{config.PORT}"))

    def post(self, address, **sent):
        return self.client.post(f"/api/play/{address}", json=sent)

    def test_a_whole_day(self):
        self.assertFalse(self.client.get("/api/play").json()["level"]["checked"])
        self.assertEqual(self.post("level", level="B2").json()["level"]["name"], "B2")
        view = self.post("start", kind="daily").json()
        round_id, known = view["round"], {question.key: question for question in (*QUESTIONS, *SENTENCES)}
        for number in range(10):
            item = self.store.quiz(round_id)["items"][-1]
            view = self.post("answer", round=round_id, number=number, given=reply(item, known[item["q"]])).json()
            self.assertTrue(view["right"])
        self.assertEqual((view["summary"]["score"], view["summary"]["streak"], view["summary"]["title"]), (10, 1, "Today's quiz"))
        home = self.client.get("/api/play").json()
        self.assertEqual((home["today"]["finished"], home["today"]["results"], home["streak"]), (True, [True] * 10, 1))
        self.assertEqual(self.post("start", kind="daily").status_code, 409)
        self.assertEqual(sum(part["known"] for group in home["groups"] for topic in group["topics"] for part in topic["parts"]), 10)

    def test_the_page_does_not_give_the_answer_away(self):
        self.post("level", level="B1")
        fields = {"gap": {"before", "after", "options"}, "type": {"before", "after", "hint"}, "pick": {"options"}, "judge": {"text"},
                  "mistake": {"before", "after", "options", "trap"}, "order": {"start", "options", "mark"}}
        seen = set()
        for kind, name in (("daily", ""), ("topic", "past"), ("order", "")):
            view = self.post("start", kind=kind, name=name).json()
            self.assertEqual(set(view), {"round", "kind", "title", "total", "results", "item"})
            while "item" in view:
                item = view["item"]
                self.assertEqual(set(item), {"game"} | fields[item["game"]])
                seen.add(item["game"])
                view = self.post("answer", round=view["round"], number=len(view["results"]), given="?").json()
        self.assertLessEqual({"judge", "pick", "mistake", "order"}, seen)

    def test_wrong_requests(self):
        for address, sent in (("start", {"kind": "race"}), ("level", {}), ("level", {"level": "A1"}), ("answer", {"round": 1, "number": -1}),
                              ("answer", {"round": 1, "number": 0, "given": "x" * 400})):
            self.assertEqual(self.post(address, **sent).status_code, 422, (address, sent))
        self.assertEqual(self.post("start", kind="topic", name="nothing").status_code, 404)
        self.assertEqual(self.post("answer", round=1, number=0, given="x").status_code, 404)

    def test_open_the_quiz(self):
        """In the chat, the user can type or say it."""
        for message in ("open the quiz", "Start today's quiz.", "please show me the daily quiz", "go to the quiz page", "let's play the grammar quiz",
                        "can you open quiz page please", "I want to do today’s quiz now", "start the quiz"):
            self.assertEqual(brain._own_page(message), "quiz", message)
        for message in ("start a quiz", "give me a quiz about animals", "open quizlet", "do the quiz for me", "what is a quiz", "open the quiz folder",
                        "show me the quiz results of my class", "quiz", "I like the quiz"):
            self.assertIsNone(brain._own_page(message), message)
        self.assertEqual(brain._own_page("open the dictionary"), "dictionary")

    def test_the_chat_shows_the_way_to_the_quiz(self):
        """A quiz or a level test that the small AI invents has mistakes in it, so the chat sends the user to the checked questions."""
        def answer(message):
            return quiz.answer_in_chat(message, self.store, today=lambda: date(2026, 12, 23))
        for message in ("give me a quiz", "Quiz me!", "test me", "let's do a grammar quiz", "can you make a quiz for me?", "I want to practise my grammar", "give me some grammar exercises", "start a quiz"):
            self.assertIn("every day on the Quiz page", answer(message), message)
        for message in ("give me a quiz about the past tense", "quiz me on prepositions", "practise the present perfect with me", "can you test me on articles"):
            self.assertIn("choose a topic to practise", answer(message), message)
        for message in ("can you test my English level?", "what's my level", "Hi, what level am I?", "test my grammar"):
            self.assertIn("12 short questions", answer(message), message)
        for message in ("give me a quiz about animals", "I have a grammar test tomorrow", "test", "check my grammar", "I want to do exercise", "what is a quiz", "what level is this word?",
                        "make a quiz about the past tense for my students", "explain the past tense", "I want to improve my grammar", "I did a quiz yesterday", "quiz me on my words"):
            self.assertIsNone(answer(message), message)
        self.post("level", level="B2")
        self.assertIn("Your grammar level is B2", answer("What is my English level?"))
        self.store.save_quiz(self.store.add_quiz("daily", "", "2026-12-23")["id"], [], 7, {"kind": "daily"})
        self.assertIn("You have finished today's quiz.", answer("give me a quiz"))

        self.client.put("/api/settings", json={"corrections": False})                 # so this test needs no AI
        for message, go in (("give me a quiz about the past tense", False), ("open the quiz", True)):
            events = [json.loads(line) for line in self.client.post("/api/chat", json={"message": message}).text.splitlines()]
            event = next(event for event in events if event["type"] == "answer")
            self.assertEqual((event["page"], event.get("go", False)), ("quiz", go), message)

    def test_the_level_of_the_quiz_is_not_a_setting_of_the_chat(self):
        self.post("level", level="C1")
        self.assertEqual(self.client.get("/api/settings").json()["level"], "B1")
        self.assertNotIn("quiz_level", self.client.get("/api/settings").json())


if __name__ == "__main__":
    unittest.main()
