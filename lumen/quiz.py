"""The Quiz page: a quiz for every day, grammar topics to practise, and sentences to build.

Everything follows the user's English level, and nothing is locked. All questions are in quiz_questions.txt. They are
written by hand, so the AI is not needed here and cannot teach anything wrong. The addresses start with /api/play,
because /api/quiz is the review of saved words.
"""
import logging
import math
import random
import re
import threading
from dataclasses import dataclass
from datetime import date, timedelta
from pathlib import Path
from typing import Literal

from fastapi import HTTPException
from pydantic import BaseModel, Field

log = logging.getLogger("lumen")
FILE = Path(__file__).with_name("quiz_questions.txt")
NOTHING = "-"                                   # the answer when no word is needed
LEVELS = ["A2", "B1", "B2", "C1"]

# ---- questions ----


@dataclass(frozen=True)
class Question:
    """A sentence with a gap."""
    key: str             # its line in the file. This is also its name in the saved results
    step: str
    level: int           # 1 is A2, 2 is B1, 3 is B2 and 4 is C1
    before: str
    after: str
    answers: tuple       # everything that is right. The first one is shown
    wrong: tuple
    trap: str            # the wrong answer for "Right or wrong?" and "Find the mistake", or nothing
    only_order: bool     # the words of the trap are right, but not their order. So there is no wrong word to click on
    hint: str            # with a hint, the answer can also be typed
    why: str

    def sentence(self, word):
        text = " ".join(f"{self.before}{'' if word == NOTHING else word}{self.after}".split())
        return _capital(re.sub(r" (?=[.,!?])", "", text))

    def is_right(self, given):
        return _plain(given) in {_plain(answer) for answer in self.answers}

    @property
    def games(self):
        """The games for this question. The first one is the usual one.
        "No word" in a gap, or a gap for a whole group of words, is hard to understand. Whole sentences are easier."""
        whole, short = self.only_order or NOTHING in (*self.answers, *self.wrong), len(self.sentence(self.answers[0]).split()) <= 8
        return ("pick" if whole else "gap", *(["pick"] if short and not whole else []), *(["judge"] if self.trap else []),
                *(["mistake"] if self.trap and not self.only_order else []), *(["type"] if self.hint else []))


@dataclass(frozen=True)
class Sentence:
    """A sentence for "Put the words in order"."""
    key: str
    step: str
    level: int
    start: str           # words that are in their place from the beginning, or nothing
    words: tuple         # the other words, in the right order. Some of them are small groups, such as "at home"
    mark: str            # the . or ? at the end
    answers: tuple       # every right order, as a whole sentence. The first one is shown
    why: str
    games = ("order",)

    def sentence(self, answer):
        return answer

    def built(self, given):
        """The sentence that the user has built."""
        return _capital(f"{self.start} {given}".strip()) + self.mark

    def is_right(self, given):
        return _plain(self.built(given)) in {_plain(answer) for answer in self.answers}


@dataclass(frozen=True)
class Step:
    """One part of a topic."""
    id: str
    title: str
    example: str
    level: int
    kinds: tuple         # the kinds of mistakes from the chats that this part helps with
    rule: tuple
    questions: tuple
    sentences: tuple

    @property
    def all(self):
        return *self.questions, *self.sentences


@dataclass(frozen=True)
class Topic:
    id: str
    title: str
    about: str
    sign: str            # stands on its card, such as "-ed"
    helps: str           # the kind of mistakes from the chats that it helps with, or nothing
    steps: tuple
    group: str


QUESTION = re.compile(r"(?P<before>[^\[\]|]*)\[(?P<answers>[^\[\]|]+)\](?: \((?P<hint>[^()]+)\))?(?P<after>[^\[\]|]*)\|(?P<wrong>[^\[\]]+)")
ORDER = re.compile(r"(?:\{(?P<start>[^{}]+)\} )?(?P<words>[^{}\[\]|/]+)(?P<mark>[.?!])")


def _plain(text):
    """For comparing answers. Capital letters, commas and full stops are not important."""
    return " ".join(re.sub(r"[.,!?](?!\d)", " ", text.replace("’", "'").replace("‘", "'").lower()).split())


def _capital(text):
    return text[:1].upper() + text[1:]


def _question(line, why, step, level):
    found = QUESTION.fullmatch(line)
    if not found:
        raise ValueError("it needs one [answer] and then | wrong answers")
    answers = tuple(part.strip() for part in found["answers"].split("/"))
    options = [part.strip() for part in found["wrong"].split("|")]
    wrong = tuple(option.lstrip("*+") for option in options)
    traps = [option for option in options if option[:1] in ("*", "+")]
    if len(wrong) < 2 or not all(wrong) or not all(answers):
        raise ValueError("it needs at least two wrong answers")
    if {_plain(option) for option in wrong} & {_plain(answer) for answer in answers} or len(set(wrong)) < len(wrong):
        raise ValueError("an answer is there twice")
    if len(traps) > 1 or any(trap[1:] == NOTHING for trap in traps):
        raise ValueError("only one wrong answer can have a * or a +, and it must be a word")
    trap = traps[0] if traps else ""
    return Question(line.split("|")[0].strip(), step, level, found["before"], found["after"].rstrip(), answers, wrong,
                    trap[1:], trap.startswith("+"), found["hint"] or "", why)


def _sentence(line, why, step, level):
    orders = line[1:].strip().split(" / ")
    found = [ORDER.fullmatch(order.strip()) for order in orders]
    if not all(found):
        raise ValueError("it needs the words and then . or ?")
    words = [tuple(word.rstrip(",").replace("_", " ") for word in order["words"].split()) for order in found]
    if len({(order["start"], order["mark"], *sorted(group)) for order, group in zip(found, words)}) > 1:
        raise ValueError("every order needs the same words")
    if len(words[0]) < 4:
        raise ValueError("it needs at least four words")
    answers = tuple(_capital(re.sub(r"[{}]", "", order.strip()).replace("_", " ")) for order in orders)
    return Sentence(f"~ {orders[0].strip()}", step, level, found[0]["start"] or "", words[0], found[0]["mark"], answers, why)


def read_questions(text):
    """Returns the parts, the topics, and the problems in the file. A line with a problem is left out."""
    steps, topics, problems, level, group, step, waiting = [], [], [], 0, "", None, None

    def finish(why=""):
        nonlocal waiting
        if waiting:
            number, line = waiting
            waiting = None
            try:
                if not why:
                    raise ValueError("the line with the reason is missing")
                if line.startswith("~"):
                    step["sentences"].append(_sentence(line, why, step["id"], step["level"]))
                else:
                    step["questions"].append(_question(line, why, step["id"], step["level"]))
            except ValueError as problem:
                problems.append(f"Line {number}: {problem}. {line}")

    for number, line in enumerate(text.splitlines(), 1):
        line = re.sub(r'"([^"]*)"', r"“\1”", line.strip())
        if line.startswith(":"):
            finish(line[1:].strip())
            continue
        finish()
        if not line or line.startswith("#"):
            continue
        parts = [part.strip() for part in line.lstrip("@=").split("|")]
        if line.startswith("@@"):
            group = parts[0]
        elif line.startswith("@"):
            if len(parts) == 6:
                topics.append(Topic(*parts[:4], "" if parts[4] == "-" else parts[4], tuple(name.strip() for name in parts[5].split(",")), group))
            else:
                problems.append(f"Line {number}: a topic needs six things. {line}")
        elif line.startswith("=="):
            if parts[0] in LEVELS:
                level = LEVELS.index(parts[0]) + 1
            else:
                problems.append(f"Line {number}: {parts[0]} is not a level.")
        elif line.startswith("="):
            parts += ["", "", ""]
            step = {"id": parts[0], "title": parts[1], "example": parts[2], "level": level, "rule": [], "questions": [], "sentences": [],
                    "kinds": tuple(kind.strip() for kind in parts[3].split(",") if kind.strip())}
            steps.append(step)
        elif not step or not level:
            problems.append(f"Line {number}: there is no part above it. {line}")
        elif line.startswith(">"):
            step["rule"].append(line[1:].strip())
        else:
            waiting = number, line
    finish()
    steps = [Step(**one | {name: tuple(one[name]) for name in ("rule", "questions", "sentences")})
             for one in sorted(steps, key=lambda one: one["level"]) if one["questions"]]
    known = {one.id for one in steps}
    problems += [f"The topic {topic.title} has a part that does not exist: {name}." for topic in topics for name in topic.steps if name not in known]
    topics = [Topic(**vars(topic) | {"steps": tuple(name for name in topic.steps if name in known)}) for topic in topics]
    return steps, [topic for topic in topics if topic.steps], problems


# ---- the user's level ----
#
# The level is a number: 1 is the middle of A2, 2 the middle of B1, 3 the middle of B2 and 4 the middle of C1.
# "Doubt" says how sure Lumen is. After every answer, Lumen asks: for which level is this answer likely?

# How often a guess is right, and how much harder the game makes a question
GAMES = {"gap": (0.3, 0), "pick": (0.3, 0), "judge": (0.5, 0), "mistake": (0.1, 0.1), "order": (0.05, 0.1), "type": (0.02, 0.3)}
POSSIBLE = [i * 0.05 for i in range(101)]      # from 0 (a beginner) to 5
LEAST_DOUBT = 0.25          # never quite sure, so the level can always move


def chance(skill, level, game):
    """How likely is a right answer? At the user's own level, about 3 of 4."""
    guess, harder = GAMES[game]
    return guess + (1 - guess) / (1 + math.exp(-1.8 * (skill - (level - 0.4 + harder))))


def _believe(skill, doubt):
    """How likely each possible level is, before the next answer."""
    return [math.exp(-((one - skill) / doubt) ** 2 / 2) for one in POSSIBLE]


def _after(weights, level, game, right, strength=1):
    """The same after an answer (Bayes' rule)."""
    return [weight * (chance(one, level, game) if right else 1 - chance(one, level, game)) ** strength for one, weight in zip(POSSIBLE, weights)]


def _middle(weights):
    total = sum(weights)
    middle = sum(one * weight for one, weight in zip(POSSIBLE, weights)) / total
    return middle, max(math.sqrt(sum((one - middle) ** 2 * weight for one, weight in zip(POSSIBLE, weights)) / total), LEAST_DOUBT)


def learn(skill, doubt, level, game, right, strength=1):
    """The user's level after one more answer."""
    return _middle(_after(_believe(skill, doubt), level, game, right, strength))


def _nearest(skill):
    return min(max(math.floor(skill + 0.5), 1), len(LEVELS))


def _shown(skill, shown):
    """The name of the level changes only when the user is clearly over the border. So it doesn't jump up and down.
    The questions follow the exact number, not the name."""
    while shown < len(LEVELS) and skill > shown + 0.65:
        shown += 1
    while shown > 1 and skill < shown - 1:
        shown -= 1
    return shown


# ---- rounds ----

TOTAL = {"check": 12, "daily": 10, "topic": 8, "step": 8, "order": 8, "mistakes": 10}
# How much harder than the user's level each question is, and the game. A round starts and ends with easier ones
DAILY = [(-0.8, "judge"), (-0.5, "gap"), (-0.3, "mistake"), (-0.5, "order"), (0, "gap"), (-0.2, "pick"), (0.2, "mistake"),
         (-0.2, "order"), (0.4, "gap"), (-0.6, "judge")]
PRACTICE = [(-0.5, "gap"), (-0.5, "judge"), (-0.3, "order"), (0, "mistake"), (0.2, "pick"), (0, "gap"), (0.2, "order"), (-0.5, "mistake")]
CHECK = ["gap", "gap", "mistake"] * 4
COMES_BACK = (2, 5, 8)              # places in the daily quiz for questions that the user got wrong before
COMES_BACK_AFTER = (1, 3, 7)        # days. After three right answers in a row, the question is learned
OFTEN = 3                              # mistakes of one kind in the chats, before the page gives a tip
NEW_AGAIN = 14                      # days until the daily quiz can use a question again
# How much an answer says about the level. In a part, the user has just read the rule, and a mistake was explained before
COUNTS = {"daily": 1, "topic": 0.6, "order": 0.6, "step": 0.4, "mistakes": 0}
TITLES = {"check": "What is your level?", "daily": "Today's quiz", "order": "Put words in order", "mistakes": "My mistakes"}


class Quiz:
    def __init__(self, store, text=None, today=date.today, rng=random):
        self.store, self.today, self.rng = store, today, rng
        self.steps, topics, problems = read_questions(FILE.read_text(encoding="utf-8") if text is None else text)
        for problem in problems:
            log.warning("quiz_questions.txt: %s", problem)
        self.step = {step.id: step for step in self.steps}
        self.topic = {topic.id: topic for topic in topics}
        self.topic_of = {name: topic for topic in topics for name in topic.steps}
        self.question = {question.key: question for step in self.steps for question in step.all}
        self._lock = threading.Lock()              # two clicks at the same time must not answer two questions

    # ---- what the page shows first ----

    def home(self):
        level, history, today = self._level(), self._history(), self.today().isoformat()
        daily = self.store.last_quiz("daily", "", today)
        return {
            "level": self._show_level(level),
            "today": {"date": today, "total": TOTAL["daily"], "finished": bool(daily and daily["finished"]),
                      "results": [item["right"] for item in daily["items"] if item["right"] is not None] if daily else []},
            "streak": self._streak(self.store.quiz_days()),
            "mistakes": len(self._mistakes(history, level["skill"])),
            "tip": next(({"kind": point["kind"], "topic": topic.id} for point in self.store.weak_points() if point["times"] >= OFTEN
                         for topic in self.topic.values() if topic.helps == point["kind"]), None),
            "groups": self._groups(level["shown"], history),
        }

    def _groups(self, shown, history):
        """All topics with their parts, and how much of them the user knows."""
        groups = {}
        for topic in self.topic.values():
            steps = [self.step[name] for name in topic.steps]
            parts = [{"id": step.id, "title": step.title, "example": step.example, "level": LEVELS[step.level - 1], "rule": step.rule,
                      "known": self._known(step, history), "total": len(step.all), "new": not self._seen(step, history)} for step in steps]
            groups.setdefault(topic.group, []).append({
                "id": topic.id, "title": topic.title, "about": topic.about, "sign": topic.sign, "parts": parts,
                "percent": self._progress(topic, shown, history), "new": all(part["new"] for part in parts)})
        return [{"title": title, "topics": topics} for title, topics in groups.items()]

    @staticmethod
    def _seen(step, history):
        return any(question.key in history for question in step.all)

    @staticmethod
    def _is_known(question, history):
        """The user knows a question if the last answer was right."""
        return question.key in history and history[question.key][-1][1]

    def _known(self, step, history):
        return sum(self._is_known(question, history) for question in step.all)

    def _progress(self, topic, shown, history):
        """How much of a topic the user knows, in percent. 100 is everything up to the user's level. Harder questions help too."""
        steps = [self.step[name] for name in topic.steps]
        highest = max(shown, min(step.level for step in steps))
        known, total = sum(self._known(step, history) for step in steps), sum(len(step.all) for step in steps if step.level <= highest)
        return min(100, max(round(100 * known / total), 1 if known else 0))

    def _level(self):
        level = self.store.quiz_level()
        if level:
            return level
        start = LEVELS.index(self.store.settings()["level"]) + 1
        return {"skill": start, "doubt": 0.8, "shown": start, "checked": False}

    def _show_level(self, level):
        return {"name": LEVELS[level["shown"] - 1], "checked": level["checked"], "chat": self.store.settings()["level"]}

    def _streak(self, days):
        """How many days in a row the user has played. Today can still be missing."""
        played, day = set(days), self.today()
        if day.isoformat() not in played:
            day -= timedelta(days=1)
        count = 0
        while day.isoformat() in played:
            count, day = count + 1, day - timedelta(days=1)
        return count

    def set_level(self, name=None, change=None):
        """The user chooses a level, or says that the questions are too easy or too hard."""
        with self._lock:
            level = self._level()
            if name:
                level |= {"skill": LEVELS.index(name) + 1, "doubt": 0.5, "shown": LEVELS.index(name) + 1, "checked": True}
            else:
                skill = min(max(level["skill"] + (0.4 if change == "harder" else -0.4), POSSIBLE[0]), POSSIBLE[-1])
                level |= {"skill": skill, "doubt": max(level["doubt"], 0.4), "shown": _shown(skill, level["shown"]), "checked": True}
            self.store.save_settings({"quiz_level": level})
            daily = self.store.last_quiz("daily", "", self.today().isoformat())
            if daily and not daily["finished"]:           # the question that is waiting was chosen for the old level
                self.store.save_quiz(daily["id"], [item for item in daily["items"] if item["right"] is not None])
        return self.home()

    # ---- playing ----

    def start(self, kind, name=""):
        """Kinds: today's quiz, the level check, a topic or one part of it, sentences to build, or the user's own mistakes."""
        with self._lock:
            today, name = self.today().isoformat(), name if kind in ("topic", "step") else ""
            if kind == "topic" and name not in self.topic or kind == "step" and name not in self.step:
                raise HTTPException(404, "This topic does not exist.")
            found = self.store.last_quiz(kind, name, today)
            if found and found["finished"] and kind == "daily":
                raise HTTPException(409, "You have finished today's quiz. The next one comes tomorrow.")
            going_on = found and not found["finished"]
            if kind == "mistakes" and not self._mistakes_left(found if going_on else {"items": []}):
                going_on = False                          # the last mistakes of that round were practised somewhere else
                if not self._mistakes_left({"items": []}):
                    raise HTTPException(409, "You have no mistakes to practise at the moment.")
            return self._view(found if going_on else self.store.add_quiz(kind, name, today))

    def answer(self, round_id, number, given):
        with self._lock:
            this = self.store.quiz(round_id)
            if not this or number >= len(this["items"]) or this["items"][number]["q"] not in self.question:
                raise HTTPException(404, "This round is over. Please start a new one.")
            item = this["items"][number]
            question = self.question[item["q"]]
            if item["right"] is None:                     # a second click on the same answer changes nothing
                item["given"], item["right"] = given, self._is_right(item, question, given)
                self._save_answer(this, item, question)
            step = self.step[question.step]
            return {"right": item["right"], **self._solution(item, question), "topic": step.title, "rule": step.rule,
                    **({"summary": this["summary"]} if this["finished"] else self._view(this))}

    @staticmethod
    def _is_right(item, question, given):
        if item["game"] == "judge":
            return given == ("wrong" if item["shows"] == question.trap else "right")
        if item["game"] == "pick":
            return given in {question.sentence(answer) for answer in question.answers}
        return question.is_right(given)

    def _solution(self, item, question):
        """The right answer, the whole sentence with the mistake marked, and the reason."""
        given, game = item["given"], item["game"]
        if game == "order":
            right = next((answer for answer in question.answers if item["right"] and _plain(answer) == _plain(question.built(given))), question.answers[0])
            marked = [["added", right]] if item["right"] or not given else [["removed", question.built(given)], ["added", right]]
            return {"answer": right, "sentence": right, "marked": marked, "why": question.why}
        right = next((answer for answer in question.answers if _plain(answer) == _plain(given)), question.answers[0])
        if game == "judge":
            wrong = question.trap if item["shows"] == question.trap else NOTHING
        elif game == "pick":
            wrong = next((word for word in question.wrong if question.sentence(word) == given), NOTHING)
        else:
            wrong = given or (question.trap if game == "mistake" else "") or NOTHING
        sentence, is_fine = question.sentence(right), game == "judge" and item["shows"] != question.trap
        parts = [["same", sentence]] if is_fine else [
            ["same", question.before], *([["removed", wrong]] if wrong != NOTHING and not (item["right"] and game in ("gap", "pick", "type")) else []),
            *([["added", right]] if right != NOTHING else []), ["same", question.after]]
        return {"answer": sentence if game == "pick" else right, "sentence": sentence, "marked": [part for part in parts if part[1]], "why": question.why}

    def _save_answer(self, this, item, question):
        level, kind = self._level(), this["kind"]
        before = level["shown"]
        if COUNTS.get(kind):
            level["skill"], level["doubt"] = learn(level["skill"], level["doubt"], question.level, item["game"], item["right"], COUNTS[kind])
        if len(this["items"]) < self._total(this):
            if COUNTS.get(kind):
                self.store.save_settings({"quiz_level": level})
            return self.store.save_quiz(this["id"], this["items"])
        # This was the last question
        if kind == "check":
            skill, doubt, shown = self._checked_level(this["items"])
            level = {"skill": skill, "doubt": doubt, "shown": shown, "checked": True}
        else:
            level["shown"] = _shown(level["skill"], level["shown"])
        self.store.save_settings({"quiz_level": level})
        days, day = self.store.quiz_days(), this["day"]        # after midnight, the round still counts for the day when it started
        score = sum(one["right"] for one in this["items"])
        self.store.save_quiz(this["id"], this["items"])
        topic = self.topic.get(this["step"]) if kind == "topic" else self.topic_of.get(this["step"])
        this["summary"] = {
            "kind": kind, "name": this["step"], "title": self._title(this), "score": score, "results": [one["right"] for one in this["items"]],
            "missed": [self._solution(one, self.question[one["q"]]) for one in this["items"] if not one["right"] and one["q"] in self.question],
            "level": self._show_level(level), "change": 0 if kind == "check" else level["shown"] - before,
            "streak": self._streak([*days, day]), "first_today": day not in days,
            "progress": topic and {"id": topic.id, "title": topic.title, "before": self._progress(topic, level["shown"], self._history(without=this["id"])),
                                   "after": self._progress(topic, level["shown"], self._history())},
        }
        this["finished"] = True
        self.store.save_quiz(this["id"], this["items"], score, this["summary"])

    def _title(self, this):
        return (self.topic if this["kind"] == "topic" else self.step)[this["step"]].title if this["step"] else TITLES[this["kind"]]

    def _total(self, this):
        """How many questions a round has. "My mistakes" is shorter if there are only a few."""
        return min(TOTAL[this["kind"]], len(this["items"]) + len(self._mistakes_left(this)) if this["kind"] == "mistakes" else 100)

    def _mistakes_left(self, this):
        used = {item["q"] for item in this["items"]}
        return [key for key in self._mistakes(self._history(), self._level()["skill"]) if key not in used]

    def _mistakes(self, history, skill):
        """Questions that were wrong the last time, the oldest first. The ones far above the user's level can wait."""
        return [key for _, key in sorted((answers[-1][0], key) for key, answers in history.items()
                                         if not answers[-1][1] and self.question[key].level < skill + 1.5)]

    def _view(self, this):
        """A round for the page. If no question is waiting, choose the next one now, so it fits the user's level at this moment."""
        items = this["items"]
        if items and items[-1]["right"] is None and (items[-1]["q"] not in self.question
                                                     or items[-1]["game"] not in self.question[items[-1]["q"]].games):
            items.pop()                                   # the file with the questions has changed
        if not items or items[-1]["right"] is not None:
            items.append(self._next(this))
            self.store.save_quiz(this["id"], items)
        return {"round": this["id"], "kind": this["kind"], "title": self._title(this), "total": self._total(this),
                "results": [one["right"] for one in items[:-1]], "item": self._show(items[-1], self.question[items[-1]["q"]])}

    @staticmethod
    def _show(item, question):
        """A question for the page, without the answer."""
        game = item["game"]
        if game == "order":
            return {"game": game, "start": question.start, "options": item["options"], "mark": question.mark}
        if game == "judge":
            return {"game": game, "text": question.sentence(item["shows"])}
        if game == "pick":
            return {"game": game, "options": item["options"]}
        shown = {"game": game, "before": question.before, "after": question.after}
        return shown | ({"hint": question.hint} if game == "type" else {"options": item["options"]}
                        | ({"trap": question.trap} if game == "mistake" else {}))

    # ---- choosing a question ----

    def _next(self, this):
        kind, number, history, skill = this["kind"], len(this["items"]), self._history(), self._level()["skill"]
        used = {item["q"] for item in this["items"]}
        used_steps = {self.question[key].step for key in used if key in self.question}
        if kind == "check":
            skill, _, _ = self._checked_level(this["items"])
            # A question tells the most about the user if it is about as hard as the user is good
            steps, game = self._steps_at(_nearest(skill + 0.2), used_steps), CHECK[number]
            steps = [step for step in steps if any(game in question.games for question in step.questions)] or steps
            question = self.rng.choice([one for one in self._for_game(self.rng.choice(steps), game) if one.key not in used])
            return self._item(question, game, 0, {})
        if kind == "mistakes":
            question = self.question[self._mistakes_left(this)[0]]
            return self._item(question, self._other_game(question, history), skill, history)
        if kind == "daily":
            return self._for_today(number, used, used_steps, history, skill)
        harder, game = PRACTICE[number]
        steps = {"step": lambda: [self.step[this["step"]]], "topic": lambda: [self.step[name] for name in self.topic[this["step"]].steps],
                 "order": lambda: self.steps}[kind]()
        return self._to_practise(steps, "order" if kind == "order" else game, skill, harder, used, history)

    def _for_today(self, number, used, used_steps, history, skill):
        harder, game = DAILY[number]
        old = [key for key in self._due(history) if key not in used and self.question[key].step not in used_steps
               and abs(self.question[key].level - skill) < 1.5] if number in COMES_BACK else []
        if old:                                           # with another game than last time
            question = self.question[self.rng.choice(old)]
            return self._item(question, self._other_game(question, history), skill, history)
        steps = self._steps_at(_nearest(skill + harder), used_steps)
        steps = [step for step in steps if any(game in question.games for question in step.all)] or steps
        found = {step.id: self._freshest(self._for_game(step, game), history) for step in steps}
        long_ago = (self.today() - timedelta(days=NEW_AGAIN)).isoformat()
        steps = [step for step in steps if self._last_day(found[step.id], history) < long_ago] or steps
        focus = {point["kind"] for point in self.store.weak_points()}
        step = self.rng.choices(steps, [self._need(step, focus, history) for step in steps])[0]
        return self._item(found[step.id], game, skill, history)

    def _to_practise(self, steps, game, skill, harder, used, history):
        """Near the user's level. A question that the user does not know yet is more important than the right game."""
        near = [step for step in steps if step.level <= max(skill + 1.2, min(step.level for step in steps))]
        if any(not self._is_known(question, history) for step in near for question in step.all if question.key not in used):
            steps = near
        if game in ("gap", "mistake") and not any(game in question.games for step in steps for question in step.questions):
            game = "order"                                # the parts about word order have more sentences to build
        found, weights = [], []
        for name, only_new in ((game, True), ("", True), (game, False), ("", False)):
            for step in steps:
                free = [question for question in (self._for_game(step, name) if name else step.all) if question.key not in used
                        and not (only_new and self._is_known(question, history))]
                if free:
                    found.append(self._freshest(free, history))
                    weights.append(len(free) * math.exp(-2 * abs(step.level - skill - harder)))
            if found:
                break
        question = self.rng.choices(found, weights)[0]
        return self._item(question, game if game in question.games else self.rng.choice([one for one in question.games if one != "type"]), skill, history)

    def _steps_at(self, level, used_steps):
        """The parts of this level that are not in the round yet. If there are none, the ones of the nearest level."""
        near = sorted({step.level for step in self.steps}, key=lambda one: (abs(one - level), one))
        for one in near:
            steps = [step for step in self.steps if step.level == one and step.id not in used_steps]
            if steps:
                return steps
        return [step for step in self.steps if step.level == near[0]]

    @staticmethod
    def _for_game(step, game):
        """The questions of a part for this game. If there are none, all of them, and then the game changes."""
        return step.sentences if game == "order" else [question for question in step.questions if game in question.games] or step.questions

    def _other_game(self, question, history):
        last = history[question.key][-1][2]
        return self.rng.choice([game for game in question.games if game not in (last, "type")] or question.games)

    def _need(self, step, focus, history):
        """Topics that the user often gets wrong come more often, here and in the chats."""
        answers = [right for question in step.all for _, right, _ in history.get(question.key, [])]
        wrong = (answers.count(False) + 0.5) / (len(answers) + 2)
        return (1 + 3 * wrong) * (2.5 if focus & set(step.kinds) else 1)

    @staticmethod
    def _last_day(question, history):
        return history[question.key][-1][0] if question.key in history else ""

    def _freshest(self, questions, history):
        """New questions come first, and then the ones that the user has not seen for the longest time."""
        oldest = min(self._last_day(question, history) for question in questions)
        return self.rng.choice([question for question in questions if self._last_day(question, history) == oldest])

    def _item(self, question, game, skill, history):
        if game not in question.games:
            game = question.games[0]
        if game == "gap" and "type" in question.games:
            was_right = any(right for _, right, _ in history.get(question.key, []))
            if was_right or skill > question.level + 0.3:         # typing is harder, so it is for what the user knows already
                game = "type"
        shows, options = "", []
        if game == "order":
            options = list(question.words)
        elif game == "judge":
            shows = self.rng.choice([question.answers[0], question.trap])
        elif game == "pick":
            options = [question.sentence(word) for word in (question.answers[0], *question.wrong)]
        elif game != "type":
            options = [question.answers[0], *(word for word in question.wrong if game == "gap" or word != question.trap)]
        self.rng.shuffle(options)
        while game == "order" and question.is_right(" ".join(options)):
            self.rng.shuffle(options)
        return {"q": question.key, "game": game, "options": options, "shows": shows, "given": "", "right": None}

    def _checked_level(self, items):
        """What the level check says until now: the level, the doubt, and the most likely name."""
        weights = _believe(2.4, 1.4)
        for item in items:
            if item["right"] is not None and item["q"] in self.question:
                weights = _after(weights, self.question[item["q"]].level, item["game"], item["right"])
        names = [sum(weight for one, weight in zip(POSSIBLE, weights) if _nearest(one) == number) for number in range(1, len(LEVELS) + 1)]
        return *_middle(weights), names.index(max(names)) + 1

    def _history(self, without=None):
        """All answers: {question: [(day, was it right, game), ...]}, oldest first."""
        history = {}
        for this in self.store.quizzes():
            for item in this["items"] if this["id"] != without else []:
                if item["right"] is not None and item["q"] in self.question:
                    history.setdefault(item["q"], []).append((this["day"], item["right"], item["game"]))
        return history

    def _due(self, history):
        """Questions that the user got wrong come back after 1 day, then after 3 and 7 days."""
        due, today = [], self.today()
        for key, answers in history.items():
            results = [right for _, right, _ in answers]
            if all(results):
                continue
            right_since = results[::-1].index(False)
            days = (today - date.fromisoformat(answers[-1][0])).days
            if right_since < len(COMES_BACK_AFTER) and days >= COMES_BACK_AFTER[right_since]:
                due.append(key)
        return due


# ---- in the chat ----
#
# A quiz or a level test that the small AI invents has mistakes in it. So the chat shows the way to this page.

_POLITE = (r"(?:(?:hi|hello|hey|lumen|please|now|ok|okay|can (?:you|we|i)|could (?:you|we|i)|i want(?: you)?(?: to)?|i need(?: to)?|"
           r"i(?: would|['’]?d) like(?: you)?(?: to)?|let me|let['’]?s)[,.! ]+)*")
_END = r"(?:\s+(?:please|now|today|for me|with me))*\s*[.!?]*"
_GRAMMAR = (r"(?:the |my |some |english |verb |past |present |future |simple |continuous |perfect |if )*(?:grammar|tenses?|past|present|future|articles?|"
            r"prepositions?|conditionals?|sentences|passive|plurals?|verbs|word order|(?:simple|continuous|perfect)(?: tense)?)")
_A = r"(?:(?:a|an|another|one|some|more|short|quick|small|little|new|daily|english|grammar) )*"
ASKS_LEVEL = re.compile(_POLITE + r"(?:(?:test|check|find(?: out)?|measure|know|see|tell me|what(?: is|['’]?s)) my (?:(?:own|current|english|grammar) )*level|"
                        r"test my (?:english|grammar)|(?:what|which)(?: english| grammar)? level (?:am i|is my english|do i have))(?: (?:of|in) english)?" + _END, re.I)
ASKS_QUIZ = re.compile(_POLITE + rf"(?:(?:(?:give me|make(?: me)?|create|prepare|start|do|play|have|take|try) )?{_A}quiz(?: me)?|test me|"
                       rf"(?:give me|make(?: me)?|start|do|take|try) {_A}test|(?:give me |make |do )?(?:some |more |a few )?(?:english )?grammar (?:exercises|questions|tests?))"
                       rf"(?: (?:about|on|for|in|with) (?P<topic>{_GRAMMAR}))?{_END}|{_POLITE}practi[sc]e (?P<topic_2>{_GRAMMAR}){_END}", re.I)


def answer_in_chat(message, store, today=date.today):
    """What the chat says when the user asks for a grammar quiz or for their level. For everything else: nothing."""
    message, level = " ".join(message.split()), store.quiz_level()
    if ASKS_LEVEL.fullmatch(message):
        if level and level["checked"]:
            return f"Your grammar level is {LEVELS[level['shown'] - 1]} at the moment. It moves with your answers on the Quiz page, and you can check it again there."
        return f"The Quiz page can find your grammar level. You answer {TOTAL['check']} short questions, and it takes about 5 minutes."
    asked = ASKS_QUIZ.fullmatch(message)
    if not asked:
        return None
    topic = asked["topic"] or asked["topic_2"]
    if topic and topic.lower() not in ("grammar", "my grammar", "english grammar", "my english grammar", "some grammar"):
        return "On the Quiz page, choose a topic to practise. Each one has short rules and 8 questions for your level, and you see why each answer is right."
    daily = store.last_quiz("daily", "", today().isoformat())
    if daily and daily["finished"]:
        return "You have finished today's quiz. If you want to play more, choose a topic on the Quiz page."
    return "A new grammar quiz waits for you every day on the Quiz page. The questions fit your level, and you see why each answer is right."


# ---- the addresses for the page ----


class StartIn(BaseModel):
    kind: Literal["daily", "check", "topic", "step", "order", "mistakes"]
    name: str = Field("", max_length=40)


class AnswerIn(BaseModel):
    round: int
    number: int = Field(ge=0, le=100)
    given: str = Field("", max_length=300)


class LevelIn(BaseModel):
    level: Literal["A2", "B1", "B2", "C1"] | None = None
    change: Literal["easier", "harder"] | None = None


def add_routes(app, store):
    quiz = Quiz(store)

    @app.get("/api/play")
    def home():
        return quiz.home()

    @app.post("/api/play/start")
    def start(sent: StartIn):
        return quiz.start(sent.kind, sent.name)

    @app.post("/api/play/answer")
    def answer(sent: AnswerIn):
        return quiz.answer(sent.round, sent.number, sent.given)

    @app.post("/api/play/level")
    def level(sent: LevelIn):
        if not sent.level and not sent.change:
            raise HTTPException(422, "Please choose a level.")
        return quiz.set_level(sent.level, sent.change)
