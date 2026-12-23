"""Checks the Quiz page: the questions, the level, the daily quiz, the map and the streak. No AI is needed.

    .venv\\Scripts\\python.exe -m unittest discover tests
"""
import json
import random
import sys
import unittest
import warnings
from datetime import date, timedelta
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
warnings.filterwarnings("ignore", message=".*httpx2.*")
from fastapi import HTTPException  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402

from lumen import brain, config, launcher, prompts, quiz  # noqa: E402
from lumen.server import create_app  # noqa: E402
from lumen.store import Store  # noqa: E402

STEPS, PROBLEMS = quiz.read_questions(quiz.FILE.read_text(encoding="utf-8"))
QUESTIONS = [question for step in STEPS for question in step.questions]


class Questions(unittest.TestCase):
    """The file quiz_questions.txt. If you add a question and make a mistake, one of these tests says where it is."""

    def test_every_line_can_be_read(self):
        self.assertEqual(PROBLEMS, [])

    def test_there_is_enough_for_every_level(self):
        for level, name in enumerate(quiz.LEVELS, 1):
            steps = [step for step in STEPS if step.level == level]
            self.assertGreaterEqual(len(steps), 8, name)
        for step in STEPS:
            self.assertGreaterEqual(len(step.questions), quiz.TOTAL["step"] + 3, step.id)
            self.assertGreaterEqual(sum(bool(question.trap) for question in step.questions), 5, step.id)
            self.assertTrue(step.title and step.rule, step.id)
            self.assertTrue(step.kinds and set(step.kinds) <= set(prompts.KINDS), step.id)

    def test_nothing_is_there_twice(self):
        self.assertEqual(len({step.id for step in STEPS}), len(STEPS))
        sentences = [question.sentence(question.answers[0]).lower() for question in QUESTIONS]
        self.assertEqual([one for one in set(sentences) if sentences.count(one) > 1], [])

    def test_every_sentence_is_clean(self):
        for question in QUESTIONS:
            for word in (*question.answers, *question.wrong):
                sentence = question.sentence(word)
                self.assertRegex(sentence, r"^[A-Z“‘\d’'].*[.?!]$", question.key)
                self.assertNotRegex(sentence, r"  | [.,?!]|\w\(|[\[\]|*_\"]", question.key)
            self.assertRegex(question.why, r"^.+[.?!”]$", question.key)

    def test_a_wrong_answer_is_never_right(self):
        for question in QUESTIONS:
            right = {question.sentence(word).lower() for word in question.answers}
            wrong = [question.sentence(word).lower() for word in question.wrong]
            self.assertFalse(right & set(wrong), question.key)
            self.assertEqual(len(set(wrong)), len(wrong), question.key)

    def test_a_line_with_a_mistake_is_left_out_and_named(self):
        steps, problems = quiz.read_questions("""
# a note
== A2
= one | Title | verb form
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
== Z9
""")
        self.assertEqual([len(step.questions) for step in steps], [1])
        self.assertEqual(steps[0].rule, ("A “rule”.",))
        first = steps[0].questions[0]
        self.assertEqual((first.before, first.after, first.answers, first.wrong, first.trap, first.why),
                         ("I ", " here.", ("am",), ("are", "is"), "are", "Use “am” with “I”."))
        self.assertEqual(len(problems), 6)
        self.assertIn("Line 8", problems[0])

    def test_typed_answers(self):
        question = quiz.read_questions("== A2\n= a | A | spelling\nHe [isn't/is not] (be) here. | *aren't | no\n: Why.")[0][0].questions[0]
        for given in ("isn't", " Isn’t ", "is not", "IS  NOT", "isn't."):
            self.assertTrue(question.is_right(given), given)
        for given in ("", "is", "aren't", "isnt", "is-not"):
            self.assertFalse(question.is_right(given), given)

    def test_no_word(self):
        question = quiz.read_questions("== A2\n= a | A | a / an / the\nI love [-] music[x]. | a | the\n: Why.")[1]
        self.assertEqual(len(question), 1, "two gaps are not possible")
        question = quiz.read_questions("== A2\n= a | A | a / an / the\nI love [-] music. | *the | a\n: Why.")[0][0].questions[0]
        self.assertEqual((question.sentence("-"), question.sentence("the")), ("I love music.", "I love the music."))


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
        self.assertLess(quiz.learn(2, 0.5, 2, "gap", True, quiz.STEP_COUNTS)[0] - 2, up[2])

    def test_it_can_always_move(self):
        level, doubt = 2, 0.5
        for _ in range(300):
            level, doubt = quiz.learn(level, doubt, 2, "gap", True)
        self.assertEqual(doubt, quiz.LEAST_DOUBT)
        self.assertLessEqual(level, quiz.POSSIBLE[-1])

    def test_about_three_of_four_are_right_at_the_own_level(self):
        for level in (1, 2, 3, 4):
            self.assertAlmostEqual(quiz.chance(level, level, "gap"), 0.77, delta=0.03)
            self.assertGreater(quiz.chance(level, level, "gap"), quiz.chance(level, level, "mistake"))

    def test_the_name_does_not_jump_up_and_down(self):
        self.assertEqual([quiz._shown(skill, 2) for skill in (0.9, 1.1, 1.7, 2, 2.5, 2.6, 2.7, 3.7)], [1, 2, 2, 2, 2, 2, 3, 4])
        self.assertEqual(quiz._shown(0, 1), 1)
        self.assertEqual(quiz._shown(5, 4), 4)


class Playing(unittest.TestCase):
    """The game itself, with a clock that the test can move."""

    def setUp(self):
        self.now = date(2026, 12, 23)
        self.store = Store(":memory:")
        self.quiz = quiz.Quiz(self.store, today=lambda: self.now, rng=random.Random(5))

    def play(self, kind, answer=lambda question, game: True, step=""):
        """Plays one round. `answer` says if the student knows the question. Returns the questions with the games, and the summary."""
        view, seen = self.quiz.start(kind, step), []
        while "item" in view:
            item = self.store.quiz(view["round"])["items"][-1]
            question = self.quiz.question[item["q"]]
            seen.append((question, item["game"]))
            knows = answer(question, item["game"])
            view = self.quiz.answer(view["round"], len(view["results"]), question.answers[0] if knows else question.wrong[-1])
        return seen, view["summary"]

    def student(self, skill, seed=1):
        rng = random.Random(seed)
        return lambda question, game: rng.random() < quiz.chance(skill, question.level, game)

    # ---- the level ----

    def test_the_first_page_asks_for_the_level(self):
        home = self.quiz.home()
        self.assertFalse(home["level"]["checked"])
        self.assertEqual((home["level"]["name"], home["streak"], home["days"], home["focus"]), ("B1", 0, [], []))

    def test_level_check_from_the_bottom_to_the_top(self):
        for knows, name in ((False, "A2"), (True, "C1")):
            seen, summary = self.play("check", lambda question, game: knows)
            self.assertEqual((len(seen), summary["level"]["name"], summary["level"]["checked"]), (12, name, True))
            self.assertEqual(len({question.key for question, _ in seen}), 12)
            self.assertEqual({game for _, game in seen}, {"gap", "mistake"})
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
            self.assertAlmostEqual(sum(levels) / len(levels), skill, delta=0.6, msg=name)
            self.assertTrue(5.5 < sum(right) / len(right) < 9.2, (name, right))

    def test_a_student_who_gets_better_goes_up(self):
        self.quiz.set_level("A2")
        changes = []
        for _ in range(25):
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
        self.assertGreater(self.quiz.set_level(change="harder")["level"]["place"], 0.375)
        self.assertGreater(self.store.quiz_level()["skill"], before)
        self.assertEqual(self.store.last_quiz("daily", "", "2026-12-23")["items"], [], "the waiting question was for the old level")
        for _ in range(20):
            self.quiz.set_level(change="easier")
        self.assertEqual((self.store.quiz_level()["skill"], self.quiz.home()["level"]["name"]), (0, "A2"))

    def test_the_marker_stands_in_the_level_that_is_shown(self):
        for shown in (1, 2, 3, 4):
            for skill in (0, 0.9, 1.6, 2.4, 2.6, 3.2, 5):
                place = self.quiz._show_level({"skill": skill, "shown": shown, "checked": True})["place"]
                self.assertTrue((shown - 1) / 4 < place < shown / 4, (shown, skill, place))

    # ---- the daily quiz ----

    def test_the_daily_quiz_mixes_topics_and_games(self):
        self.quiz.set_level("B1")
        seen, summary = self.play("daily")
        self.assertEqual((len(seen), summary["score"], summary["total"]), (10, 10, 10))
        self.assertEqual(len({question.step for question, _ in seen}), 10, "ten different topics")
        self.assertEqual(sum(game == "mistake" for _, game in seen), 4)

    def test_no_question_twice_in_two_weeks(self):
        self.quiz.set_level("B1")
        seen = []
        for _ in range(14):
            self.now += timedelta(days=1)
            seen += [question.key for question, _ in self.play("daily", self.student(2))[0] if question.level == 2]
        history = self.quiz._history()
        again = [key for key in set(seen) if seen.count(key) > 1]
        self.assertTrue(all(not history[key][0][1] for key in again), "only a question that was wrong comes back")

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
        for kind, step in (("daily", ""), ("check", ""), ("step", "perfect-past")):
            first = self.quiz.start(kind, step)
            second = self.quiz.answer(first["round"], 0, "?")
            again = self.quiz.start(kind, step)
            self.assertEqual((again["round"], again["results"], again["item"]), (first["round"], [False], second["item"]))
        self.assertEqual(self.quiz.home()["today"]["answered"], 1)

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
        wrong = self.play("daily", lambda question, game: False)[0]
        games = dict(wrong)

        def due(days):
            self.now += timedelta(days=days)
            return set(self.quiz._due(self.quiz._history()))
        self.assertEqual(due(0), set(), "not on the same day")
        self.assertEqual(due(1), {question.key for question in games})
        second = self.play("daily")[0]
        back = [(question, game) for question, game in second if question in games]
        self.assertEqual(len(back), 3)
        for question, game in back:
            self.assertNotEqual(game == "mistake", games[question] == "mistake", "with the other game")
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
        self.store.weak_points = lambda: [{"kind": "preposition", "times": 9}, {"kind": "something new", "times": 1}]
        self.assertEqual(self.quiz.home()["focus"], ["preposition"])
        self.store.save_settings({"quiz_level": None})
        self.assertGreater(count(), without)

    def test_typing_is_for_what_the_user_knows(self):
        self.quiz.set_level("C1")
        easy = next(question for question in QUESTIONS if question.level == 2 and question.hint)
        hard = next(question for question in QUESTIONS if question.level == 4 and question.hint)
        self.assertEqual(self.quiz._item(easy, "gap", 4, {})["game"], "type")
        self.assertEqual(self.quiz._item(hard, "gap", 4, {})["game"], "gap")
        self.assertEqual(self.quiz._item(hard, "gap", 4, {hard.key: [("2026-12-01", True, "gap")]})["game"], "type")
        choice = self.quiz._item(hard, "gap", 4, {})
        self.assertEqual(sorted(choice["options"]), sorted([hard.answers[0], *hard.wrong]))
        self.assertNotIn(hard.trap, self.quiz._item(hard, "mistake", 4, {})["options"])

    # ---- the map ----

    def path(self):
        return {step["id"]: step for level in self.quiz.home()["path"] for step in level["steps"]}

    def test_the_map_opens_step_by_step(self):
        self.quiz.set_level("B1")
        path, b1 = self.path(), [step.id for step in STEPS if step.level == 2]
        self.assertTrue(all(path[step.id]["open"] for step in STEPS if step.level == 1), "everything below the level is open")
        self.assertEqual([path[step]["open"] for step in b1], [True] + [False] * (len(b1) - 1))
        self.assertEqual(self.quiz.home()["now"], b1[0])
        with self.assertRaises(HTTPException) as caught:
            self.quiz.start("step", b1[1])
        self.assertEqual(caught.exception.status_code, 409)
        with self.assertRaises(HTTPException) as caught:
            self.quiz.start("step", "nothing")
        self.assertEqual(caught.exception.status_code, 404)
        seen, summary = self.play("step", step=b1[0])
        self.assertEqual((len(seen), len({question.key for question, _ in seen}), {question.step for question, _ in seen}), (8, 8, {b1[0]}))
        self.assertEqual(summary["stars"], 3)
        self.assertEqual((self.path()[b1[0]]["stars"], self.path()[b1[1]]["open"], self.quiz.home()["now"]), (3, True, b1[1]))

    def test_stars(self):
        self.quiz.set_level("B1")
        for right, stars in ((4, 0), (5, 1), (7, 2), (3, 0), (8, 3)):
            left = iter([True] * right + [False] * 8)
            _, summary = self.play("step", lambda question, game: next(left), "perfect-past")
            self.assertEqual((summary["score"], summary["stars"]), (right, stars))
        self.assertEqual(self.path()["perfect-past"]["stars"], 3, "the best result stays")

    def test_the_last_step_of_a_level_opens_the_next_level(self):
        self.quiz.set_level("A2")
        first_of_b1 = next(step.id for step in STEPS if step.level == 2)
        for step in [step.id for step in STEPS if step.level == 1]:
            self.assertFalse(self.path()[first_of_b1]["open"])
            left = iter([True] * 5 + [False] * 3)                      # one star, and the level stays
            self.play("step", lambda question, game: next(left), step)
        self.assertEqual(self.quiz.home()["level"]["name"], "A2")
        self.assertTrue(self.path()[first_of_b1]["open"])

    # ---- days in a row ----

    def test_days_in_a_row(self):
        self.quiz.set_level("B1")
        for days, streak in ((0, 1), (1, 2), (1, 3), (2, 1)):
            self.now += timedelta(days=days)
            _, summary = self.play("daily")
            self.assertEqual((summary["streak"], summary["first_today"], self.quiz.home()["streak"]), (streak, True, streak))
        self.assertFalse(self.play("step", step="perfect-past")[1]["first_today"])
        self.now += timedelta(days=1)
        self.assertEqual(self.quiz.home()["streak"], 1, "today can still be played")
        self.now += timedelta(days=1)
        self.assertEqual(self.quiz.home()["streak"], 0)

    def test_a_step_also_keeps_the_streak(self):
        self.quiz.set_level("B1")
        self.play("step", step="perfect-past")
        home = self.quiz.home()
        self.assertEqual((home["streak"], home["days"], home["today"]["finished"]), (1, ["2026-12-23"], False))

    def test_playing_over_midnight_counts_for_the_first_day(self):
        self.quiz.set_level("B1")
        def answer(question, game):
            self.now = date(2026, 12, 24)
            return True
        _, summary = self.play("daily", answer)
        self.assertEqual((summary["streak"], self.store.quiz_days()), (1, ["2026-12-23"]))
        self.assertEqual(self.play("daily", answer)[1]["streak"], 2)

    # ---- when the file with the questions changes ----

    def test_a_question_that_is_gone_makes_no_trouble(self):
        self.quiz.set_level("B1")
        view = self.quiz.start("daily")
        self.quiz.answer(view["round"], 0, "?")
        waiting = self.store.quiz(view["round"])["items"]
        text = quiz.FILE.read_text(encoding="utf-8").replace('"', "").splitlines()
        gone = {item["q"].replace("“", "").replace("”", "") for item in waiting}
        smaller = quiz.Quiz(self.store, "\n".join(line for line in text if line.split("|")[0].strip() not in gone), lambda: self.now)
        self.assertEqual(len(smaller.question), len(QUESTIONS) - 2)
        self.assertEqual(len(smaller.start("daily")["results"]), 1)
        self.assertEqual(smaller.home()["today"]["missed"], [])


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
        right = {(question.before, question.after): question for question in QUESTIONS}
        for number in range(10):
            item = view["item"]
            question = right[item["before"], item["after"]]
            self.assertEqual((bool(item["options"]), bool(item["trap"])), (item["game"] != "type", item["game"] == "mistake"))
            if item["options"]:
                self.assertIn(question.answers[0], item["options"])
            view = self.post("answer", round=view["round"] if "round" in view else 0, number=number, given=question.answers[-1]).json()
            self.assertTrue(view["right"])
        self.assertEqual((view["summary"]["score"], view["summary"]["streak"]), (10, 1))
        home = self.client.get("/api/play").json()
        self.assertEqual((home["today"]["finished"], home["today"]["score"], home["streak"], len(home["days"])), (True, 10, 1, 1))
        self.assertEqual(self.post("start", kind="daily").status_code, 409)

    def test_the_page_does_not_give_the_answer_away(self):
        self.post("level", level="B1")
        view = self.post("start", kind="daily").json()
        self.assertEqual(set(view), {"round", "kind", "total", "results", "step", "item"})
        self.assertEqual(set(view["item"]), {"game", "before", "after", "hint", "options", "trap"})

    def test_wrong_requests(self):
        for address, sent in (("start", {"kind": "race"}), ("level", {}), ("level", {"level": "A1"}), ("answer", {"round": 1, "number": -1}),
                              ("answer", {"round": 1, "number": 0, "given": "x" * 200})):
            self.assertEqual(self.post(address, **sent).status_code, 422, (address, sent))
        self.assertEqual(self.post("start", kind="step", step="nothing").status_code, 404)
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
            self.assertIn("a map with grammar topics", answer(message), message)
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
