"""Exact answers for the time, the date and simple maths. No AI, so no mistakes."""
import ast
import operator
import re
from datetime import datetime

OPERATIONS = {
    ast.Add: operator.add, ast.Sub: operator.sub, ast.Mult: operator.mul, ast.Div: operator.truediv,
    ast.FloorDiv: operator.floordiv, ast.Mod: operator.mod, ast.Pow: operator.pow,
    ast.USub: operator.neg, ast.UAdd: operator.pos,
}
START = r"^(?:please |hey |lumen,? |can you |could you |tell me |do you know )*"
TIME = re.compile(START + r"(?:what(?:'s| is)? )?(?:the )?(?:current )?time(?: is it)?(?: right)?(?: now)?$|"
                  + START + r"what time is it(?: right)?(?: now)?$|^现在几点了?$|^pukul berapa sekarang$")
DATE = re.compile(START + r"(?:what(?:'s| is)? )?(?:the )?(?:current |today'?s )?(?:date|day)(?: is it| is today)?(?: today| now)?$|"
                  + START + r"what (?:day|date) is (?:it|today)(?: today)?$|^今天(?:几号|星期几)$|^hari apa hari ini$")
WORDS = (("multiplied by", "*"), ("divided by", "/"), ("to the power of", "**"), ("plus", "+"),
         ("minus", "-"), ("times", "*"), ("×", "*"), ("÷", "/"), ("−", "-"), ("^", "**"))


def _evaluate(node):
    if isinstance(node, ast.Constant) and type(node.value) in (int, float):
        return node.value
    if isinstance(node, ast.UnaryOp):
        return OPERATIONS[type(node.op)](_evaluate(node.operand))
    if isinstance(node, ast.BinOp):
        left, right = _evaluate(node.left), _evaluate(node.right)
        if isinstance(node.op, ast.Pow) and (abs(left) > 1e6 or abs(right) > 100):
            raise ValueError("too large")
        return OPERATIONS[type(node.op)](left, right)
    raise ValueError("not simple maths")


def _maths(text):
    asked = re.sub(START, "", text)
    asked = re.sub(r"^(?:what(?:'s| is)|calculate|compute|how much is|work out)\s+", "", asked).strip()
    sum_ = asked
    for word, sign in WORDS:
        sum_ = sum_.replace(word, sign)
    sum_ = re.sub(r"(\d+(?:\.\d+)?)\s*(?:%|percent)\s*of\s*", r"\1/100*", sum_)
    sum_ = re.sub(r"(?<=\d)\s*x\s*(?=\d)", "*", sum_)
    sum_ = re.sub(r"(?<=\d),(?=\d{3})", "", sum_)
    sum_ = re.sub(r"\s*=\s*$", "", sum_).strip()
    if not re.fullmatch(r"[\d\s.+\-*/%()]+", sum_) or not re.search(r"\d\s*\)*\s*[+\-*/%]+\s*\(*\s*-?[\d.]", sum_):
        return None
    if re.fullmatch(r"\d{1,4}[-/]\d{1,2}[-/]\d{1,4}", sum_.replace(" ", "")):
        return None                                     # that is a date, such as 22/12/2026
    try:
        result = _evaluate(ast.parse(sum_, mode="eval").body)
    except ZeroDivisionError:
        return "You can't divide by zero."
    except (SyntaxError, ValueError, KeyError, OverflowError, TypeError):
        return None
    if isinstance(result, complex):
        return None
    shown = f"{result:,.10g}" if isinstance(result, float) else f"{result:,}"
    return f"{asked.rstrip('= ')} = {shown}"


def answer(message, now=None):
    text = message.lower().strip().rstrip("?？!.。 ").replace("’", "'")
    now = now or datetime.now()
    if TIME.match(text):
        return f"It's {now:%I:%M %p}.".replace("It's 0", "It's ")
    if DATE.match(text):
        return f"Today is {now:%A}, {now.day} {now:%B %Y}."
    return _maths(text)
