"""The Quiz page: a quiz for every day and a level map. Both follow the user's English level.

All questions are in quiz_questions.txt. They are written by hand, so the AI is not needed here and
cannot teach anything wrong. The addresses start with /api/play, because /api/quiz is the review of saved words.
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
    key: str             # its line in the file. This is also its name in the saved results
    step: str
    level: int           # 1 is A2, 2 is B1, 3 is B2 and 4 is C1
    before: str
    after: str
    answers: tuple       # everything that is right. The first one is shown
    wrong: tuple
    trap: str            # the wrong answer for "Find the mistake", or nothing
    hint: str            # with a hint, the answer can also be typed
    why: str

    def sentence(self, word):
        text = " ".join(f"{self.before}{'' if word == NOTHING else word}{self.after}".split())
        text = re.sub(r" (?=[.,!?])", "", text)
        return text[:1].upper() + text[1:]

    def is_right(self, given):
        return _plain(given) in {_plain(answer) for answer in self.answers}


@dataclass(frozen=True)
class Step:
    id: str
    title: str
    level: int
    kinds: tuple         # the kinds of mistakes from the chats that this step helps with
    rule: tuple
    questions: tuple


QUESTION = re.compile(r"(?P<before>[^\[\]|]*)\[(?P<answers>[^\[\]|]+)\](?: \((?P<hint>[^()]+)\))?(?P<after>[^\[\]|]*)\|(?P<wrong>[^\[\]]+)")


def _plain(text):
    return " ".join(text.replace("’", "'").replace("‘", "'").lower().split()).strip(" .,!?")


def _question(line, why, step, level):
    found = QUESTION.fullmatch(line)
    if not found:
        raise ValueError("it needs one [answer] and then | wrong answers")
    answers = tuple(part.strip() for part in found["answers"].split("/"))
    options = [part.strip() for part in found["wrong"].split("|")]
    wrong = tuple(option.lstrip("*") for option in options)
    traps = [option[1:] for option in options if option.startswith("*")]
    if len(wrong) < 2 or not all(wrong) or not all(answers):
        raise ValueError("it needs at least two wrong answers")
    if {_plain(option) for option in wrong} & {_plain(answer) for answer in answers} or len(set(wrong)) < len(wrong):
        raise ValueError("an answer is there twice")
    if len(traps) > 1 or NOTHING in traps:
        raise ValueError("only one wrong answer can have a *, and it must be a word")
    if not why:
        raise ValueError("the line with the reason is missing")
    return Question(line.split("|")[0].strip(), step, level, found["before"], found["after"].rstrip(), answers, wrong,
                    traps[0] if traps else "", found["hint"] or "", why)


def read_questions(text):
    """Returns the steps of the level map, and the problems in the file. A line with a problem is left out."""
    steps, problems, level, step, waiting = [], [], 0, None, None

    def finish(why=""):
        nonlocal waiting
        if waiting:
            number, line = waiting
            waiting = None
            try:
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
        if line.startswith("=="):
            name = line[2:].strip()
            if name in LEVELS:
                level = LEVELS.index(name) + 1
            else:
                problems.append(f"Line {number}: {name} is not a level.")
        elif line.startswith("="):
            parts = [part.strip() for part in line[1:].split("|")] + ["", ""]
            step = {"id": parts[0], "title": parts[1], "level": level, "rule": [], "questions": [],
                    "kinds": tuple(kind.strip() for kind in parts[2].split(",") if kind.strip())}
            steps.append(step)
        elif not step or not level:
            problems.append(f"Line {number}: there is no step above it. {line}")
        elif line.startswith(">"):
            step["rule"].append(line[1:].strip())
        else:
            waiting = number, line
    finish()
    steps.sort(key=lambda one: one["level"])
    return [Step(**one | {"rule": tuple(one["rule"]), "questions": tuple(one["questions"])}) for one in steps if one["questions"]], problems


# ---- the user's level ----
#
# The level is a number: 1 is the middle of A2, 2 the middle of B1, 3 the middle of B2 and 4 the middle of C1.
# "Doubt" says how sure Lumen is. After every answer, Lumen asks: for which level is this answer likely?

GAMES = {"gap": (0.3, 0), "mistake": (0.1, 0.1), "type": (0.02, 0.3)}      # how often a guess is right, and how much harder it is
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

TOTAL = {"check": 12, "daily": 10, "step": 8}
# The daily quiz: how much harder than the user's level each question is, and the game. It starts and ends with easier ones
DAILY = [(-1, "gap"), (-0.5, "mistake"), (-0.2, "gap"), (-0.5, "gap"), (0, "mistake"), (-0.3, "gap"), (0.2, "mistake"),
         (-0.6, "gap"), (0.4, "gap"), (-0.8, "mistake")]
STEP = ["gap", "gap", "mistake", "gap", "mistake", "gap", "mistake", "gap"]
CHECK = ["gap", "gap", "mistake"] * 4
COMES_BACK = (2, 5, 7)              # places in the daily quiz for questions that the user got wrong before
COMES_BACK_AFTER = (1, 3, 7)        # days. After three right answers in a row, the question is learned
STEP_COUNTS = 0.4                   # in a step, the user has just read the rule. So these answers say less about the level


def _stars(score):
    return 3 if score == TOTAL["step"] else 2 if score >= 6 else 1 if score == 5 else 0


class Quiz:
    def __init__(self, store, text=None, today=date.today, rng=random):
        self.store, self.today, self.rng = store, today, rng
        self.steps, problems = read_questions(FILE.read_text(encoding="utf-8") if text is None else text)
        for problem in problems:
            log.warning("quiz_questions.txt: %s", problem)
        self.step = {step.id: step for step in self.steps}
        self.question = {question.key: question for step in self.steps for question in step.questions}
        self._lock = threading.Lock()              # two clicks at the same time must not answer two questions

    # ---- what the page shows first ----

    def home(self):
        level, days = self._level(), self.store.quiz_days()
        today = self.today()
        daily = self.store.last_quiz("daily", "", today.isoformat())
        done = [item for item in daily["items"] if item["right"] is not None] if daily else []
        path, now = self._path(level["shown"])
        return {
            "level": self._show_level(level), "path": path, "now": now,
            "today": {"date": today.isoformat(), "total": TOTAL["daily"], "answered": len(done), "finished": bool(daily and daily["finished"]),
                      "score": sum(item["right"] for item in done), "missed": self._missed(done)},
            "streak": self._streak(days), "days": [day for day in days if day[:7] == today.isoformat()[:7]],
            "focus": [point["kind"] for point in self.store.weak_points() if any(point["kind"] in step.kinds for step in self.steps)],
        }

    def _level(self):
        level = self.store.quiz_level()
        if level:
            return level
        start = LEVELS.index(self.store.settings()["level"]) + 1
        return {"skill": start, "doubt": 0.8, "shown": start, "checked": False}

    def _show_level(self, level):
        """The place is for the marker on the page, from 0 to 1. It never stands in another level than the name says."""
        shown = level["shown"]
        place = min(max(level["skill"] - 0.5, shown - 0.97), shown - 0.03) / len(LEVELS)
        return {"name": LEVELS[shown - 1], "place": round(place, 3), "checked": level["checked"], "chat": self.store.settings()["level"]}

    def _streak(self, days):
        """How many days in a row the user has played. Today can still be missing."""
        played, day = set(days), self.today()
        if day.isoformat() not in played:
            day -= timedelta(days=1)
        count = 0
        while day.isoformat() in played:
            count, day = count + 1, day - timedelta(days=1)
        return count

    def _path(self, shown):
        """The level map. Everything below the user's level is open. At the user's level, each step opens the next one."""
        best, before_is_done, now, path = self.store.quiz_scores(), False, None, []
        for number, name in enumerate(LEVELS, 1):
            steps = []
            for step in (step for step in self.steps if step.level == number):
                stars = _stars(best.get(step.id, 0))
                is_open = number < shown or stars > 0 or before_is_done or (number == shown and not steps)
                if is_open and not stars and number >= shown and now is None:
                    now = step.id
                steps.append({"id": step.id, "title": step.title, "stars": stars, "open": is_open, "rule": step.rule})
                before_is_done = stars > 0
            path.append({"level": name, "steps": steps})
        return path, now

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

    def start(self, kind, step_id=""):
        with self._lock:
            today, step_id = self.today().isoformat(), step_id if kind == "step" else ""
            found = self.store.last_quiz(kind, step_id, today)
            if found and not found["finished"]:
                return self._view(found)                  # go on where the user stopped
            if found and kind == "daily":
                raise HTTPException(409, "You have finished today's quiz. The next one comes tomorrow.")
            if kind == "step":
                path, _ = self._path(self._level()["shown"])
                step = next((step for level in path for step in level["steps"] if step["id"] == step_id), None)
                if not step:
                    raise HTTPException(404, "This step does not exist.")
                if not step["open"]:
                    raise HTTPException(409, "This step is still locked. Finish the step before it first.")
            return self._view(self.store.add_quiz(kind, step_id, today))

    def answer(self, round_id, number, given):
        with self._lock:
            this = self.store.quiz(round_id)
            if not this or number >= len(this["items"]) or this["items"][number]["q"] not in self.question:
                raise HTTPException(404, "This round is over. Please start a new one.")
            item = this["items"][number]
            question = self.question[item["q"]]
            if item["right"] is None:                     # a second click on the same answer changes nothing
                item["given"], item["right"] = given, question.is_right(given)
                self._save_answer(this, item, question)
            step = self.step[question.step]
            return {"right": item["right"], "answer": question.answers[0], "sentence": question.sentence(question.answers[0]),
                    "why": question.why, "topic": step.title, "rule": step.rule,
                    **({"summary": this["summary"]} if this["finished"] else self._view(this))}

    def _save_answer(self, this, item, question):
        level, kind = self._level(), this["kind"]
        before = level["shown"]
        if kind != "check":
            level["skill"], level["doubt"] = learn(level["skill"], level["doubt"], question.level, item["game"], item["right"],
                                                   STEP_COUNTS if kind == "step" else 1)
        if len(this["items"]) < TOTAL[kind]:
            if kind != "check":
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
        this["summary"] = {
            "kind": kind, "step": this["step"], "score": score, "total": len(this["items"]), "stars": _stars(score) if kind == "step" else 0,
            "missed": self._missed(this["items"]), "level": self._show_level(level),
            "change": 0 if kind == "check" else level["shown"] - before,
            "streak": self._streak([*days, day]), "first_today": day not in days,
        }
        this["finished"] = True
        self.store.save_quiz(this["id"], this["items"], score, this["summary"])

    def _view(self, this):
        """A round for the page. If no question is waiting, choose the next one now, so it fits the user's level at this moment."""
        items = this["items"]
        if items and items[-1]["right"] is None and items[-1]["q"] not in self.question:
            items.pop()                                   # the file with the questions has changed
        if not items or items[-1]["right"] is not None:
            items.append(self._next(this))
            self.store.save_quiz(this["id"], items)
        item = items[-1]
        question = self.question[item["q"]]
        step = self.step.get(this["step"])
        return {"round": this["id"], "kind": this["kind"], "total": TOTAL[this["kind"]],
                "results": [one["right"] for one in items[:-1]],
                "step": step and {"id": step.id, "title": step.title, "rule": step.rule},
                "item": {"game": item["game"], "before": question.before, "after": question.after, "hint": question.hint if item["game"] != "mistake" else "",
                         "options": item["options"], "trap": question.trap if item["game"] == "mistake" else ""}}

    def _missed(self, items):
        found = [(item, self.question[item["q"]]) for item in items if item["right"] is False and item["q"] in self.question]
        return [{"before": question.before, "after": question.after, "answer": question.answers[0], "why": question.why,
                 "given": question.trap if item["game"] == "mistake" and not item["given"] else item["given"],
                 "sentence": question.sentence(question.answers[0]), "step": question.step, "topic": self.step[question.step].title}
                for item, question in found]

    # ---- choosing a question ----

    def _next(self, this):
        number, history = len(this["items"]), self._history()
        used = {item["q"] for item in this["items"]}
        used_steps = {self.question[key].step for key in used if key in self.question}
        skill = self._level()["skill"]
        if this["kind"] == "step":
            return self._item(self._freshest(self.step[this["step"]].questions, STEP[number], used, history), STEP[number], skill, history)
        if this["kind"] == "check":
            skill, _, _ = self._checked_level(this["items"])
            # A question tells the most about the user if it is about as hard as the user is good
            steps = self._steps_at(_nearest(skill + 0.2), used_steps)
            question = self.rng.choice([one for one in self.rng.choice(steps).questions if one.key not in used and one.trap])
            return self._item(question, CHECK[number], 0, {})
        harder, game = DAILY[number]
        old = [key for key in self._due(history) if key not in used and self.question[key].step not in used_steps
               and abs(self.question[key].level - skill) < 1.5] if number in COMES_BACK else []
        if old:                                           # with the other game than last time
            question = self.question[self.rng.choice(old)]
            return self._item(question, "gap" if history[question.key][-1][2] == "mistake" else "mistake", skill, history)
        steps = self._steps_at(_nearest(skill + harder), used_steps)
        focus = {point["kind"] for point in self.store.weak_points()}
        step = self.rng.choices(steps, [self._need(step, focus, history) for step in steps])[0]
        return self._item(self._freshest(step.questions, game, used, history), game, skill, history)

    def _steps_at(self, level, used_steps):
        """The steps of this level that are not in the round yet. If there are none, the ones of the nearest level."""
        near = sorted({step.level for step in self.steps}, key=lambda one: (abs(one - level), one))
        for one in near:
            steps = [step for step in self.steps if step.level == one and step.id not in used_steps]
            if steps:
                return steps
        return [step for step in self.steps if step.level == near[0]]

    def _need(self, step, focus, history):
        """Topics that the user often gets wrong come more often, here and in the chats."""
        answers = [right for question in step.questions for _, right, _ in history.get(question.key, [])]
        wrong = (answers.count(False) + 0.5) / (len(answers) + 2)
        return (1 + 3 * wrong) * (2.5 if focus & set(step.kinds) else 1)

    def _freshest(self, questions, game, used, history):
        """New questions come first, and then the ones that the user has not seen for the longest time."""
        free = [question for question in questions if question.key not in used] or list(questions)
        free = [question for question in free if question.trap] or free if game == "mistake" else free

        def seen(question):
            return history[question.key][-1][0] if question.key in history else ""
        oldest = min(map(seen, free))
        return self.rng.choice([question for question in free if seen(question) == oldest])

    def _item(self, question, game, skill, history):
        if game == "mistake" and not question.trap:
            game = "gap"
        if game == "gap" and question.hint:
            was_right = any(right for _, right, _ in history.get(question.key, []))
            if was_right or skill > question.level + 0.3:         # typing is harder, so it is for what the user knows already
                game = "type"
        options = [] if game == "type" else [question.answers[0], *(word for word in question.wrong if game == "gap" or word != question.trap)]
        self.rng.shuffle(options)
        return {"q": question.key, "game": game, "options": options, "given": "", "right": None}

    def _checked_level(self, items):
        """What the level check says until now: the level, the doubt, and the most likely name."""
        weights = _believe(2.4, 1.4)
        for item in items:
            if item["right"] is not None and item["q"] in self.question:
                weights = _after(weights, self.question[item["q"]].level, item["game"], item["right"])
        names = [sum(weight for one, weight in zip(POSSIBLE, weights) if _nearest(one) == number) for number in range(1, len(LEVELS) + 1)]
        return *_middle(weights), names.index(max(names)) + 1

    def _history(self):
        """All answers of the last months: {question: [(day, was it right, game), ...]}, oldest first."""
        history = {}
        for this in self.store.quizzes((self.today() - timedelta(days=150)).isoformat()):
            for item in this["items"]:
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
        return ("The Quiz page has a map with grammar topics. Each step has a short rule and 8 questions, and you see why each answer is right.")
    daily = store.last_quiz("daily", "", today().isoformat())
    if daily and daily["finished"]:
        return "You have finished today's quiz. If you want to play more, choose a step on the map of the Quiz page."
    return "A new grammar quiz waits for you every day on the Quiz page. The questions fit your level, and you see why each answer is right."


# ---- the addresses for the page ----


class StartIn(BaseModel):
    kind: Literal["daily", "step", "check"]
    step: str = Field("", max_length=40)


class AnswerIn(BaseModel):
    round: int
    number: int = Field(ge=0, le=100)
    given: str = Field("", max_length=100)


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
        return quiz.start(sent.kind, sent.step)

    @app.post("/api/play/answer")
    def answer(sent: AnswerIn):
        return quiz.answer(sent.round, sent.number, sent.given)

    @app.post("/api/play/level")
    def level(sent: LevelIn):
        if not sent.level and not sent.change:
            raise HTTPException(422, "Please choose a level.")
        return quiz.set_level(sent.level, sent.change)
