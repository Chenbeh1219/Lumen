"""Exact calculations for a question such as "My flight leaves at 14:30 ... When should I leave home?"

A small AI understands such a question, but it is bad at numbers. So it only writes the steps, for example
{"what": "arrive at the airport", "unit": "", "calculate": "14:30 - 3:00"}, and this file calculates them.

It is strict, because a wrong result is worse than none. A step may only use numbers from the question, because otherwise
the AI calculated something in its head. And every number has its unit, so 2 hours + 30 minutes are never 32.
"""
import ast
import math
import operator
import re
import warnings
from calendar import monthrange
from datetime import date, datetime
from typing import NamedTuple

from .quicktools import OPERATIONS

CLOCK = re.compile(r"(?<![\d:])(\d{1,3}):([0-5]\d)(?![\d:])")
DAY = re.compile(r"(?<!\d)(\d{4})-(\d{1,2})-(\d{1,2})(?!\d)")
OF_DAY = re.compile(r"(?<![\d:.])(\d{1,2})(?:[:.](\d\d))? ?(am\b|pm\b|a\.m|p\.m|o['’]clock|点)|(?<![\d:])(\d{1,2}):(\d\d)(?![\d:])", re.I)        # 2:30 pm, 8 am, 14:30
NUMBER = re.compile(r"\d+(?:,\d{3})*(?:\.\d+)?")
NUMBER_WORDS = {word: number for number, word in enumerate("""zero one two three four five six seven eight nine ten eleven twelve thirteen fourteen
    fifteen sixteen seventeen eighteen nineteen twenty""".split())} | {"thirty": 30, "forty": 40, "fifty": 50, "sixty": 60, "seventy": 70,
    "eighty": 80, "ninety": 90, "hundred": 100, "thousand": 1000, "million": 1_000_000, "dozen": 12, "half": 0.5, "quarter": 0.25}
# Small numbers, and the numbers of hours, days, weeks and so on that everybody knows
KNOWN_NUMBERS = {*range(13), 24, 28, 29, 30, 31, 52, 60, 100, 365, 366, 1000, 3600}

# Lengths of time. Only units of the same group can change into each other, because a month has 28 to 31 days
UNITS = {word: unit for unit, words in (("minutes", "minute minutes min mins 分钟"), ("hours", "hour hours hr hrs h 小时 钟头"), ("days", "day days 天"),
                                        ("weeks", "week weeks 星期 周"), ("months", "month months 个月"), ("years", "year years")) for word in words.split()}
SIZES = {"minutes": ("clock", 1), "hours": ("clock", 60), "days": ("day", 1), "weeks": ("day", 7), "months": ("month", 1), "years": ("month", 12)}
CHANGES = {("hours", ast.Mult, 60): "minutes", ("minutes", ast.Div, 60): "hours", ("weeks", ast.Mult, 7): "days", ("days", ast.Div, 7): "weeks",
           ("years", ast.Mult, 12): "months", ("months", ast.Div, 12): "years", ("hours", ast.Div, 24): "days", ("days", ast.Mult, 24): "hours"}
FACTORS = {"clock": {24, 60, 1440, 3600}, "day": {7, 24, 28, 30, 31, 52, 365, 366}, "month": {4, 12, 28, 30, 31, 52, 365}}
WITH_UNIT = re.compile(rf"(\d+(?:,\d{{3}})*(?:\.\d+)?|[a-z]+)(?:(?: and a half)?[ -]?个?半?({'|'.join(sorted(UNITS, key=len, reverse=True))})(?![a-z]))?")
HOURS_MINUTES = re.compile(r"(\d+) ?(?:hours?|hrs?|h)(?: and)? ?(\d{1,2}) ?(?:minutes?|mins?|m)\b", re.I)
NUMBER_UNIT = re.compile(rf"(?<![\w.:])(\d+(?:\.\d+)?) ?({'|'.join(word for word in UNITS if word.isascii())})\b", re.I)
LENGTH = re.compile(r"\b(?:hours?|minutes?|length|duration|how long)\b", re.I)
NOW_IS = re.compile(r"\bit(?:['’]s| is) ([^,.?!]{1,12}?) now\b|\bnow(?:,? it(?:['’]s| is))? (\d[^,.?!]{0,10})|现在(?:是)?([^,.?!，。？！]{1,8})", re.I)
HOW_LONG = re.compile(r"\bhow (?:long|much (?:more |free )?time|many (?:more )?(?:hours|minutes))\b|多久|多长时间|几个?小时|几分钟|多少(?:个?小时|分钟)", re.I)
WHEN = re.compile(r"\b(?:when|what time)\b|几点|什么时候", re.I)
EVENING = re.compile(r"\b(?:evening|tonight|night|afternoon|dinner)\b|晚|下午", re.I)
ABOUT_NOW = re.compile(r"\b(?:now|until|till|left|still|yet|already|since|ago|late|remain\w*|current\w*)\b|现在|还|已经", re.I)

FUTURE = re.compile(r"\b(?:until|till|left|before|tomorrow|(?:can|should|will|must) i|leaves|starts|opens|closes|begins|comes)\b|还有|还能|还可以", re.I)
PAST = re.compile(r"\b(?:been|since|ago|was|were|did|had|woke|got|started|left at)\b|已经", re.I)
# With one of these words, a time can go forward and back: "The film takes 2 hours. I leave 10 minutes before the end"
BACK = re.compile(r"\b(?:before|early|earlier|sooner|behind|ahead|difference|zones?|fast|slow|ago|less|shorter|except|without)\b|前|早|快|慢|时差", re.I)
A_DIFFERENCE = re.compile(r"\bdifferen|\bby how much\b|\bhow (?:much|many) (?:more|less|fewer|[a-z]+er)\b|\b(?:cheaper|better)\b|多多少|少多少|便宜|相差|差多少", re.I)

# "Lisa has twice as many books as Tom. Together they have 36 books." But "half the books" is a part of all of them
TIMES_AS = re.compile(r"\b(twice|double|half|(\w+) times) (?:as (?!an? |the )|the (?:number|amount|price|cost|age|size|weight|length|money)\b)|的([一二两三四五六七八九十]|\d+)倍", re.I)
TOGETHER = re.compile(r"\b(?:together|altogether|in total|combined)\b|一共|总共|加起来|合起来", re.I)

IN_FRONT = ("RM", "$", "S$", "€", "£", "¥")              # these are written before the number
MONEY = {"rm": "ringgit", "myr": "ringgit", "ringgit": "ringgit", "$": "dollar", "s$": "dollar", "usd": "dollar", "sgd": "dollar", "dollar": "dollar",
         "dollars": "dollar", "€": "euro", "eur": "euro", "euro": "euro", "euros": "euro", "£": "pound", "gbp": "pound", "¥": "yuan", "rmb": "yuan", "cny": "yuan", "yuan": "yuan",
         "元": "yuan", "块": "yuan", "令吉": "ringgit", "美元": "dollar"}
# If the answer is 12.66 of these, the user needs 13. But 46.42 for each person is not 47, and nobody is 18 because of 17.6
WHOLE = re.compile(r"^(?!.*\b(?:per|each|average|age|old)\b).*\b(?:days?|weeks?|months?|years?|people|persons?|boxes|packs?|bags?|bottles?|tickets?|trips?|buses|cars?|tables?|rooms?)\b", re.I)
# There are no 3.5 of these
PEOPLE = re.compile(r"(?:people|persons|students|children|kids|friends|boys|girls|teachers|guests|players|passengers|adults|tickets|seats|buses|cars|taxis|"
                    r"rooms|tables|boxes|packs|packets)\b", re.I)
A_PRICE = re.compile(r"\b(?:costs?|prices?|pay|money|fees?|fares?|bill|change|earns?|salary|budget|discount)\b", re.I)
BELOW_ZERO = re.compile(r"\b(?:degrees?|temperature|minus|below|debt|owes?)\b|°|(?<!\d)-\d|度|负|欠", re.I)          # here a result can be less than zero
MONTH = r"(?:jan|feb|mar|apr|may|june?|july?|aug|sep|oct|nov|dec)[a-z]*"
A_DATE = re.compile(rf"\d{{1,2}}(?:st|nd|rd|th)?(?: of)? {MONTH}\b(?:,? \d{{4}})?|\b{MONTH} \d{{1,2}}(?:st|nd|rd|th)?\b(?:,? \d{{4}})?|\d{{1,4}}([-/.])\d{{1,2}}\1\d{{1,4}}|"
                    r"\d+ ?[年月日号]|\d+(?:st|nd|rd|th)\b", re.I)
DIGITS = "零一二三四五六七八九"
CHINESE_TIME = re.compile(r"(凌晨|早上|早晨|上午|中午|下午|傍晚|晚上|今晚|夜里|半夜)? ?(?<![\d.:一二三四五六七八九十])(\d{1,2}|二十[一二三四]?|十[一二三四五六七八九]?|[一二两三四五六七八九])点"
                          r"(钟|整|半|[一三]刻|(?:\d{1,2}|[二三四五]?十[一二三四五六七八九]?|零?[一二三四五六七八九])分|[0-5]\d(?![\d%]))?")
DISCOUNT = re.compile(r"([一二三四五六七八九1-9])\.?([一二三四五六七八九1-9])?折")
WEEKDAYS = ("monday", "tuesday", "wednesday", "thursday", "friday", "saturday", "sunday")
MONTHS = ("jan", "feb", "mar", "apr", "may", "jun", "jul", "aug", "sep", "oct", "nov", "dec")
TODAY_IS = re.compile(rf"\btoday(?: is|['’]s)(?: a)? ({'|'.join(WEEKDAYS)})\b|\bit(?: is|['’]s)(?: a)? ({'|'.join(WEEKDAYS)}) (?:today|now)\b|"
                      r"今天是?(?:星期|周|礼拜)([一二三四五六日天])", re.I)
# Words for a day that is not written as a date. The AI has to find the date
SOME_DAY = re.compile(r"\b(?:tomorrow|yesterday|weekends?|(?:next|last|this) (?:week|month|year))\b|(?<![\d/])\d{1,2}/\d{1,2}(?![\d/])|[明后昨前]天|周末|(?:周|星期|礼拜)[一二三四五六日天]|[下上这]个?(?:周|星期|礼拜|月)|[明去今]年", re.I)
EDGE = re.compile(r"\b(?:end|start|beginning|first|last|whole|entire)\b|底|初|整", re.I)
HOLIDAYS = {"christmas": (12, 25), "christmas eve": (12, 24), "new year": (1, 1), "new year's eve": (12, 31), "valentine": (2, 14), "halloween": (10, 31),
            "圣诞": (12, 25), "元旦": (1, 1)}
PLACES = ("first", "second", "third", "fourth", "fifth", "sixth", "seventh", "eighth")


class WrongStep(ValueError):
    """The AI used the wrong earlier step. So all the steps can be wrong, also if nothing uses this one."""


class Amount(NamedTuple):
    """A number with its unit, a time of day (in minutes), or a day. "time" is one like 2:00 that can be a time of day or two hours."""
    value: float
    kind: str = "number"                # number, clock, time or day
    unit: str = ""


class Worked(NamedTuple):
    results: str                        # every step with its exact result, for the AI
    shown: str                          # the calculations as a list, for the user
    last: str                           # the last result in a few words, if the AI writes something else
    value: tuple                        # the last result to compare, such as ("clock", 90) for 1.5 hours
    sure: bool = True                   # did the AI find the same result twice?

    def agrees(self, other):
        """The same result, also if one of them has no unit."""
        (kind, value), (other_kind, other_value) = self.value, other.value
        if not {kind, other_kind} <= {"number", "clock", "day", "month"}:          # a date or a time of day has to be exactly the same
            return self.value == other.value
        if kind == other_kind:
            sizes = (1,)
        elif "number" in (kind, other_kind):                # 10 without a unit can be 10 minutes or 10 hours
            sizes = [size for group, size in SIZES.values() if group in (kind, other_kind)]
        else:
            return False
        return any(math.isclose(value * (size if kind == "number" else 1), other_value * (size if other_kind == "number" else 1), rel_tol=1e-4, abs_tol=1e-9) for size in sizes)


# ---- how amounts are written ----

def _number(value):
    return f"{round(value, 4):,.12g}".replace("-", "−")


def _count(number, unit):
    return f"{_number(number)} {unit[:-1] if number == 1 else unit}"


def _length(minutes):
    """6 hours 35 minutes"""
    seconds = round(minutes * 60)
    parts = ((seconds // 3600, "hours"), (seconds // 60 % 60, "minutes"), (seconds % 60, "seconds"))
    return " ".join(_count(number, unit) for number, unit in parts if number) or "0 minutes"


def _clock(minutes):
    """10:15, or "6:15 on the next day"."""
    days, rest = divmod(round(minutes), 24 * 60)
    return f"{rest // 60}:{rest % 60:02d}" + {0: "", 1: " on the next day", -1: " on the day before"}.get(days, f" ({days} days later)")


def _day(number):
    day = date.fromordinal(round(number))
    return f"{day.day} {day:%B} {day.year}"


def _is_whole(value):
    return abs(value - round(value)) < 1e-6                 # 300 / 0.6 is 500.00000000000006 for a computer


def _in_words(value, unit):
    """395 minutes are "6 hours 35 minutes", 7.5714 weeks are "7 weeks and 4 days", and 17.5833 years are "17 years and 7 months"."""
    if unit == "minutes" and value >= 90 or unit == "hours" and value > 0 and not _is_whole(value):
        return _length(value * SIZES[unit][1])
    for small, large in (("days", "weeks"), ("months", "years")):
        size = SIZES[large][1]
        number = value * SIZES[unit][1] if unit in (small, large) else 0
        if number >= (size if unit == large else 2 * size) and _is_whole(number) and round(number) % size:
            return f"{_count(round(number) // size, large)} and {_count(round(number) % size, small)}"
    return ""


def _split(unit):
    """"RM per litre" is ("RM", " per litre"), and "RM" is ("RM", "")."""
    return re.fullmatch(r"(.*?)((?: per |/).*|)", unit, re.S).groups()


def _result(amount, what):
    """60 RM is "RM60", 432 minutes are "432 minutes (7 hours 12 minutes)", and 12.66 months are "12.66 months (12 is not enough, so 13)"."""
    value, unit = amount.value, amount.unit
    if amount.kind == "day":
        return f"{date.fromordinal(round(value)):%A}, {_day(value)}"
    if amount.kind == "clock":
        return _clock(value)
    if unit in SIZES:
        text, words = _count(value, unit), _in_words(value, unit)
        if words:
            return f"{text} ({words})" if _is_whole(value) else words          # nobody says "7.5714 weeks"
    else:
        text = f"{value:,.2f}".replace("-", "−") if unit.lower() in MONEY and not _is_whole(value) else _number(value)
        sign, rest = _split(unit)
        text = f"{sign}{text}{rest}" if sign in IN_FRONT else f"{text} {unit}".strip()
    if value > 1 and not _is_whole(value) and unit.lower() not in MONEY and WHOLE.search(f"{unit} {what}"):
        text += f" ({_number(value // 1)} is not enough, so {_number(value // 1 + 1)})"
    return text


SIGNS = {ast.Add: "+", ast.Sub: "−", ast.Mult: "×", ast.Div: "÷"}
FUNCTIONS = {"floor": (" down", math.floor), "int": (" down", math.trunc), "ceil": (" up", math.ceil), "round": ("", lambda value: math.floor(value + 0.5)),
             "sqrt": ("", math.sqrt)}
ONE_STEP = "the computer writes minutes as hours and minutes itself, so one step is enough: divide by 60, with the unit hours"


class _Simpler(ast.NodeTransformer):
    """a // b is floor(a / b), a % b is what is left then, and round(a, 2) only says how to write a."""

    def visit_BinOp(self, node):
        self.generic_visit(node)
        if not isinstance(node.op, (ast.FloorDiv, ast.Mod)):
            return node
        whole = ast.Call(ast.Name("floor"), [ast.BinOp(node.left, ast.Div(), node.right)], [])
        return whole if isinstance(node.op, ast.FloorDiv) else ast.BinOp(node.left, ast.Sub(), ast.BinOp(whole, ast.Mult(), node.right))

    def visit_Call(self, node):
        self.generic_visit(node)
        return node.args[0] if getattr(node.func, "id", "") == "round" and len(node.args) == 2 else node


def _written(node, names):
    """The calculation the way people write it, such as "80 × (1 − 25 ÷ 100)" and "14:30 − 3 hours"."""
    if isinstance(node, ast.BinOp):
        weak = [isinstance(each, ast.BinOp) and isinstance(each.op, (ast.Add, ast.Sub)) for each in (node.left, node.right)]
        strong = isinstance(node.op, (ast.Mult, ast.Div))
        left, right = _written(node.left, names), _written(node.right, names)
        for one, other in ((node.left, node.right), (node.right, node.left)):          # "Monday + 10 days", and not "Monday + 10"
            if isinstance(one, ast.Name) and isinstance(other, ast.Name) and names[one.id].kind == "day" and names[other.id].kind == "number":
                days = _count(names[other.id].value, names[other.id].unit or "days")
                left, right = (left, days) if other is node.right else (days, right)
        if weak[0] and strong:
            left = f"({left})"
        if weak[1] and (strong or isinstance(node.op, ast.Sub)) or isinstance(node.right, ast.BinOp) and isinstance(node.op, ast.Div):
            right = f"({right})"
        return f"{left} {SIGNS[type(node.op)]} {right}"
    if isinstance(node, ast.UnaryOp):
        return f"−{_written(node.operand, names)}"
    if isinstance(node, ast.Call):
        inner = _written(node.args[0], names)
        if node.func.id == "sqrt":
            return f"√{inner}" if isinstance(node.args[0], ast.Name) else f"√({inner})"
        return f"({inner}, rounded{FUNCTIONS[node.func.id][0]})"
    value, kind, unit = names[node.id]
    if kind == "day":
        return _day(value)
    if kind == "clock":
        return _clock(value)
    if kind == "time":
        return f"{value // 60}:{value % 60:02d}"
    return _length(value * 60) if unit == "hours" and value > 0 else _count(value, unit) if unit == "minutes" else _number(value)


# ---- what the question says ----

def _chinese_number(text):
    """二十五 is 25"""
    if text.isdigit():
        return int(text)
    tens, ten, ones = text.replace("两", "二").removeprefix("零").rpartition("十")
    return (("零一二三四五六七八九".index(tens) if tens else 1) * 10 if ten else 0) + (DIGITS.index(ones) if ones else 0)


def clearer(question):
    """Chinese times and discounts in a form that a small AI understands: 下午3点半 is 15:30, and 八折 means that you pay 80%."""
    def clock(found):
        part, hour, rest = found[1] or "", _chinese_number(found[2]), found[3] or ""
        if hour > 24 or not (part or rest or found[2].isdigit()):          # 一点 can also be "a little"
            return found[0]
        minute = {"": 0, "钟": 0, "整": 0, "半": 30, "一刻": 15, "三刻": 45}.get(rest)
        if part in ("下午", "傍晚") and hour < 12 or part == "中午" and hour < 4 or part in ("晚上", "今晚", "夜里", "半夜") and 4 < hour < 12:          # 晚上一点 is 1:00
            hour += 12
        elif part in ("晚上", "今晚", "夜里", "半夜", "凌晨") and hour == 12:
            hour = 0
        return f"{part}{hour}:{_chinese_number(rest.rstrip('分')) if minute is None else minute:02d}"

    def percent(found):
        ten, one = (int(digit) if digit.isdigit() else DIGITS.index(digit) for digit in (found[1], found[2] or "0"))
        return f"{found[0]} (pay {ten * 10 + one}% of the price)"
    return DISCOUNT.sub(percent, CHINESE_TIME.sub(clock, question))


def _numbers(text):
    return {float(number.replace(",", "")) for number in NUMBER.findall(text)} | \
           {NUMBER_WORDS[word] for word in re.findall(r"[a-z]+", text.lower()) if word in NUMBER_WORDS}


def _times_of_day(text):
    """"2:30 pm" is 14:30, in minutes. Without am or pm, "2:30" can be both."""
    times = set()
    for found in OF_DAY.finditer(text):
        hour, minute, half = int(found[1] or found[4]), int(found[2] or found[5] or 0), (found[3] or "").lower()[:1]
        if half in ("a", "p"):
            times.add((hour % 12 + (12 if half == "p" else 0)) * 60 + minute)
        else:
            times |= {hour * 60 + minute, (hour + 12 if 0 < hour < 12 else hour) * 60 + minute}
    return times | ({12 * 60} if re.search(r"\bnoon\b", text, re.I) else set())


class Given:
    """The numbers, units, times and dates in the question. A calculation may only use these."""

    def __init__(self, text, today):
        text = text.lower().replace("’", "'")
        self.text, self.today, self.used, self.ways = text, today, set(), set()          # ways: do the steps go forward or back in time?
        units = {number: set() for number in _numbers(text)}          # every number, and the units that follow it
        for number, unit in WITH_UNIT.findall(OF_DAY.sub(" ", text)):          # "2:20 pm" says nothing about "20 minutes"
            if number in NUMBER_WORDS or number[0].isdigit():
                units[NUMBER_WORDS[number] if number in NUMBER_WORDS else float(number.replace(",", ""))].add(UNITS.get(unit, ""))
        if re.search(r"\ban hour\b", text):
            units.setdefault(1, set()).add("hours")
        halves = {0, 15, 30, 45} if re.search(r"\b(?:half|quarter)\b|半|刻", text) else {0}
        if 30 in halves:                                    # "2 and a half hours"
            units = {0.5: {""}} | {number + 0.5: set(found) for number, found in units.items()} | units
        self.units = {number: min(found) if len(found) == 1 else "" for number, found in units.items()}

        hours, minutes, plain = ({number for number, found in units.items() if unit in found} for unit in ("hours", "minutes", ""))
        self.lengths = {hour * 60 + minute for hour in hours | {0} for minute in minutes | halves} - {0}
        self.lengths |= {int(hour) * 60 + int(minute) for hour, minute in re.findall(r"(\d{1,2}) ?(?:h|hours?|小时)(?: and)? ?(\d{1,2})(?!\d)", text)}          # 2h45
        told = next(filter(None, (found[1] or found[2] or found[3] for found in NOW_IS.finditer(text))), "")
        self.now = (max if EVENING.search(told) else min)(_times_of_day(told), default=None)          # "It is 22:30 now"
        named = set(OF_DAY.findall(text))
        self.is_about_now = len(named) < 2 or bool(ABOUT_NOW.search(text))          # not "from 11 pm to 6 am"
        self.clocks = _times_of_day(text)
        # "School starts at 7:40" is not 19:40. With two times, such as "from 9:00 to 5:30", the AI decides what fits
        self.only_time = min(self.clocks) if len(named) == 1 and not EVENING.search(text) else None
        self.clocks |= {time + part for time in self.clocks for part in halves} | {time - part for time in self.clocks for part in halves - {45}}
        times = {hour * 60 + minute for hour in plain if hour <= 24 for minute in halves | {number for number in plain if number < 60}}          # "at 8"
        times |= {int(hour) * 60 + int(minute) for hour, minute in re.findall(r"(?<!\d)(\d{1,2})\.(\d\d)(?!\d)", text)}          # "at 9.30"
        self.hours, self.minutes = hours, minutes
        self.times = self.clocks | self.lengths | times | {time + 12 * 60 for time in times} | plain | minutes | {0, 24 * 60}

    def number(self, value):
        if value in (52, 365, 366) and value not in self.units and re.search(r"month|月", self.text) and not re.search(r"year|年|annual", self.text):
            raise ValueError(f"{value:.0f} {'weeks' if value == 52 else 'days'} are a whole year, but the question is about a month. A month has about 4 weeks or 30 days")
        near = (value, value * 100, value * 1000, value / 100, value / 1000, value - 1, value + 1, (1 - value) * 100, (value - 1) * 100)      # 0.15 is 15%
        if value in KNOWN_NUMBERS or any(abs(each - number) < 1e-6 for each in near for number in self.units):
            return Amount(value, "number", self.units.get(value, "") if value != 1 else "")          # 1 is mostly a part of "1 - 25/100"
        for number, unit in self.units.items():             # 14 days are the "2 weeks" in the question
            for other in SIZES:
                same = _convert(Amount(number, "number", unit), other) if unit else None
                if same and abs(same.value - value) < 1e-6:
                    return same
        raise ValueError(f"{_number(value)} is not in the question. Write how to get it from the numbers in the question")

    def day(self, day):
        """The date for a calculation. A small AI sometimes finds a date in its head, and then it is often wrong."""
        months = {MONTHS.index(name) + 1 for name in re.findall(rf"\b({'|'.join(MONTHS)})", self.text)} | {int(number) for number in re.findall(r"(\d{1,2}) ?月", self.text)}
        for found in re.finditer(r"\d{1,4}([-/.])\d{1,2}\1\d{1,4}", self.text):          # 3/5/2027 can be in March or in May
            months |= {int(part) for part in re.findall(r"\d+", found[0])}
        # The first or the last day for "How many days are there in June?". But "before 15 January" is not about 1 January
        last = monthrange(day.year, day.month)[1]
        exact = {int(number) for name, number in _days_in(self.text) if name == day.month}
        is_edge = day.day in (1, last) and (not exact or bool(EDGE.search(self.text)))
        if len(exact) == 1 and day.day not in self.units and not is_edge and min(exact) in range(1, last + 1):
            day = day.replace(day=min(exact))               # the AI wrote 1 January for "before 15 January"
        in_month = day.month in months if months else re.search(r"\d(?:st|nd|rd|th)\b|\d ?[日号]", self.text)          # "on the 15th"
        if not (day == self.today or in_month and (day.day in self.units or months and is_edge) or SOME_DAY.search(self.text)
                or any(name in self.text and (day.month, day.day) == when for name, when in HOLIDAYS.items())
                or any(name in self.text and day.weekday() == number for number, name in enumerate(WEEKDAYS))
                or (day.month, day.day) in ((1, 1), (12, 31)) and re.search(r"\byears?\b|\bin \d{4}\b|年", self.text)):
            raise ValueError(f"{day} is not in the question. Only use today and the dates in the question, and add or subtract the days, such as today + 30")
        return Amount(day.toordinal(), "day")

    def named_times(self):
        return f"the times there ({', '.join(_clock(time) for time in sorted(self.clocks)[:8])}) or " if self.clocks else ""

    def time(self, minutes):
        self.used |= {minutes, minutes - 12 * 60, minutes + 12 * 60}
        if minutes - 12 * 60 == self.only_time:
            minutes = self.only_time
        if minutes not in self.times and minutes % 60 == 0 and minutes // 60 in self.minutes:
            return Amount(minutes // 60, "number", "minutes")          # the AI wrote 25 minutes as 25:00
        if minutes not in self.times and minutes in self.hours:
            return Amount(minutes, "number", "hours")       # the AI wrote 3 hours as 0:03
        for other in (minutes + 12 * 60, minutes - 12 * 60):
            if minutes not in self.times and other in self.clocks:
                return Amount(other, "clock")               # the AI wrote "8 pm" as 8:00
        if minutes not in self.times:
            raise ValueError(f"{minutes // 60}:{minutes % 60:02d} is not in the question. Use {self.named_times()}the step that it comes from")
        if (minutes in self.clocks) == (minutes in self.lengths):
            return Amount(minutes, "time")
        if minutes in self.clocks:
            return Amount(minutes, "clock")
        return Amount(minutes / 60, "number", "hours") if minutes >= 60 else Amount(minutes, "number", "minutes")


# ---- calculating ----

# What comes out of "time of day - time of day" and so on. Everything else makes no sense, such as "day + time of day"
KINDS = {
    ast.Add: {"number number": "number", "clock number": "clock", "number clock": "clock", "clock time": "clock", "time clock": "clock",
              "time time": "time", "time number": "time", "number time": "time", "day number": "day", "number day": "day"},
    ast.Sub: {"number number": "number", "clock clock": "number", "time clock": "number", "number time": "number", "clock number": "clock",
              "clock time": "time", "time time": "time", "time number": "time", "day number": "day", "day day": "number"},
    ast.Mult: {"number number": "number"},
    ast.Div: {"number number": "number"},
}
COMPARES = {ast.Lt: operator.lt, ast.LtE: operator.le, ast.Gt: operator.gt, ast.GtE: operator.ge, ast.Eq: operator.eq, ast.NotEq: operator.ne}
NO_UNIT = "a time and a number do not fit together. Write 40 minutes as 0:40 and 2 hours as 2:00"
TOO_EARLY = "the result is less than zero. Write the later time first, or add 24:00 to the morning if it is the next morning"


def _convert(amount, unit):
    """The same length in another unit: 1.5 hours are 90 minutes. None if this is not possible, such as hours and days."""
    if amount.unit == unit:
        return amount
    old, new = SIZES.get(amount.unit), SIZES.get(unit)
    return amount._replace(value=amount.value * old[1] / new[1], unit=unit) if old and new and old[0] == new[0] else None


def _fit(left, right, unit):
    """Both sides of + - or < in the same unit, so 2 hours + 30 minutes are 150 minutes. `unit` is the unit of the step."""
    kinds = {left.kind, right.kind}
    if kinds == {"number"}:
        known = [each.unit for each in (left, right) if each.unit in SIZES]
        if not known or len(known) == 1 and "" not in (left.unit, right.unit):
            return left, right
        small = min(known, key=lambda each: SIZES[each][1])
        if len(known) == 1 and unit in SIZES and unit != small:
            raise ValueError(NO_UNIT)                       # "step1 + 30" with hours in step 1 and minutes in this step
    elif "number" in kinds:
        small = "days" if "day" in kinds else "minutes"     # these numbers stand next to a day or a time
        if small == "minutes" and unit in ("minutes", "hours"):
            left, right = (each._replace(unit=unit) if each.kind == "number" and not each.unit else each for each in (left, right))
        elif small == "minutes" and "" in (each.unit for each in (left, right) if each.kind == "number"):
            raise ValueError(NO_UNIT)
    else:
        return left, right
    both = tuple(each if each.kind != "number" else each._replace(unit=small) if not each.unit else _convert(each, small) for each in (left, right))
    if None in both:
        raise ValueError("these two units do not fit together")
    return both


def _months_later(day, months):
    start = date.fromordinal(round(day))
    year, month = divmod(start.year * 12 + start.month - 1 + round(months), 12)
    return date(year, month + 1, min(start.day, monthrange(year, month + 1)[1])).toordinal()


def _full_months(first, last):
    first, last = date.fromordinal(round(first)), date.fromordinal(round(last))
    return (last.year - first.year) * 12 + last.month - first.month - (last.day < first.day)


def _unit_of(left, sign, right, given):
    """The unit of a number that comes out: 40 minutes * 6 are minutes, 90 minutes / 60 are hours, and 3 hours / 20 minutes are only 9."""
    if isinstance(sign, (ast.Add, ast.Sub)):
        if left.kind == right.kind == "number":
            return left.unit if left.unit == right.unit else ""
        return "days" if left.kind == "day" else "minutes"
    if isinstance(sign, ast.Mult) and left.unit in SIZES and right.unit in SIZES and SIZES[left.unit][0] != SIZES[right.unit][0]:
        return min(left.unit, right.unit, key=list(SIZES).index)          # 3 hours a day * 5 days are hours
    for one, other in ((left, right), (right, left))[:2 if isinstance(sign, ast.Mult) else 1]:
        if one.unit in SIZES and other.unit not in SIZES:
            if other.value in FACTORS[SIZES[one.unit][0]] and other.value not in given.units:
                return CHANGES.get((one.unit, type(sign), other.value), "")
            return "" if re.search(r"\bper\b|/", other.unit) else one.unit
    return ""


def _calculate(node, names, given, unit):
    """The exact result of a calculation as an Amount. `unit` is the unit that the AI wants for the step."""
    if isinstance(node, ast.Name):
        if node.id == "now" and not given.is_about_now:
            raise ValueError(f"the question is not about the time now. Use {given.named_times()}a step")
        if node.id not in names:
            raise ValueError(f"{node.id} has no result. Only use a step that has a calculation, or write the number or the date itself")
        return names[node.id]
    if isinstance(node, ast.UnaryOp) and isinstance(node.op, ast.USub):
        amount = _calculate(node.operand, names, given, unit)
        return amount._replace(value=-amount.value)
    if isinstance(node, ast.Call) and getattr(node.func, "id", "") in FUNCTIONS and len(node.args) == 1:
        amount = _calculate(node.args[0], names, given, unit)
        if amount.kind != "number" or amount.value < 0:
            raise ValueError(f"{node.func.id} needs a number")
        if {unit, amount.unit} & {"minutes", "hours"}:
            raise ValueError(ONE_STEP)
        value = FUNCTIONS[node.func.id][1](round(amount.value, 9))
        return Amount(value) if node.func.id == "sqrt" else amount._replace(value=value)
    if not isinstance(node, ast.BinOp) or type(node.op) not in SIGNS:
        raise ValueError("it is not a simple calculation")
    left, right = (_calculate(each, names, given, unit) for each in (node.left, node.right))
    subtracts, calculate = isinstance(node.op, ast.Sub), OPERATIONS[type(node.op)]
    if isinstance(node.op, (ast.Add, ast.Sub)) and (left == Amount(1) or right == Amount(1)):
        for one, other in ((node.left, right), (node.right, left)):          # "step1 - 1", and the question says "1 hour"
            if isinstance(one, ast.Name) and names[one.id] == Amount(1) and (other.kind != "number" or other.unit in SIZES):
                names[one.id] = Amount(1, "number", given.units.get(1, ""))
        left, right = (_calculate(each, names, given, unit) for each in (node.left, node.right))
    if left.kind == "day":
        months = _convert(right, "months") if right.unit in ("months", "years") else None
        if months and not isinstance(node.op, (ast.Mult, ast.Div)):
            return Amount(_months_later(left.value, calculate(0, months.value)), "day")
        if subtracts and right.kind == "day" and unit == "years" and left.value >= right.value:
            return Amount(_full_months(right.value, left.value), "number", "months")          # so an age is exact
    if isinstance(node.op, (ast.Add, ast.Sub)):
        for one, amount, other in ((node.left, left, right), (node.right, right, left)):          # RM120 + 2 hours. But "2 * 80" for 2 days can be money
            if isinstance(one, ast.Name) and amount.unit in SIZES and other.unit and not any(word in UNITS for word in re.findall(r"[a-z]+", other.unit.lower())):
                raise ValueError(f"{amount.unit} and {other.unit} do not fit together")
        left, right = _fit(left, right, unit)
    else:                                                   # "0:40 * 6": here a time is always a length
        for one, other in ((node.left, right), (node.right, left)):
            if isinstance(one, ast.Name) and one.id.startswith("step") and names[one.id].unit in ("months", "years") and other.value in FACTORS["month"] - {12} \
                    and other.value not in given.units:     # but "4 times as old" is right
                raise ValueError("months and years are not equally long. Use the dates and the unit days, such as today - 2027-01-31")
        left, right = (Amount(each.value, "number", "minutes") if each.kind == "time" else each for each in (left, right))
        if isinstance(node.op, ast.Div) and not (isinstance(node.left, ast.Name) and node.left.id.startswith("value")) and left.unit == "days" and right == Amount(30) and 30 not in given.units:
            raise ValueError("months are not equally long. Write one step with the two dates and the unit months, such as today - 2027-01-31")
        if isinstance(node.op, ast.Div):
            left = _convert(left, right.unit) or left
        change = CHANGES.get((left.unit, type(node.op), right.value))
        if isinstance(node.op, ast.Div) and left.unit in ("minutes", "hours") and unit in ("minutes", "hours") and change != unit \
                and right.value in FACTORS["clock"] and right.value not in given.units and not right.unit:
            raise ValueError(f"the time is already in {left.unit}, so do not divide it by {_number(right.value)}")
    kind = KINDS[type(node.op)].get(f"{left.kind} {right.kind}")
    if not kind and isinstance(node.op, ast.Sub) and (left.kind, right.kind) == ("number", "clock"):
        lengths = [step for step, amount in names.items() if step.startswith("step") and amount.unit in ("minutes", "hours")]
        if lengths and isinstance(node.right, ast.Name) and node.right.id.startswith("step"):          # "8 - step1", but the 6 hours 45 minutes are in step2
            raise ValueError(f"{node.right.id} is a time of day ({_clock(right.value)}). The length is in {lengths[-1]} ({_result(names[lengths[-1]], '')}), so use {lengths[-1]}")
        later = min((time for time in given.clocks if time > right.value), default=None)          # "The shop closes at 18:00. I arrive at 16:30"
        raise ValueError(f"{_written(node.left, names)} is a length, and {_clock(right.value)} is a time of day"
                         + (f". For the time between two times of day, use only these two and no other step: {_clock(later)} - {_clock(right.value)}" if later else ""))
    if not kind:
        raise ValueError("these two do not fit together")
    if subtracts and left == Amount(given.now, "clock") and right.kind == "clock" and right.value < left.value and FUTURE.search(given.text) and not PAST.search(given.text):
        raise ValueError(f"{_clock(right.value)} is on the next day. Write the later time first, and add a day to it: {_clock(right.value)} + 24:00 - {_clock(left.value)}")
    value = calculate(left.value, right.value)
    if value < 0 and subtracts and kind == "number" and left.kind != "number":
        raise ValueError("the result is less than zero. Write the later date first" if left.kind == "day" else TOO_EARLY)
    if kind == "clock" and 24 * 60 not in (left.value, right.value):
        given.ways.add(type(node.op))
    return Amount(value, kind, _unit_of(left, node.op, right, given) if kind == "number" else "")


def _compare(node, what, names, given):
    """"Yes, because 13.2 is less than 15" """
    sign = COMPARES.get(type(node.ops[0]))
    left, right = _fit(*(_calculate(each, names, given, "") for each in (node.left, node.comparators[0])), "")
    kinds = {left.kind, right.kind}
    if not sign or len(node.ops) > 1 or len(kinds - {"time"}) > 1:
        raise ValueError("these two can not be compared")
    left, right = round(left.value, 9), round(right.value, 9)
    words = ("before", "the same as", "after") if kinds & {"clock", "day"} else ("less than", "the same as", "more than")
    line = f"{_written(node.left, names)} is {words[(left > right) - (left < right) + 1]} {_written(node.comparators[0], names)}"
    if re.match(r"(?:which|who|what|when|where|how)\b", what, re.I):
        return line                                         # "Which one is cheaper? Yes" is no answer
    return f"{'Yes' if sign(left, right) else 'No'}, because {line}"


def _not_in_parts(unit, what):
    """"students" if a step counts students, because half a student is not possible. "" for prices, averages and other things."""
    if A_PRICE.search(what) or re.search(r"\b(?:per|each|average)\b", f"{unit} {what}", re.I):
        return ""
    if PEOPLE.fullmatch(unit):
        return unit
    things = re.sub(r"^(?:the )?(?:number of )?(?:\w+ (?=\w+$))?", "", what, flags=re.I)          # "number of free tickets"
    if unit in SIZES or _split(unit)[0].lower() in MONEY or not (PEOPLE.match(things) or re.search(r"\bfree\b", what, re.I)):
        return ""
    return unit or things


def _step(text, what, unit, known, given, is_last=True):
    """("80 × 0.75 = RM60", the result as an Amount) for one calculation. The result of a comparison is None."""
    names = dict(known)

    def name(amount):
        names[f"value{len(names)}"] = amount
        return f"value{len(names) - 1}"
    # Every date, time and number gets a name. So only names and signs are left, and nothing else can run
    if re.search(r"[\w)] ?% ?[\w(]", text) and (unit in ("minutes", "hours") or re.search(r"% ?(?:60|24)\b", text)):
        raise ValueError(ONE_STEP)                          # "125 % 60"
    text = re.sub(r"(\d+(?:\.\d+)?) ?%(?! ?[\w(])", r"(\1/100)", text)          # "80 * 25%"
    text = re.sub(r"\bmath\.|\.days\b", "", text)          # "(today - 2027-01-31).days"
    text = re.sub(r"\((\w+) ?\+ ?(\w+) ?- ?1\) ?//? ?\2\b", r"ceil(\1 / \2)", text)          # a trick of programmers: "(26 + 4 - 1) / 4"
    text = re.sub(r"(\b[\d.]+|\bstep\d+|\([^()]*\)) ?\*\* ?(?:0\.5|\(1 ?/ ?2\))", r"sqrt(\1)", text)          # "36 ** 0.5"
    code = DAY.sub(lambda found: name(given.day(date(*map(int, found.groups())))), text)
    code = HOURS_MINUTES.sub(lambda found: f"{found[1]}:{int(found[2]):02d}", code)
    code = re.sub(r"(?<=\d):(\d)(?![\d:])", r":0\1", code)          # "0:3"
    code = re.sub(r"(?<![\d:])(\d{1,2}):([6-9]\d)(?![\d:])", lambda found: f"{int(found[1]) + 1}:{int(found[2]) - 60:02d}", code)          # "0:75"
    code = CLOCK.sub(lambda found: name(given.time(int(found[1]) * 60 + int(found[2]))), code)
    code = NUMBER_UNIT.sub(lambda found: name(given.number(float(found[1]))._replace(unit=UNITS[found[2].lower()])), code)          # "14:30 - 40 minutes"
    code = re.sub(r"(?<![\w.])\d+(?:\.\d+)?(?!\w)", lambda found: name(given.number(float(found[0]))), code)
    with warnings.catch_warnings():
        warnings.simplefilter("error", SyntaxWarning)       # "3and 4" is no calculation, and no reason for a warning in the black window
        node = _Simpler().visit(ast.parse(code.strip(), mode="eval").body)
    if isinstance(node, ast.Compare):
        return _compare(node, what, names, given), None
    if re.match(r"(?:the )?number of\b", what, re.I) and isinstance(node, ast.BinOp) and isinstance(node.op, (ast.Add, ast.Sub)):
        for part in (node.left, node.right):                # "number of coffees: step1 - 2", but step1 is a price
            if isinstance(part, ast.Name) and part.id.startswith("step") and part.id in names and _split(names[part.id].unit)[0].lower() in MONEY:
                raise WrongStep(f"{part.id} is money ({_result(names[part.id], '')}), and not a {what.removeprefix('the ')}")
    result = _calculate(node, names, given, unit)
    if result.kind == "number" and result.value < 0 and is_last and isinstance(node, ast.BinOp) and isinstance(node.op, ast.Sub) and A_DIFFERENCE.search(given.text):
        node.left, node.right = node.right, node.left       # "Which one is cheaper, and by how much?" The bigger number comes first
        result = _calculate(node, names, given, unit)
    same_day = re.sub(r"\+\s*24:00|24:00\s*\+", "", text)
    if same_day != text and 24 not in given.units and result.kind != "clock" and (_convert(result, "minutes") or result).value >= 24 * 60:
        return _step(same_day, what, unit, known, given, is_last)          # the AI added a day, but both times are on the same day
    if result.kind == "time":                               # only the step can tell if this is a time of day or a length
        result = Amount(result.value, "number", "minutes") if unit in ("minutes", "hours") or LENGTH.search(what) else Amount(result.value, "clock")
        if result.kind == "number" and result.value < 0:
            raise ValueError(TOO_EARLY)
    if result.kind == "clock" and unit in ("minutes", "hours"):
        lengths = [step for step, amount in known.items() if amount.unit in ("minutes", "hours")]
        raise ValueError(f"the result is a time of day, and not a number of {unit}{f'. The length is in {lengths[-1]}' if lengths else ''}")
    if result.unit == "days" and unit == "months" and isinstance(node, ast.BinOp) and isinstance(node.op, ast.Sub):
        last, first = (_calculate(side, names, given, "") for side in (node.left, node.right))
        if first.kind == last.kind == "day":
            months = _full_months(first.value, last.value)
            parts = ((months, "months"), (round(last.value) - _months_later(first.value, months), "days"))
            return f"{_written(node, names)} = {' and '.join(_count(*part) for part in parts if part[0])} ({_count(result.value, 'days')})", result
    if result.kind == "number":
        difference = isinstance(node, ast.BinOp) and isinstance(node.op, (ast.Add, ast.Sub)) and result.unit in SIZES and unit in SIZES
        result = _convert(result, unit) or (result if difference else result._replace(unit=unit or result.unit))
        numbers = [names[each.id].value for each in ast.walk(node) if isinstance(each, ast.Name) and each.id in names]
        things = "" if is_last or _is_whole(result.value) or not all(map(_is_whole, numbers)) else _not_in_parts(result.unit, what)
        if things:
            raise ValueError(f"{_number(result.value)} {things} are not possible. Write floor({text}) to get {_number(result.value // 1)}, "
                             f"or ceil({text}) to get {_number(result.value // 1 + 1)}, whatever is right in this question")
    # "12 is not enough, so 13" is about things that somebody needs. So it comes from a division, and it is no price
    counts = (isinstance(node, ast.Name) or any(isinstance(each, ast.Div) for each in ast.walk(node))) and not A_PRICE.search(what)
    shown = _result(result, what if counts else "")
    if isinstance(node, ast.Call) and node.func.id != "sqrt":
        node, how = node.args[0], FUNCTIONS[node.func.id][0]
        before = _calculate(node, names, given, unit)
        if not _is_whole(before.value):
            return f"{_written(node, names)} = {_number(before.value)}, rounded{how} to {shown}", result
    return shown if isinstance(node, ast.Name) else f"{_written(node, names)} = {shown}", result


def _with_places(names):
    """The names in an order get their place in words, so "who is in the middle?" is easy to see."""
    if not 2 < len(names) <= len(PLACES):
        return ", ".join(names)
    places = [[PLACES[number]] for number in range(len(names))]
    places[-1].append("last")
    if len(names) % 2:
        places[len(names) // 2].append("in the middle")
    return ", ".join(f"{' and '.join(place)} = {name}" for place, name in zip(places, names))


def _money(text):
    """{"ringgit": "rm"}: each kind of money in a text, and how it is written there."""
    return {MONEY[word]: word for word in re.findall(r"s\$|[$€£¥]|美元|元|块|令吉|[a-z]+", text.lower()) if word in MONEY}


def _unit(unit, question):
    """The unit that the AI wrote. But in a question with 55 cents and RM15 the result is in RM, and often nobody named the money."""
    unit = UNITS.get(unit.lower(), unit)
    word, rest = _split(unit)
    asked, kind = _money(question), MONEY.get(word.lower())
    if not kind or kind in asked:
        return unit
    if not asked:
        return unit if re.search(r"\b(?:cents?|sen|pence|penny)\b", question, re.I) else rest.strip()
    word = next(iter(asked.values()))
    return next((sign for sign in IN_FRONT if sign.lower() == word), word) + rest


def _value(result, line):
    """What two results have in common if they are the same: 1.5 hours are 90 minutes, and "3 is less than 4" is "4 is more than 3"."""
    if not result:
        says = re.match(r"Yes|No", line)
        return "compared", says[0] if says else tuple(sorted(NUMBER.findall(line)))
    whole = re.search(r" is not enough, so ([\d,]+)\)$", line)
    value = float(whole[1].replace(",", "")) if whole else abs(result.value)
    if result.unit in SIZES:
        return SIZES[result.unit][0], value * SIZES[result.unit][1]
    if result.kind in ("clock", "day"):
        return "time of day" if result.kind == "clock" else "date", round(result.value)
    return "number", value


def _dates_in(text):
    return {found[0] for found in A_DATE.finditer(text) if found[1] or re.search(rf"{MONTH}|月", found[0], re.I)}


def _days_in(text):
    """{(1, 15)} for "before 15 January" """
    english = rf"\b(\d{{1,2}})(?:st|nd|rd|th)?(?: of)? ({'|'.join(MONTHS)})[a-z]*|\b({'|'.join(MONTHS)})[a-z]* (\d{{1,2}})(?!\d)"
    return {(MONTHS.index((found[2] or found[3]).lower()) + 1, int(found[1] or found[4])) for found in re.finditer(english, text, re.I)} \
        | {(int(month), int(day)) for month, day in re.findall(r"(\d{1,2}) ?月 ?(\d{1,2}) ?[日号]", text)}


def _wrong_kind(result, message, others):
    """"How long can I sleep?" needs a length of time, and "When do I wake up?" a time of day. `others`: results that the last step does not use."""
    if result and result.unit in ("minutes", "hours") and abs(result.value) < 1e-6 and HOW_LONG.search(message):
        return "The result is 0 minutes, and that can not be right here. For hours and minutes, one step is enough, such as 125 / 60 with the unit hours."
    if result and result.kind == "number" and result.value < 0 and re.search(r"\bhow (?:many|much|old|long)\b|多少|几[个天本人年张]|多久|多大", message, re.I):
        return "The result is less than zero, and that can not be right here. Look at the order: the bigger number comes first."
    if not result or bool(HOW_LONG.search(message)) == bool(WHEN.search(message)):
        return ""
    if HOW_LONG.search(message) and result.kind == "clock":
        lengths = [step for step, amount in others.items() if amount.unit in ("minutes", "hours")]
        return (f"The question asks for a length of time, but the last step gives a time of day ({_clock(result.value)}). "
                + (f"The length is in {lengths[-1]} ({_result(others[lengths[-1]], '')}), so use {lengths[-1]} there." if lengths else "Add the step that is still missing."))
    if WHEN.search(message) and result.kind == "number" and result.unit in ("minutes", "hours"):
        return f"The question asks for a time, but the last step gives a length ({_result(result, '')}). Add the step that is still missing."
    return ""


def _parts(message):
    """(36, 2) for "Lisa has twice as many books as Tom. Together they have 36 books". Then 36 are 2 + 1 equal parts.
    None if there is another number, because then the question can be about something else."""
    found = TIMES_AS.search(message)
    if not found:
        return None
    if found[3]:
        times = _chinese_number(found[3])
    elif found[2]:                                          # "3 times", "three times" or "many times"
        times = int(found[2]) if found[2].isdigit() else NUMBER_WORDS.get(found[2].lower(), 0)
    else:
        times = 2
    for sentence in re.split(r"(?<=[!?。？！])|(?<=\.)(?!\d)", message):
        numbers = _numbers(sentence.lower())
        if TOGETHER.search(sentence) and not sentence.endswith(("?", "？")) and numbers and times > 1:
            return None if _numbers(message.lower()) - {max(numbers), times, 0.5, 1, 2} else (max(numbers), times)
    return None


def _needed(steps):
    """The numbers of the steps that lead to the last one."""
    needed = {len(steps)}
    for number in range(len(steps), 0, -1):
        if number in needed:
            needed |= {int(each) for each in re.findall(r"step(\d+)", steps[number - 1].get("calculate", ""))}
    return needed


def work_out(steps, question, now=None):
    """Calculate the steps that the AI wrote. A calculation can use step1, step2, today and now.

    Returns (Worked, "") or (None, what is wrong with the steps).
    """
    now = now or datetime.now()
    given, today, told = Given(question, now.date()), now.toordinal(), TODAY_IS.search(question)
    if told:                                                # "If today is Monday": the last Monday. The date itself does not matter
        wanted = WEEKDAYS.index((told[1] or told[2]).lower()) if told[1] or told[2] else "一二三四五六日天".index(told[3]) % 7
        today -= (now.weekday() - wanted) % 7
    known = {"today": Amount(today, "day"), "now": Amount(now.hour * 60 + now.minute if given.now is None else given.now, "clock")}
    if any(re.search(r"\bnow\b", step.get("calculate", "")) for step in steps):
        given.only_time = None                              # at 13:00, "how long until 7:40?" is about the evening
    results, shown, last, result, value, needed = [], [], "", None, (), _needed(steps)
    message = question.rpartition("\n")[2]                  # only the newest one, and not the chat before it
    parts, hint = _parts(message), ""
    if parts:
        total, times, all_parts = map(_number, (*parts, parts[1] + 1))
        hint = (f"Think of equal parts: the smaller one is 1 part, and the bigger one is {times} parts. So {total} are {all_parts} parts. "
                f"Start with one part: {total} / {all_parts}.")
    for number, step in enumerate(steps, 1):
        what = step["what"].strip().rstrip(":.?")
        title = what[:1].upper() + what[1:]
        if "fact" in step:
            result = None
            names = [name.strip() for name in step["fact"].split(",") if name.strip()]
            if not names:
                return None, f'Step {number} ({what}) is empty. Write what you found in "fact".'
            results.append(f"{number}. {what}: {_with_places(names)}")
            last = f"{title}: {', '.join(names)}"
            shown.append(last)
            order = tuple(name.lower() for name in names)
            value = "names", min(order, order[::-1])        # from the oldest or from the youngest
            continue
        text = re.sub(r"(?<=\d),(?=\d{3}\b)", "", step["calculate"].replace("×", "*").replace("÷", "/").replace("−", "-")).strip(" =")
        if not re.search(r"\w", text):
            return None, f'Step {number} ({what}) is empty. Write its number, time or date in "calculate", such as 2027-01-31, or leave the step out.'
        unit = _unit(step["unit"].strip(), question)
        if unit in ("", "days") and re.search(r"\bhow many months\b|几个月|多少个?月", message, re.I) and len(DAY.findall(text)) + text.count("today") == 2:
            unit = "months"                                 # "How many months is that?" The days alone are no answer
        try:
            line, result = _step(text, what, unit, known, given, number == len(steps))
        except (ZeroDivisionError, SyntaxError, ValueError, OverflowError) as problem:
            if number not in needed and not isinstance(problem, WrongStep):
                continue                                    # nothing uses this step, so the mistake in it does not matter
            if hint:
                return None, hint
            if isinstance(problem, ZeroDivisionError):
                return None, f"Step {number} ({text}) divides by zero."
            return None, f"Step {number} ({text}) can not be calculated: {'it is not a simple calculation' if isinstance(problem, SyntaxError) else problem}."
        if result and result.kind == "number" and result.value < 0 and number < len(steps) and not BELOW_ZERO.search(message):
            uses = [f"step{each} is {steps[int(each) - 1]['what'].strip()}" for each in dict.fromkeys(re.findall(r"step(\d+)", text))]
            return None, hint or f"Step {number} ({text}) is less than zero, and that can not be right here. " + (f"Look at the numbers of the steps: {', '.join(uses)}." if uses else "The bigger number comes first.")
        if result:
            known[f"step{number}"] = result
        value = _value(result, line)
        results.append(f"{number}. {what}: {line}")
        last = f"{title}{':' if result else '?'} {line.split(' = ')[-1]}"
        if " = " in line or not result or len(steps) == 1:              # a number from the question is not worth showing
            shown.append(f"{title}{':' if result else '?'} {line}")
    if not steps or len(given.units) > 1 and all("fact" in step for step in steps):
        return None, "The question has numbers, but there is no calculation."
    if not shown:
        return None, "These steps only repeat what the question says. Add the step that calculates the answer, such as step1 + step2."
    used = steps[-1].get("calculate", "")
    problem = _wrong_kind(result, message, {step: amount for step, amount in known.items() if step.startswith("step") and step not in used and step != f"step{len(steps)}"})
    if result and result.kind == "clock" and len(given.ways) > 1 and not BACK.search(message):          # 23:40 + 0:45, and then step1 - 0:50
        problem = ("One step goes forward in time, and another one goes back. That can not be right here. "
                   "Use only + if the question asks when something ends, or only - if it asks when to start.")
    if parts and result and not any(math.isclose(amount.value, parts[0] * part / (parts[1] + 1), rel_tol=1e-6)
                                    for name, amount in known.items() if name.startswith("step") for part in (1, parts[1])):
        problem = hint
    if len(_dates_in(message)) > 1 and re.search(r"\bdays?\b|\bweeks?\b|\bhow long\b|天|周|星期|多久", message, re.I) \
            and not any(DAY.search(step.get("calculate", "")) for step in steps):
        problem = "Months are not equally long. Write the dates themselves, such as 2027-03-31, and subtract the first date from the last one."
    # "My class starts at 9:30 and takes 1 hour. When does it end?" is not about the time now
    if OF_DAY.search(message) and given.now is None and not given.used & given.clocks and any(re.search(r"\bnow\b", step.get("calculate", "")) for step in steps):
        problem = f"The question does not ask about the time now. Use {given.named_times()}a step."
    # "My ticket is valid for 30 days from 5 March" is not about today
    dates, used = _dates_in(message), " ".join(step.get("calculate", "") for step in steps)
    if dates and re.search(r"\btoday\b", used) and not DAY.search(used.replace(f"{now:%Y-%m-%d}", "")):
        problem = f"The question does not ask about today. Use the date there ({min(dates)}), and write it like 2027-01-31."
    if result and result.unit in ("minutes", "hours") and len(steps) > 1 and round(result.value * SIZES[result.unit][1]) in given.lengths:
        used = {int(hour) * 60 + int(minute) for number in needed & {*range(1, len(steps) + 1)} for hour, minute in CLOCK.findall(steps[number - 1].get("calculate", ""))}
        used |= {time + 12 * 60 for time in used} | {time - 12 * 60 for time in used} | {given.now}
        unused = [found[0].strip() for found in OF_DAY.finditer(message) if not _times_of_day(found[0]) & used]
        if unused:                                          # 21:00 - (21:00 - 0:35) is only the 35 minutes again
            problem = f"The result is only the {_result(result, '')} from the question, and the steps do not use {unused[0]}. Use it in the calculation."
    if problem:
        return None, problem
    worked = Worked("\n".join(results), "\n".join(f"- {line}" for line in shown), last, value)
    return worked._replace(**{name: _only_weekdays(getattr(worked, name)) for name in ("results", "shown", "last")}) if told else worked, ""


def _only_weekdays(text):
    """"Monday + 10 days = Thursday", because "If today is Monday" says nothing about the date."""
    return re.sub(rf"(?:\w+day, )?\b(\d{{1,2}} {MONTH} \d{{4}})", lambda found: f"{datetime.strptime(found[1], '%d %B %Y'):%A}", text, flags=re.I)


def left_out(steps, message):
    """The numbers in the question that the steps do not use, such as ["25 minutes"]. A small AI sometimes forgets a part of the question."""
    if _parts(message):
        return []                                           # work_out looks at these numbers itself
    message, used, times = message.lower(), set(), set()
    for number in _needed(steps) & {*range(1, len(steps) + 1)}:
        text = re.sub(r"step\d+", " ", steps[number - 1].get("calculate", steps[number - 1].get("fact", "")))
        times |= {int(hour) * 60 + int(minute) for hour, minute in CLOCK.findall(text)}
        used |= _numbers(text) | {float(part) for day in DAY.findall(text) for part in day}
    used |= {part for time in times for part in (time, time / 60, time // 60, time // 60 % 12, time % 60)}
    used |= {near for each in used for near in (each * 100, each * 1000, each / 100, each / 1000, (1 - each) * 100, (each - 1) * 100)}

    def is_used(*numbers):
        return any(abs(number - each) < 1e-6 for number in numbers for each in used)
    # Times of day and dates do not count, because a question often has one more than it needs: "The shop opens at 9 am"
    forgotten, rest = [], OF_DAY.sub(" ", A_DATE.sub(" ", message))
    together = [(found.span(), found[0]) for found in HOURS_MINUTES.finditer(rest)]          # "1 hour 15 minutes" is one part
    for part, whole in re.findall(r"(\d+)/(\d+)", rest):
        if not int(whole) or not is_used(int(whole), int(part) / int(whole), 1 - int(part) / int(whole)):
            forgotten.append(f"{part}/{whole}")
    for found in WITH_UNIT.finditer(re.sub(r"\d+/\d+", lambda part: " " * len(part[0]), rest)):
        number = NUMBER_WORDS.get(found[1], 0) if found[1].isalpha() else float(found[1].replace(",", ""))
        unit = UNITS.get(found[2])
        half = [number + 0.5] if re.search(r" and a half|半", found[0]) else []          # "2 and a half hours" can be 2.5 or 2:30
        same = [each * SIZES[unit][1] / size for each in [number, *half] for group, size in SIZES.values() if group == SIZES[unit][0]] if unit else [number, number * 12]
        if (number > 1 or number == 1 and unit == "hours") and found[1] not in ("dozen", "hundred", "thousand", "million") and not is_used(*same):
            forgotten.append(next((text for (start, end), text in together if start <= found.start() < end), found[0].strip()))
    return list(dict.fromkeys(forgotten))


# ---- checking what the AI says about the results ----

def _fits(text, source, last):
    """Only numbers from the question and the results, and no "yes" that should be "no". 63.60 is 63.6, 13 is 12.66, and 2:15 is 14:15.
    A sentence only in Chinese does not fit either, because the user wants to learn English."""
    if re.search(r"[\u4e00-\u9fff]", text) and not re.search(r"[a-z]{2}", text, re.I):
        return False
    says, right = (re.search(pattern, words) for pattern, words in ((r"^\W*(Yes|No)\b", text), (r"\? (Yes|No), because", last)))
    if says and right and says[1] != right[1]:
        return False
    numbers, times = _numbers(source), {time % (12 * 60) for time in _times_of_day(source)}
    if any((int(hour) * 60 + int(minute)) % (12 * 60) not in times for hour, minute in CLOCK.findall(text)):
        return False
    for written in NUMBER.findall(CLOCK.sub("", text)):
        decimals = len(written.partition(".")[2])
        if not any(abs(round(number, decimals) - float(written.replace(",", ""))) < 1e-9 for number in numbers):
            return False
    return True


def checked(text, question, worked):
    """What the AI says about the results, up to the first wrong number. If nothing is left, this is the last result."""
    source = f"{question}\n{worked.results}"
    known = _money(source)
    for word in sorted(MONEY, key=len, reverse=True):
        if MONEY[word] not in known:                        # "$3.33", but nobody said that these are dollars
            text = re.sub(rf"(?<![a-z]){re.escape(word)} ?(?=\d)|(?<=\d) ?{re.escape(word)}(?![a-z])", "", text, flags=re.I)
    end = 0
    for sentence in re.finditer(r".+?(?:[.!?](?=\s)|$)\s*", text, re.S):
        if not _fits(sentence[0], source, worked.last):
            break
        end = sentence.end()
    return text[:end].strip() or f"{worked.last}."
