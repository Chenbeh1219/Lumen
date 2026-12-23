"""Lumen's answering logic: exact tools first, then Gemini, then Wikipedia."""
import ast
import json
import operator
import os
import re
import urllib.parse
import urllib.request
from datetime import datetime
from pathlib import Path

try:  # optional: load GEMINI_API_KEY from Api.env next to this file
    from dotenv import load_dotenv
    load_dotenv(Path(__file__).with_name("Api.env"))
except ImportError:
    pass

MODEL_NAME = os.getenv("GEMINI_MODEL", "gemini-3.5-flash-lite")
RULES = ("You are Lumen, a careful assistant. Reply in the user's language, in clear simple words. "
         "Work out what the user really means, and help with grammar, vocabulary and translation. "
         "Check facts with search when you have it. If you are not sure, say so. Never invent facts.")
OPS = {ast.Add: operator.add, ast.Sub: operator.sub, ast.Mult: operator.mul,
       ast.Div: operator.truediv, ast.FloorDiv: operator.floordiv, ast.Mod: operator.mod,
       ast.Pow: operator.pow, ast.USub: operator.neg, ast.UAdd: operator.pos}
TIME_QUESTION = re.compile(
    r"^(what('s| is)? )?(the )?(current )?(time|date|today'?s date)( is it)?( now| today)?$|"
    r"^what day is (it|today)$|^(现在几点|今天几号|今天星期几)(了)?$|^(pukul berapa sekarang|hari apa hari ini)$")
FOLLOW_UP = r"\b(it|its|he|she|they|them)\b|^(tell me )?more$|^[它他她]"
UNSURE = {"en": "I'm not sure this answers your question. The closest article says:\n",
          "zh": "我不确定这能回答你的问题。最接近的条目是：\n",
          "ms": "Saya tidak pasti ini menjawab soalan anda. Artikel paling hampir:\n"}
GREETINGS = {"en": "Hello! Ask me a question, or say “open YouTube”.",
             "zh": "你好！可以问我问题，或说“打开 YouTube”。",
             "ms": "Hai! Tanya saya soalan, atau taip “buka YouTube”."}


def reply(answer, sources=()):
    return {"answer": answer, "sources": list(sources)}


def has_gemini():
    return bool(os.getenv("GEMINI_API_KEY") or os.getenv("GOOGLE_API_KEY"))


def get_json(url):
    request = urllib.request.Request(url, headers={"User-Agent": "LumenChat/2.0 (educational project)"})
    with urllib.request.urlopen(request, timeout=8) as response:
        return json.load(response)


def language(text):
    if re.search(r"[\u4e00-\u9fff]", text):
        return "zh"
    if re.search(r"\b(apa|siapa|bila|bagaimana|kenapa|mengapa|maksud|ialah|adalah)\b", text.lower()):
        return "ms"
    return "en"


def _evaluate(node):
    if isinstance(node, ast.Constant) and type(node.value) in (int, float):
        return node.value
    if isinstance(node, ast.UnaryOp):
        return OPS[type(node.op)](_evaluate(node.operand))
    if isinstance(node, ast.BinOp):
        a, b = _evaluate(node.left), _evaluate(node.right)
        if isinstance(node.op, ast.Pow) and (abs(a) > 1e6 or abs(b) > 100):
            raise ValueError("number too large")
        return OPS[type(node.op)](a, b)
    raise ValueError("not arithmetic")


def calculate(text):
    expr = text.lower().strip().rstrip("?？=。. ")
    expr = re.sub(r"^(what is|what's|calculate|compute|berapa|计算)\s*|\s*(等于多少|是多少|等于几)$", "", expr)
    for word, symbol in (("plus", "+"), ("minus", "-"), ("times", "*"), ("divided by", "/"),
                         ("×", "*"), ("÷", "/"), ("^", "**")):
        expr = expr.replace(word, symbol)
    expr = re.sub(r"(?<=\d)\s*x\s*(?=\d)", "*", expr)
    expr = re.sub(r"(?<=\d),(?=\d{3})", "", expr).strip()
    if not (re.fullmatch(r"[\d\s.+\-*/%()]+", expr) and re.search(r"\d\s*\)*\s*[+\-*/%]", expr)):
        return None
    try:
        result = _evaluate(ast.parse(expr, mode="eval").body)
    except ZeroDivisionError:
        return "You can't divide by zero."
    except (SyntaxError, ValueError, KeyError, OverflowError):
        return None
    return f"{expr} = {result:.12g}" if isinstance(result, float) else f"{expr} = {result}"


def topic(question):
    """Keep the subject of a question, so search is not confused by filler words."""
    text = question.strip().rstrip("?？.!。 ")
    text = re.sub(r"^(please\s+|can you\s+)*(tell me (more )?about|what is|what are|what's|who is|who was|"
                  r"who are|define|explain|meaning of|apa itu|siapa|apa maksud|请问|什么是|请解释|解释一下)\s*",
                  "", text, flags=re.I)
    text = re.sub(r"(是什么意思|是什么|是谁|什么意思)$", "", text)
    return re.sub(r"^(a|an|the)\s+", "", text, flags=re.I).strip() or question


def define(question):
    match = re.match(r"^(?:define|meaning of|what does)\s+([a-z-]+)(?:\s+mean)?\??$", question.strip(), re.I)
    if not match:
        return None
    word = match.group(1).lower()
    url = f"https://api.dictionaryapi.dev/api/v2/entries/en/{word}"
    try:
        meanings = get_json(url)[0]["meanings"][:3]
        lines = [f"({m['partOfSpeech']}) {m['definitions'][0]['definition']}" for m in meanings]
    except (OSError, ValueError, LookupError):
        return None
    return reply(word + "\n" + "\n".join(lines), [{"title": "Free Dictionary API", "url": url}])


def wikipedia(query, lang):
    params = {"action": "query", "generator": "search", "gsrsearch": query, "gsrlimit": 5,
              "prop": "extracts|info", "inprop": "url", "exintro": 1, "explaintext": 1,
              "exsentences": 3, "exlimit": "max", "format": "json", "formatversion": 2}
    if lang == "zh":
        params["variant"] = "zh-cn"
    url = f"https://{lang}.wikipedia.org/w/api.php?{urllib.parse.urlencode(params)}"
    pages = get_json(url).get("query", {}).get("pages", [])
    pages.sort(key=lambda p: (p["title"].lower() != query.lower(), p["index"]))
    return [p for p in pages if p.get("extract")]


def ask_gemini(question, history):
    from google import genai
    from google.genai import types
    turns = history + [{"role": "user", "text": question}]
    contents = [types.Content(role="model" if t["role"] == "assistant" else "user",
                              parts=[types.Part(text=t["text"])]) for t in turns]
    client = genai.Client()
    system = f"{RULES} Today is {datetime.now():%d %B %Y}."
    note = ""
    try:
        config = types.GenerateContentConfig(
            system_instruction=system, tools=[types.Tool(google_search=types.GoogleSearch())])
        response = client.models.generate_content(model=MODEL_NAME, contents=contents, config=config)
    except Exception as error:
        print(f"Gemini search failed: {error}")
        config = types.GenerateContentConfig(system_instruction=system)
        response = client.models.generate_content(model=MODEL_NAME, contents=contents, config=config)
        note = "(Not checked against the web.)\n"
    if not response.text:
        raise RuntimeError("empty reply")
    meta = response.candidates[0].grounding_metadata
    chunks = (meta and meta.grounding_chunks) or []
    sources = [{"title": c.web.title, "url": c.web.uri} for c in chunks if c.web][:3]
    return reply(note + response.text, sources)


def lookup(question, history, low, note):
    """Fallback without Gemini: dictionary, then Wikipedia."""
    found = define(question)
    if found:
        found["answer"] = note + found["answer"]
        return found
    lang = language(question)
    query = topic(question)
    subjects = [t["text"] for t in history
                if t["role"] == "user" and not re.search(FOLLOW_UP, t["text"].lower())]
    if subjects and re.search(FOLLOW_UP, low):
        subject = topic(subjects[-1])
        query = subject if re.fullmatch(r"(tell me )?more", low) else re.sub(
            FOLLOW_UP, lambda _: subject, query, flags=re.I)
    try:
        pages = wikipedia(query, lang)
    except (OSError, ValueError):
        return reply(note + "I couldn't reach Wikipedia. Check your internet connection.")
    if not pages:
        return reply(note + "I don't have a reliable answer for that. Try again with just the main topic.")
    best = pages[0]
    warning = "" if best["title"].lower() == query.lower() else UNSURE[lang]
    return reply(note + warning + best["extract"].strip(),
                 [{"title": p["title"], "url": p["fullurl"]} for p in pages[:3]])


def answer(question, history, online=True):
    low = question.lower().strip().rstrip("?？!！.。 ")
    if re.fullmatch(r"hi|hello|hey|good (morning|afternoon|evening)|你好|您好|hai|helo", low):
        return reply(GREETINGS["zh" if "好" in low else "ms" if low in ("hai", "helo") else "en"])
    if TIME_QUESTION.match(low):
        return reply(datetime.now().strftime("%A, %d %B %Y, %H:%M") + " (this computer's clock)")
    result = calculate(question)
    if result:
        return reply(result)
    if not online:
        return reply("Online answers are off. Turn them on for questions that need facts.")
    note = ""
    if has_gemini():
        try:
            return ask_gemini(question, history)
        except Exception as error:
            print(f"Gemini failed: {type(error).__name__}: {error}")
            note = "(Gemini isn't available now, so this is a basic lookup.)\n"
    return lookup(question, history, low, note)
