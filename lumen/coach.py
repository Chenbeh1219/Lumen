"""The English coach: checks sentences, gives feedback on writing, explains words and makes quizzes.

A small local AI sometimes "corrects" things that were fine, or rewrites a whole sentence. So the
rules in _verified() check every correction, and only show the ones that really match the text.
"""
import asyncio
import difflib
import random
import re
from collections import Counter

from . import llm, lookup, prompts

_TEXT = {"type": "string"}
CORRECTION_FORM = {
    "type": "object",
    "properties": {
        "language": _TEXT,
        "corrected": _TEXT,
        "mistakes": {"type": "array", "maxItems": 6, "items": {
            "type": "object",
            "properties": {"wrong": _TEXT, "right": _TEXT, "why": _TEXT,
                           "kind": {"type": "string", "enum": prompts.KINDS}},
            "required": ["wrong", "right", "why", "kind"]}},
    },
    "required": ["language", "corrected", "mistakes"],
}
FEEDBACK_FORM = {
    "type": "object",
    "properties": {
        "good": {"type": "array", "items": _TEXT, "maxItems": 2},
        "improve": {"type": "array", "maxItems": 3, "items": {
            "type": "object", "properties": {"what": _TEXT, "how": _TEXT}, "required": ["what", "how"]}},
        "answers_task": _TEXT,
    },
    "required": ["good", "improve", "answers_task"],
}
WORD_FORM = {
    "type": "object",
    "properties": {"real": {"type": "boolean"}, "meaning": _TEXT, "example": _TEXT,
                   "part": {"type": "string", "enum": ["noun", "verb", "adjective", "adverb", "phrase", "other"]}},
    "required": ["real", "meaning", "example", "part"],
}


NUMBERS = {word: str(number) for number, word in enumerate(
    "zero one two three four five six seven eight nine ten eleven twelve thirteen fourteen fifteen sixteen seventeen eighteen nineteen twenty".split())}


def _words(text):
    """Words only, so capital letters, punctuation and "3" instead of "three" never count as a mistake."""
    text = text.lower().replace("’", "'").replace("‘", "'")
    return [NUMBERS.get(word.strip("'"), word.strip("'")) for word in re.findall(r"[^\W_]+(?:'[^\W_]+)*", text)]


def _bare(words):
    """i'm and im are the same word in a chat."""
    return [word.replace("'", "") for word in words]


def changes(before, after):
    """Split a correction into parts: same, removed and added. Used to show the red and green words.
    A new capital letter or full stop is applied, but not marked as a mistake."""
    pattern = r"\s+|[^\W_]+(?:['’][^\W_]+)*|."
    old, new = re.findall(pattern, before), re.findall(pattern, after)
    parts = []
    plain = [[NUMBERS.get(token.lower(), token.lower()) for token in tokens] for tokens in (old, new)]
    compare = difflib.SequenceMatcher(None, *plain, autojunk=False)
    for tag, a, b, c, d in compare.get_opcodes():
        gone, came = "".join(old[a:b]), "".join(new[c:d])
        if tag == "equal" or not re.search(r"\w", gone + came):
            parts.append(["same", came])
        else:
            parts += [part for part in (["removed", gone], ["added", came]) if part[1]]
    return [part for part in parts if part[1]]


def contains(text, part):
    """Are these words in the text, in the same order?"""
    return f" {' '.join(_words(part))} " in f" {' '.join(_words(text))} "


def _real_change(wrong, right, before, after):
    """The words of a mistake, or None if it is not one. A real mistake brings the message closer to the corrected one when
    "right" takes the place of "wrong". Sometimes the AI names only the word next to a missing one, so that is tried too."""
    text, goal = " ".join(before), " ".join(after)
    if not wrong:
        return (wrong, right) if f" {goal} ".count(f" {right} ") > f" {text} ".count(f" {right} ") else None

    def close(words):
        return difflib.SequenceMatcher(None, words.split(), after, autojunk=False).ratio()
    places = [match.span(1) for match in re.finditer(rf"(?<!\S)(?=({re.escape(wrong)})(?!\S))", text)]
    for better in dict.fromkeys((right, f"{wrong} {right}", f"{right} {wrong}")):
        if better.strip() != wrong and any(close(text[:start] + better + text[end:]) > close(text) for start, end in places):
            return wrong, better.strip()
    return None


PREPOSITIONS = set("in on at to for from with by about of into onto over under during since until between among through against".split())


def _kind(wrong, right, named):
    """The kind of a mistake. The AI often names the wrong one, but in many cases the words show it. The Quiz page uses this."""
    before, after = wrong.split(), right.split()
    gone, came = list((Counter(before) - Counter(after)).elements()), list((Counter(after) - Counter(before)).elements())
    changed = {*gone, *came}
    if not changed:
        return "word order"
    if changed <= {"a", "an", "the"}:
        return "a / an / the"
    if changed <= PREPOSITIONS:
        return "preposition"
    if len(gone) == len(came) == 1 and named not in ("verb form", "verb tense"):
        short, long = sorted((*gone, *came), key=len)
        if long in (f"{short}s", f"{short}es", f"{short[:-1]}ies"):
            return "singular / plural"
    moved = [word for word in before if word in after] != [word for word in after if word in before]
    return "other" if named == "word order" and not moved else named


# Words that a real correction often takes away: "He told to me", "I very like it", "We must to go", "do a party"
LIGHT = set("""a an the i me my you your he him his she her it its we us our they them their this that these those to of in on at for from with by about
    into as than and or but so if because although though since until while during according be am is are was were been being have has had having
    do does did doing done can could will would shall should may might must not no very really quite too also just more most much many lot lots some any
    all each every other another such there here then now back again up down out off over make makes made making take takes took get gets got give gives
    gave go goes went come came put say says said tell tells told what which who whom how when where why
    dont doesnt didnt isnt arent wasnt werent cant couldnt wont wouldnt shouldnt mustnt havent hasnt hadnt im ive id ill youre hes shes theyre theres""".split())


def _only_drops_words(before, after):
    """Does the AI only leave something out, such as "of course" in "It depends of course on you"? That corrects nothing."""
    before, after = _bare(before), _bare(after)
    parts = difflib.SequenceMatcher(None, before, after, autojunk=False).get_opcodes()
    return all(set(before[a:b]) - LIGHT and not set(after[c:d]) - LIGHT for tag, a, b, c, d in parts if tag != "equal")


def _verified(message, reply, formal=False, rules=""):
    """Keep only what is really a correction. Returns None when there is nothing to show."""
    corrected = reply["corrected"].strip()
    before, after = _words(message), _words(corrected)
    if not corrected or not after:
        return None
    language = reply["language"].strip().lower()
    if language not in ("english", "en", ""):
        # Not English: show how to say it in English, unless the AI only copied it
        if _bare(before) == _bare(after) or not re.search(r"[a-z]", corrected, re.I):
            return None
        return {"translation": True, "corrected": corrected, "parts": [], "mistakes": [],
                "language": reply["language"].strip().capitalize()}
    if _bare(before) == _bare(after) and not (formal and corrected != message.strip()):
        return None
    # A real correction stays close to the learner's words. If it does not, the AI answered the
    # message or wrote a new one instead.
    same_words = difflib.SequenceMatcher(None, before, after, autojunk=False).ratio()
    same_letters = difflib.SequenceMatcher(None, " ".join(before), " ".join(after), autojunk=False).ratio()
    if same_words < 0.5 and same_letters < 0.65:
        return None
    if not rules and _bare(before) != _bare(after) and _only_drops_words(before, after):
        return None
    mistakes = []
    for item in reply["mistakes"]:
        wrong, right = " ".join(_words(item["wrong"])), " ".join(_words(item["right"]))
        change = _real_change(wrong, right, before, after)
        if change and item["why"].strip():
            same = change == (wrong, right)
            mistakes.append({"wrong": item["wrong"].strip(), "right": item["right"].strip() if same else change[1],
                             "why": item["why"].strip(), "kind": _kind(*change, item["kind"])})
    return {"translation": False, "corrected": corrected, "parts": changes(message, corrected), "mistakes": mistakes}


def worth_checking(message):
    """One or two words, links and symbols are not sentences."""
    text = re.sub(r"https?://\S+", "", message)
    return len(_words(text)) >= 3 or bool(re.search(r"[\u4e00-\u9fff]{2,}", text))


async def check(message, formal=False):
    """Find the mistakes in one message. "formal" also fixes capital letters and punctuation."""
    if not worth_checking(message):
        return None
    system = prompts.CORRECT + (prompts.CORRECT_FORMAL if formal else "")
    facts = lookup.wrong_forms(message)               # exact facts come first, and replace the general note about the same word
    others = re.sub(rf"\b(?:{'|'.join(facts)})\b", "x", message, flags=re.I) if facts else message
    rules = "\n\n".join([*facts.values(), *(note.text for note in lookup.typical_mistakes(others))][:3])
    hint = prompts.CORRECT_HINT.format(rules=rules) if rules else ""
    reply = await llm.ask_json(
        [{"role": "system", "content": system}, {"role": "user", "content": f"{hint}Message to check:\n{message}"}],
        CORRECTION_FORM, max_tokens=250 + len(message) // 2)
    return _verified(message, reply, formal, rules)


# ---- writing ----

def split_text(text, size=350):
    """Split an essay into small pieces of whole sentences. The AI checks short pieces more carefully."""
    pieces = []
    for paragraph in re.split(r"(\n+)", text):
        if not paragraph.strip():
            pieces.append(paragraph)
            continue
        piece = ""
        for sentence in re.findall(r".+?(?:[.!?]+[\"'”’)]*(?=\s)\s+|$)", paragraph, re.S):
            if piece and len(piece) + len(sentence) > size:
                pieces.append(piece)
                piece = ""
            piece += sentence
        if piece:
            pieces.append(piece)
    return pieces


async def check_writing(text, kind, task, level):
    """Yield the corrected text piece by piece, then the feedback."""
    pieces, corrected = split_text(text), ""
    total = sum(bool(piece.strip()) for piece in pieces)
    done = 0
    for piece in pieces:
        if not piece.strip():
            yield {"type": "piece", "parts": [["same", piece]], "mistakes": []}
            corrected += piece
            continue
        body, tail = piece.rstrip(), piece[len(piece.rstrip()):]
        found = await check(body, formal=True)
        done += 1
        parts = found["parts"] if found and not found["translation"] else [["same", body]]
        corrected += "".join(words for kind_, words in parts if kind_ != "removed") + tail
        yield {"type": "piece", "parts": parts + ([["same", tail]] if tail else []),
               "mistakes": found["mistakes"] if found else [], "done": done, "total": total}
    task_rule = ("one or two sentences: does the text fully answer the task above? What is missing?" if task
                 else 'write "" because no task was given')
    words, fewest = len(text.split()), prompts.FEWEST_WORDS.get(kind, 0)
    short = words < fewest
    prompt = prompts.WRITING.format(level=prompts.LEVELS[level], kind=prompts.WRITING_KINDS[kind], task_rule=task_rule,
                                    task=f"\n\nThe task was:\n{task}" if task else "",
                                    length=prompts.TOO_SHORT.format(words=words, fewest=fewest) if short else "")
    # The AI gets the corrected text. Then it can only talk about the ideas and the structure
    feedback = await llm.ask_json([{"role": "system", "content": prompt}, {"role": "user", "content": corrected}],
                                  FEEDBACK_FORM, max_tokens=600)
    improve = feedback["improve"]
    if short:                                       # the app counts better than the AI, but the AI knows what to add
        about_length = [item for item in improve if re.search(rf"\b(?:too short|length|{fewest})\b", item["what"], re.I)]
        how = about_length[0]["how"] if about_length else "Add another main paragraph, with one clear idea, a reason and an example."
        improve = [{"what": f"Your text is too short: {words} words. This exam task needs at least {fewest}.", "how": how}]
        improve += [item for item in feedback["improve"] if item not in about_length]
    yield {"type": "feedback", "good": feedback["good"], "improve": improve,
           "answers_task": feedback["answers_task"] if task else "", "words": words}


# ---- words ----

async def explain_word(word, level, online):
    """A simple meaning, based on a real dictionary entry when one can be found."""
    entry = await lookup.define(word, online)
    notes = ""
    if entry:
        lines = [f"- ({item['part']}) {item['meaning']}" + (f" Example: {item['example']}" if item["example"] else "")
                 for item in entry["meanings"]]
        notes = "Dictionary entry to base your answer on:\n" + "\n".join(lines) + "\n"
    try:
        simple = await llm.ask_json(
            [{"role": "user", "content": prompts.WORD.format(word=word, level=prompts.LEVELS[level], notes=notes)}],
            WORD_FORM, max_tokens=200)
    except llm.AIError:
        if not entry:
            raise
        first = entry["meanings"][0]              # the dictionary alone is still useful
        simple = {"real": True, "meaning": first["meaning"], "example": first["example"], "part": first["part"]}
    if not entry and not simple["real"]:
        return None
    return {"word": entry["word"] if entry else word.strip(), "meaning": simple["meaning"].strip(),
            "example": simple["example"].strip(), "part": simple["part"], "sound": entry["sound"] if entry else "",
            "source": "dictionary" if entry else "ai"}


# Wrong answers for the quiz, used until the user has saved enough words
SPARE_MEANINGS = [
    "a small amount of money you pay to travel", "to look for something carefully", "very tired after hard work",
    "a plan for spending money", "to say that you are sorry", "happening every year", "a person who lives next to you",
    "to make something bigger", "feeling worried about the future", "a mistake in the way something was made",
]


def make_question(word, all_words, rng=random):
    """A quiz question made from the user's own words. The app knows the right answer, so the AI is not needed."""
    gap = re.compile(rf"\b{re.escape(word['word'])}\b", re.I)
    if gap.search(word["example"]) and (word["level"] >= 2 or rng.random() < 0.5):
        return {"id": word["id"], "type": "gap", "question": gap.sub("_____", word["example"]),
                "hint": word["meaning"], "answer": word["word"]}
    others = [item["meaning"] for item in all_words if item["id"] != word["id"] and item["meaning"] != word["meaning"]]
    rng.shuffle(others)
    choices = (others + rng.sample(SPARE_MEANINGS, 3))[:3] + [word["meaning"]]
    rng.shuffle(choices)
    return {"id": word["id"], "type": "choice", "question": word["word"], "sound": word["sound"],
            "choices": choices, "answer": word["meaning"]}


async def check_quietly(message):
    """Corrections are extra help. If they fail, the chat itself must still work.
    Returns (was the message checked, correction or None)."""
    if not worth_checking(message):
        return False, None
    try:
        return True, await asyncio.wait_for(check(message), timeout=60)
    except (llm.AIError, TimeoutError, KeyError):
        return False, None
