"""How Lumen answers a message.

1. Exact tools: time, maths, and clear commands such as "open YouTube". No AI is needed for these.
2. Think: the AI works out what the user really wants, what is missing, and which kind of answer helps the most.
3. Act on that: chat, ask a question, open something, offer a web search, or answer with checked facts.
   Common English questions get a checked note word for word, because a small AI changes rules when it retells them.
   For a calculation the AI only writes the steps, and Python calculates them, because a small AI is bad at numbers.
4. Coach: check the English in the message and show corrections below the answer.

reply() yields small events, so the page can show each step as soon as it happens. in_detail() writes a long version of an answer.
"""
import asyncio
import json
import re
from contextlib import aclosing
from datetime import datetime, timedelta

from . import coach, llm, lookup, prompts, quicktools, quiz, steps

HISTORY_BYTES = 10_000       # how much of the chat the AI rereads each time. About 4 bytes are one token, also in Chinese
SUMMARISE_AFTER = 24         # messages before older ones are turned into short notes. Long messages are turned into notes earlier
KEEP_RECENT = 10
MOST_QUESTIONS = 2           # questions in a row before Lumen must help with what it knows
LONGEST = {"short": 450, "language": 600, "explain": 900, "write": 1000, "calculate": 500}      # tokens. This only stops an answer that never ends
# In a conversation: the longest reply, and how many words it needs before the first question that ends it
TALK_SIZE = {"short": (150, 4), "role": (250, 4), "auto": (400, 35), "long role": (500, 40), "detailed": (800, 100), "question": (800, 100)}

_TEXT = {"type": "string"}


def _fields(**fields):
    return {"type": "object", "properties": fields, "required": list(fields)}


def _form(action, **fields):
    return _fields(goal=_TEXT, missing=_TEXT, action={"type": "string", "enum": [action]}, **fields)


# The AI fills in one of these. Each action has only the fields it needs, which keeps the thinking step short.
PLAN_FORM = {"anyOf": [
    _form("chat"),
    _form("answer", topic=_TEXT, kind={"type": "string", "enum": ["short", "language", "calculate"]}),
    _form("answer", topic=_TEXT, kind={"type": "string", "enum": ["explain", "write"]}, points={"type": "array", "items": _TEXT, "maxItems": 5}),
    _form("ask", question=_TEXT, options={"type": "array", "items": _TEXT, "maxItems": 4}),
    _form("open", target=_TEXT),
    _form("current", search=_TEXT),
]}
RIGHT_FORM = _fields(correct=_TEXT)
_LINE = {"type": "string", "maxLength": 200}                # a small AI sometimes repeats itself and does not stop
STEPS_FORM = _fields(steps={"type": "array", "maxItems": 8, "items": {"anyOf": [
    _fields(what=_LINE, unit=_LINE, calculate=_LINE), _fields(what=_LINE, fact=_LINE)]}})
NEEDED_FORM = _fields(asked=_LINE, why=_LINE, needed={"type": "boolean"})
LONGEST_CALCULATION = timedelta(seconds=15)                 # nobody wants to wait longer. Then the answer says that it is not sure
EMPTY_PLAN = {"goal": "", "missing": "", "action": "answer", "topic": "", "kind": "explain", "points": [],
              "question": "", "options": [], "target": "", "search": ""}
FILLER = re.compile(
    r"^\s*(?:(?:great|good|excellent|interesting|nice) question[!.,]*|(?:sure|certainly|absolutely|definitely|of course)"
    r"(?: thing)?[!.,]+|i(?:'d| would) be (?:happy|glad) to help(?: you)?(?: with that)?[!.,]*|"
    r"(?:sure, )?here(?:'s| is) (?:the|your|a|an) (?:answer|explanation|response)[:.!]+)\s*", re.I)
ASKS_MEANING = re.compile(
    r"^(?:please |can you |could you |tell me )*(?:what(?:'s| is| does| do)?\s+(?:the\s+)?(?:meaning of\s+|word\s+|phrase\s+)?"
    r"[\"“'‘]?(?P<a>[a-z][a-z' -]{0,38}?)[\"”'’]?\s+means?|(?:what(?:'s| is) the )?meaning of\s+(?:the word\s+)?"
    r"[\"“'‘]?(?P<b>[a-z][a-z' -]{0,38}?)[\"”'’]?|define\s+[\"“'‘]?(?P<c>[a-z][a-z' -]{0,38}?)[\"”'’]?)\s*[?.!]*$", re.I)
COMPARES = re.compile(
    r"\bdifferences?\b[^.?!]*\bbetween\s+(?:the\s+)?(?:words?\s+)?[\"“'‘]?(?P<a>[a-z][a-z'-]+)[\"”'’]?\s+(?:and|or|vs)\s+"
    r"[\"“'‘]?(?P<b>[a-z][a-z'-]+)[\"”'’]?\s*[?.!]*$", re.I)
MORE_EXAMPLES = re.compile(
    r"^(?:(?:ok|okay|yes|please|thanks|and|can you|could you)[, ]+)*(?:(?:give|show|tell)(?: me)? |i (?:want|need) |write )?"
    r"(?:an?|one|two|three|some|a few|more|another|other|new|any|\s)*\s*(?:examples?|example sentences?)(?: (?:please|for me|of (?:it|this|that)))*\s*[.!?]*$", re.I)
NOT_CLEAR = re.compile(
    r"\b(?:don'?t|didn'?t|can'?t|cannot|not)\b.*\b(?:understand|get)\b|\bno understand\b|\bconfused\b|\b(?:not|isn'?t) (?:\w+ )?clear\b|\bunclear\b|"
    r"\bexplain\b.*\b(?:again|simpler|easier|another way)\b", re.I)
# "I still don't understand" has only words like these. "I don't understand my boss" is about something else
ONLY_NOT_CLEAR = set("""i i'm im am it it's its is isn't isnt this that these those them they you your the a an of between difference explanation
    answer rule sorry but hmm oh ok okay yes no not do don't dont did didn't didnt can can't cant cannot could would please still yet really quite just
    very so too well much completely totally at all again more one once in with for to and me my lumen understand get got confused clear unclear explain
    why what how mean means meaning simpler simple easier easy another other different way words word use used using when should""".split())
SAYS_NO = re.compile(r"(?:(?:sorry|hmm)[, ]+)?(?:no|nope|not really|not yet|not quite|still not)(?:[, ]+(?:sorry|it'?s not|it is not|it isn'?t|not really))?\s*[.!]*", re.I)
# Lumen's own pages: "open the dictionary", "show my words", "go to the Speak page". But "open Word" is Microsoft Word
OWN_PAGE = re.compile(
    r"^(?:(?:please|now|can you|could you|i want to|let me)[, ]+)*(?:open|show(?: me)?|see|go(?: back)? to|take me to)\s+(?:(?:the|my|your|lumen(?:['’]s)?|saved)\s+)*"
    r"(?:(?P<a>chat|speak(?:ing)?|writ(?:e|ing)|dictionary|cards?|words?|settings?)\s+page|(?P<b>dictionary|(?:word|flash)? ?cards|words? of the day|(?:daily|today['’]?s) words|"
    r"word list|vocabulary list|(?:(?<=my )|(?<=saved ))(?:words|vocabulary)))(?:\s+(?:please|now))?\s*[.!?]*$", re.I)
CARDS = re.compile(r"(?:(?:the|my) )?(?:words? of the day|(?:daily|today['’]?s) words|(?:word|flash) ?cards)[.!?]*", re.I)
PAGES = {"chat": "chat", "spea": "speak", "writ": "write", "dict": "dictionary", "word": "words", "voca": "words", "sett": "settings"}
# "Start today's quiz" opens the Quiz page. But "give me a quiz about animals" is for the chat
OWN_QUIZ = re.compile(
    r"^(?:(?:please|now|can you|could you|i want to|let me|let['’]?s)[, ]+)*(?:open|show(?: me)?|see|go(?: back)? to|take me to|start|play|do)\s+"
    r"(?:(?:the|my|your|lumen(?:['’]s)?|today['’]?s|daily|grammar)\s+)*quiz(?:\s+(?:page|please|now|today))*\s*[.!?]*$", re.I)
# In a free talk, a real question gets a long answer: "How can I ...?", "Tell me about ...". But not small talk such as "How are you?"
SMALL_TALK = re.compile(r"\b(?:how|what|where|who|when) (?:about|are|were|do|did|have|would|will|can) you\b(?! (?:think|know|recommend|suggest)\b)|\bwhat(?:['’]?s| is| are) (?:your|up)\b|\bcan you hear\b", re.I)
WANTS_TO_KNOW = re.compile(
    r"^(?:(?:and|but|so|ok|okay|well|hi|hello|lumen|yes|no|please|then)[, ]+)*(?:how|what|why|which|who|where|when)\b|\b(?:how|what|why|which|who|where|when)\b[^.!?]*\?|"
    r"\b(?:tell|teach|give) me\b|\b(?:explain|describe|recommend|suggest)\b|\b(?:tips?|advice)\b|\bhelp me\b|"
    r"\b(?:want|need|like) to (?:learn|know|understand|improve)\b|\bdo(?:n['’]?t| not) know (?:how|what|why|which|where)\b", re.I)
QUESTION_END = re.compile(r"\?[\"”'’)]*(?=\s)")
CHECKS_TEXT = re.compile(r"\b(?:check|correct|proofread|improve|feedback|review|score|grade|essay|ielts)", re.I)
QUOTED = re.compile(r"“[^”]+”|\"[^\"]+\"|(?<!\w)['‘](?=\w)[^\n]+?['’](?!\w)")
# "What does the second one mean?" is about something Lumen said. It is not a question about the words "second one".
NOT_A_WORD = re.compile(
    r"^(?:it|this|that|these|those|you|i|he|she|they|we|my|your|his|her|our|their)\b|"
    r"^(?:first|second|third|fourth|fifth|last|next|other|previous) (?:one|word|sentence|phrase|example|expression|question|answer|part|line|point)s?$|"
    r"^(?:word|sentence|phrase)$", re.I)
SAVES_WORD = re.compile(
    r"^(?:please |can you |could you )*(?:save|add|remember)\s+(?:(?:the\s+)?(?:word|phrase)\s+[\"“'‘]?(?P<a>[a-z][a-z' -]{0,38}?)[\"”'’]?"
    r"(?:\s+(?:to|in)\s+(?:my\s+)?[a-z ]+)?|[\"“'‘]?(?P<b>[a-z][a-z' -]{0,38}?)[\"”'’]?\s+(?:to|in)\s+(?:my\s+)?"
    r"(?:words?|word list|vocabulary))\s*[.!]*$", re.I)


def _found(pattern, message):
    match = pattern.match(message.strip())
    word = match and next(filter(None, match.groupdict().values()), None)
    return word if word and not NOT_A_WORD.match(word) else None


def _own_page(message):
    if OWN_QUIZ.match(message.strip()):
        return "quiz"
    if CARDS.fullmatch(message.strip()):
        return "cards"
    found = OWN_PAGE.match(message.strip())
    name = (found["a"] or found["b"]).lower() if found else ""
    return "cards" if re.search(r"card|\bday|daily|today", name) else PAGES[name[:4]] if name else None


def _wants_to_know(message):
    """Is this a real question, and not only small talk?"""
    return bool(WANTS_TO_KNOW.search(SMALL_TALK.sub("", message).strip()))


def _is_lost(message, last_reply="", note=None):
    """Does the user only say that they did not understand? The words that the last note explains can be in the message too."""
    if last_reply.endswith(prompts.CLEARER) and SAYS_NO.fullmatch(message.strip()):
        return True
    explained = {word for _, parts in note.fits for part in parts for form in part for word in form.split()} if note else set()
    words = re.findall(r"[^\W_]+(?:'[^\W_]+)*", message.lower().replace("’", "'"))
    return bool(NOT_CLEAR.search(message.replace("’", "'"))) and set(words) <= ONLY_NOT_CLEAR | explained


def _show(target):
    return {"kind": target.kind, "name": target.name, "detail": target.detail}


def _today(now=None):
    """The date and the time of day, so that Lumen does not say "good morning" in the evening."""
    now = now or datetime.now()
    part = "morning" if 5 <= now.hour < 12 else "afternoon" if 12 <= now.hour < 18 else "evening" if 18 <= now.hour < 23 else "night"
    return f"{now:%A, %d %B %Y}, and it is {part} now"


def _kind_of_english(level):
    """Without the name of the level, so that Lumen does not talk about "your B2 level"."""
    return prompts.LEVELS[level].split(": ", 1)[1]


def _no_filler(start):
    rest = FILLER.sub("", start).lstrip()
    return rest if rest == start.lstrip() else rest[:1].upper() + rest[1:]


async def _without_filler(pieces):
    """Drop openings such as "Great question!" and pass everything else on."""
    start, started = "", False
    async for piece in pieces:
        if started:
            yield piece
            continue
        start += piece
        if len(start) >= 60 or "\n" in start.strip():
            started = True
            yield _no_filler(start)
    if not started:
        yield _no_filler(start) or start.strip()


async def _until_question(pieces, words):
    """A reply in a conversation ends with a question. A small AI often asks two or three, so everything after the first one is left out."""
    text = ""
    async for piece in pieces:
        before, text = len(text), text + piece
        end = next((found.end() for found in QUESTION_END.finditer(text) if len(text[:found.end()].split()) >= words), None)
        if end:
            yield text[before:end]
            return
        yield piece


class Brain:
    def __init__(self, store, launcher, remember_choices):
        self.store = store
        self.launcher = launcher
        self.remember_choices = remember_choices      # gives each choice an ID the page can send back

    # ---- memory ----

    def _history(self, chat, before_id):
        """The recent conversation, notes about anything older, and how many questions Lumen has just asked in a row."""
        turns, size, asked = [], 0, 0
        messages = [m for m in self.store.messages(chat["id"], after=chat["summary_upto"]) if m["id"] < before_id]
        for message in reversed(messages):
            if message["role"] == "assistant":
                if not message["extra"].get("asked"):
                    break
                asked += 1
        for message in reversed(messages):
            text = message["text"]
            names = [choice["name"] for choice in message["extra"].get("choices", [])]
            if names:
                text += f" (Choices shown: {', '.join(names)})"
            size += len(text.encode())
            if turns and size > HISTORY_BYTES:
                break
            if turns and turns[-1]["role"] == message["role"]:
                turns[-1]["content"] = f"{text}\n{turns[-1]['content']}"
            else:
                turns.append({"role": message["role"], "content": text})
        turns.reverse()
        return turns, chat["summary"], asked

    async def tidy_memory(self, chat_id):
        """Turn the oldest messages of a long chat into short notes, so nothing important is lost."""
        chat = self.store.chat(chat_id)
        messages = self.store.messages(chat_id, after=chat["summary_upto"]) if chat else []
        sizes = [len(message["text"].encode()) for message in messages]
        if len(messages) <= SUMMARISE_AFTER and sum(sizes) <= HISTORY_BYTES:
            return
        keep = KEEP_RECENT
        while keep > 2 and sum(sizes[-keep:]) > HISTORY_BYTES * 0.6:        # so there is room again for some more messages
            keep -= 1
        old = messages[:-keep]
        earlier = f"\nNotes from before this part (keep what still matters):\n{chat['summary']}" if chat["summary"] else ""
        text = "\n".join(f"{'User' if m['role'] == 'user' else 'Lumen'}: {m['text'][:600]}" for m in old)
        try:
            notes = "".join([piece async for piece in llm.stream_text(
                [{"role": "system", "content": prompts.SUMMARY.format(earlier=earlier)},
                 {"role": "user", "content": text}], temperature=0.2, max_tokens=250)]).strip()
        except llm.AIError:
            return                                  # try again after the next message
        if notes:
            self.store.save_summary(chat_id, notes, old[-1]["id"])

    # ---- step 2: think ----

    @staticmethod
    def _talk(turns):
        """The last part of the chat as text. The newest message is almost complete, because the user may ask about "the fourth one"."""
        recent = turns[-8:]
        return "\n".join(f"{'User' if turn['role'] == 'user' else 'Lumen'}: {turn['content'][:500 if turn is not recent[-1] else 2000]}" for turn in recent)

    async def _plan(self, message, turns, summary, asked=0):
        talk = self._talk(turns)
        text = (f"Notes from earlier: {summary}\n\n" if summary else "") + \
               (f"Conversation so far:\n{talk}\n\n" if talk else "Nothing was said before this.\n\n") + \
               f"LAST message from the user:\n{message}"
        plan = await llm.ask_json([{"role": "system", "content": prompts.PLAN + (prompts.REPLYING if asked else "")},
                                   {"role": "user", "content": text}], PLAN_FORM, max_tokens=400)
        plan = EMPTY_PLAN | {name: value.strip() if isinstance(value, str) else value for name, value in plan.items()}
        if plan["action"] == "ask":
            question = plan["question"] or "Could you tell me a little more, so I don't have to guess?"
            repeated = asked and question.lower() in turns[-1]["content"].lower()
            if asked >= MOST_QUESTIONS or repeated:
                plan.update(action="answer", unsure=True)       # help now, and say what is still unknown
            plan["question"] = question
        if plan["action"] == "open" and not plan["target"]:
            plan.update(action="ask", question="What would you like me to open?", options=[])
        return plan

    # ---- step 3: act ----

    async def reply(self, chat, message_id, message, topic=""):
        """Answer one message. Yields events; the last "answer" event holds the full text."""
        settings = self.store.settings()
        speaking = chat["mode"] == "speak"

        exact = quicktools.answer(message)
        if exact:
            yield {"type": "answer", "text": exact}
            return
        page = _own_page(message)
        if page:
            yield {"type": "answer", "text": f"Here is the {page.title()} page.", "page": page, "go": True}
            return
        about_quiz = None if speaking else quiz.answer_in_chat(message, self.store)
        if about_quiz:
            yield {"type": "answer", "text": about_quiz, "page": "quiz"}
            return
        result = self.launcher.command(message)
        if result:
            yield self._opened(result)
            return
        word = None if speaking else _found(SAVES_WORD, message)
        if word:
            yield await self._save_word(word, settings)
            return

        async for event in self._answer(chat, message_id, message, topic, settings):
            yield event

        if settings["corrections"]:
            yield {"type": "checking"}
            # In "Is 'I am agree' correct?", the words in quotes are a question, not a mistake of the user
            own_words = QUOTED.sub("“…”", message) if lookup.ASKS_IF_RIGHT.search(message.lower()) else message
            checked, correction = await coach.check_quietly(own_words)
            yield {"type": "correction", "message_id": message_id, "checked": checked, "correction": correction}

    async def in_detail(self, chat, message_id, message, topic=""):
        """The long version of an answer that the user has already got. "more" in an answer says that there is one."""
        async for event in self._answer(chat, message_id, message, topic, self.store.settings() | {"answer_length": "detailed"}, again=True):
            yield event

    async def _answer(self, chat, message_id, message, topic, settings, again=False):
        turns, summary, asked = self._history(chat, message_id)
        if chat["mode"] != "speak":
            async for event in self._think_and_answer(message, turns, summary, asked, settings, again):
                yield event
            return
        length = settings["answer_length"]
        note = lookup.whole_answer(message)
        if note:
            yield {"type": "answer", "text": self._note(note, length), "checked": True, "more": length != "detailed"}
            return
        kind = length
        if length != "short":
            kind = {"auto": "role", "detailed": "long role"}[length] if topic else "question" if _wants_to_know(message) else length
        system = prompts.SPEAK.format(topic=topic, how=prompts.TALK[kind], level=_kind_of_english(settings["level"]))
        if summary:
            system += f"\n\nNotes from earlier in this talk: {summary}"
        async for event in self._chat(system, turns, message, kind, more=length != "detailed" and kind != "question"):
            yield event

    async def _think_and_answer(self, message, turns, summary, asked, settings, again=False):
        length = settings["answer_length"]
        more = length != "detailed"
        form = lookup.word_form(message)
        if form:
            yield {"type": "answer", **form}
            return
        last_reply = turns[-1]["content"] if turns and turns[-1]["role"] == "assistant" else ""
        note = lookup.whole_answer(message)
        if note and note.text not in last_reply:
            yield {"type": "answer", "text": self._note(note, length), "checked": True, "more": more}
            return
        note = lookup.note_in(last_reply)
        if note:                                          # first show everything about it that is checked
            shown = "\n".join(turn["content"] for turn in turns if turn["role"] == "assistant")
            if MORE_EXAMPLES.match(message.strip()) and note.examples not in shown:
                yield {"type": "answer", "text": note.examples, "checked": True}
                return
            easier = next((part for part in (note.easy, note.examples) if part and part not in shown), None)
            if easier and _is_lost(message, last_reply, note):
                yield {"type": "answer", "text": f"{easier}\n\n{prompts.CLEARER}", "checked": True}
                return

        rule = lookup.rule_for(message) if len(message) <= 200 else None
        if rule:
            yield await self._is_it_right(message, message, rule, length)
            return
        word = _found(ASKS_MEANING, message)
        if word:
            plan = EMPTY_PLAN | {"goal": f"Understand what “{word}” means and how to use it.", "kind": "short"}
        else:
            plan = await self._plan(message, turns, summary, asked)
        if again and plan["action"] not in ("answer", "chat"):          # this message got an answer before, so it gets one now too
            plan.update(action="answer", kind="explain")
        lost = bool(last_reply) and _is_lost(message, last_reply, note)
        if lost:
            plan["kind"] = "short"                        # a long text would only be more to understand
        calculates = plan["action"] == "answer" and plan["kind"] == "calculate"
        yield {"type": "goal", "text": "" if plan["action"] == "chat" else plan["goal"], "next": "Calculating" if calculates else "Writing"}

        if plan["action"] == "ask":
            options = list(dict.fromkeys(option.strip() for option in plan["options"] if 0 < len(option.strip()) <= 45))
            question, page = plan["question"], ""
            if re.search(r"\b(?:paste|upload|attach)", " ".join((question, *options)), re.I):      # a text is missing, so buttons can't help
                question, options = question if "paste" in question.lower() else "Can you paste your text here?", []
                if CHECKS_TEXT.search(f"{message} {plan['goal']}"):
                    question, page = f"{question} For a long text, the Write page is better: it checks every sentence and gives you tips.", "write"
            yield {"type": "answer", "text": question, "options": options if len(options) > 1 else [], "asked": True, "page": page}
            return
        if plan["action"] == "open":
            page = _own_page(f"open {plan['target']}")
            yield ({"type": "answer", "text": f"Here is the {page.title()} page.", "page": page, "go": True} if page else
                   self._opened(self.launcher.open_by_name(plan["target"], f"{last_reply} {message}")))
            return
        if plan["action"] == "current":
            search = self.launcher.search_target("Google", plan["search"] or message)
            yield {"type": "answer", "text": "I can't see live information, so I would only be guessing. "
                                             "I can open a search for you.",
                   "choices": self.remember_choices([search])}
            return

        about = {"today": _today(), "goal": plan["goal"], "level": _kind_of_english(settings["level"])}
        earlier = f"\nNotes from earlier in this chat: {summary}" if summary else ""
        if plan["action"] == "chat":
            async for event in self._chat(prompts.CHAT.format(how=prompts.TALK[length], **about) + earlier, turns, message, length, more):
                yield event
            return
        question = plan["goal"] if len(message) > 200 else f"{message} {plan['goal']}"
        rule = None if word else lookup.rule_for(question)
        if rule:                                          # "Is that correct?" is about something said before
            before = next((turn["content"] for turn in reversed(turns) if turn["role"] == "user"), "")
            yield await self._is_it_right(message, f"{before}\n{message}", rule, length)
            return
        notes, sources = await self._checked_facts(message, question, plan, word, settings["online_facts"])
        if plan.get("unsure"):
            notes += prompts.STILL_MISSING.format(missing=plan["missing"])
        if lost:
            notes += prompts.EXPLAIN_AGAIN
        worked = await self._work_out(message, plan["goal"], turns) if calculates else None
        if worked:
            system = prompts.CALCULATE.format(steps=worked.results, how=prompts.LENGTHS[length]["calculate"], **about)
        else:
            system = prompts.ANSWER.format(notes=notes, how=self._how(plan, length, lost), **about)
        # A low temperature keeps the AI close to the facts
        careful = notes or worked or plan["kind"] == "language"
        async for event in self._write(system + earlier, turns, message, max_tokens=LONGEST[plan["kind"]] * (2 if length == "detailed" else 1),
                                       temperature=0 if careful else 0.3, more=more and not lost):
            if event["type"] == "answer":
                event |= {"sources": sources, "word": word or ""}
                if worked:
                    event["text"] = steps.checked(event["text"], steps.clearer(f"{self._talk(turns[-4:])}\n{message}"), worked)
                    if length != "short" or not worked.sure:
                        event["text"] += f"\n\n{prompts.SHOWN_STEPS}\n{worked.shown}"
                    if not worked.sure:
                        event["text"] += f"\n\n{prompts.NOT_SURE}"
                elif calculates:
                    event["text"] += f"\n\n{prompts.NOT_CHECKED}"
            yield event

    @staticmethod
    def _how(plan, length, lost):
        """The instructions for this kind of answer, in the length that the user chose."""
        kind = plan["kind"]
        if kind == "calculate":
            return prompts.CALCULATE_ALONE
        if length == "detailed" and kind == "short" and not lost:
            kind = "explain"
        if kind == "short" or kind in ("language", "explain") and length == "short":
            return prompts.SHORT
        if kind == "language":
            words, items = prompts.LENGTHS[length]["language"]
            return prompts.LANGUAGE.format(words=words, items=items)
        points = "; ".join(point.strip().rstrip(".") for point in plan["points"] if point.strip())
        points = prompts.POINTS.format(points=points) if points else ""
        if kind == "write":
            return prompts.WRITE.format(words=prompts.LENGTHS[length]["write"], points=points)
        words, items = prompts.LENGTHS[length]["explain"]
        return prompts.EXPLAIN.format(words=words, items=items, points=points)

    async def _work_out(self, message, goal, turns):
        """The exact results for a question with numbers, times or dates, or None if the AI did not manage to write the steps.

        A small AI sometimes finds the right way and sometimes not. So it works everything out twice, and the results have to agree."""
        now, talk, message = datetime.now(), steps.clearer(self._talk(turns[-4:])), steps.clearer(message)
        rules = {"role": "system", "content": prompts.STEPS.format(today=f"{now:%A, %Y-%m-%d}", time=f"{now:%H:%M}")}
        question = (f"Conversation so far:\n{talk}\n\n" if talk else "") + f"The question:\n{message}"
        wanted = f"{question}\n\nWhat the user wants: {goal}"
        found, weak, reasons, start, again = [], [], {}, 0, []          # weak: results without a number that matters. again: what is wrong with the last steps
        for number in range(7):
            if number > 2 and datetime.now() - now > LONGEST_CALCULATION:
                break
            # Every second time without the goal, because the goal can be wrong too. Later tries are less strict, so the AI can find another way
            written = await llm.ask_json([rules, {"role": "user", "content": question if start % 2 else wanted}, *again], STEPS_FORM,
                                         max_tokens=500, temperature=0.4 if start > 1 or len(again) > 2 else 0)
            worked, problem = steps.work_out(written["steps"], f"{talk}\n{message}", now)
            if worked and any(worked.agrees(other) for other in found):
                return worked
            for part in steps.left_out(written["steps"], message)[:3] if worked else ():
                if part not in reasons:
                    reasons[part] = await self._why_needed(wanted, part)
                if reasons[part]:
                    problem = prompts.FORGOTTEN.format(part=part, why=reasons[part])
                    weak.append(worked)
                    break
            if problem and len(again) < 4:
                again += [{"role": "assistant", "content": json.dumps(written, ensure_ascii=False)},
                          {"role": "user", "content": prompts.STEPS_AGAIN.format(problem=problem)}]
            else:                                           # once more from the beginning, also if the AI can not correct its steps
                found += [] if problem else [worked]
                start, again = start + 1, []
        # The AI is not sure. So the user gets the result that came most often, and a weak one counts less
        points = [(sum(each.agrees(other) for other in found) + 0.4 * sum(each.agrees(other) for other in weak), each) for each in found + weak]
        return max(points, key=lambda point: point[0])[1]._replace(sure=False) if points else None

    async def _why_needed(self, question, part):
        """Why this number changes the answer, or "" if it does not, such as the 15 in "iPhone 15"."""
        checked = await llm.ask_json([{"role": "system", "content": prompts.NEEDED}, {"role": "user", "content": f"{question}\n\nThe number: {part}"}],
                                     NEEDED_FORM, max_tokens=200)
        return (re.split(r"\. |, needed\b", checked["why"])[0].rstrip(" .") or "the answer needs it") if checked["needed"] else ""

    @staticmethod
    def _note(note, length):
        """A checked note. The detailed version has the easier explanation and more examples too."""
        return "\n\n".join(filter(None, (note.text, note.easy, note.examples))) if length == "detailed" else note.text

    async def _is_it_right(self, message, words, rule, length):
        """Answer "Is this correct?" with a checked rule. The AI only writes the correct words. "Yes" or "No" follows from
        comparing them with the user's own words, because a small AI often says one thing and then shows the other."""
        reply = await llm.ask_json([{"role": "system", "content": prompts.IS_IT_RIGHT.format(note=rule.text)},
                                    {"role": "user", "content": words}], RIGHT_FORM, max_tokens=120)
        right = reply["correct"].strip().strip("“”\"'").rstrip(".").strip()
        if not right or lookup.is_mistake(rule, right):
            start = ""                                    # the AI did not manage it, but the rule explains it
        elif coach.contains(words, right):
            choice = re.search(r"\bor\b|\bwhich\b", message, re.I)
            start = f"The right one is “{right}”.\n\n" if choice else f"Yes, “{right}” is right.\n\n"
        else:
            start = f"No, say “{right}”.\n\n"
        return {"type": "answer", "text": start + self._note(rule, length), "checked": True, "more": length != "detailed"}

    @staticmethod
    async def _checked_facts(message, question, plan, word, online):
        """Facts for the answer, and links to where they came from."""
        grammar = lookup.grammar(question)
        if grammar:
            text = "\n\n".join(f"{note.text}\nMore correct examples: {' / '.join(note.more)}" for note in grammar)
            return prompts.GRAMMAR_NOTES.format(text=text), []
        compared = COMPARES.search(message) or COMPARES.search(plan["goal"])
        words = [word] if word else compared.groups() if compared and not plan["topic"] else []
        entries = [entry for entry in await asyncio.gather(*(lookup.define(each, online) for each in words)) if entry]
        if entries:
            text = "\n".join(f"{entry['word']}: " + "; ".join(f"({item['part']}) {item['meaning']}" for item in entry["meanings"]) for entry in entries)
            return prompts.WORD_NOTES.format(text=text), [entry["source"] for entry in entries]
        if plan["topic"]:
            found = await lookup.facts(plan["topic"], question) if online else None
            if found:
                text = "\n\n".join(f"{note['title']}: {note['text']}" for note in found)
                return (prompts.NOTES.format(text=text),
                        [{"title": f"Wikipedia: {note['title']}", "url": note["url"]} for note in found])
            return prompts.NO_NOTES if found is None else prompts.NOT_FOUND.format(topic=plan["topic"]), []
        return "", []

    def _chat(self, system, turns, message, kind, more):
        longest, words = TALK_SIZE[kind]
        return self._write(system, turns, message, max_tokens=longest, more=more, question_after=words)

    async def _write(self, system, turns, message, max_tokens, temperature=0.6, more=False, question_after=0):
        """Stream the AI's text. `more` says that a longer version is possible."""
        text = ""
        messages = [{"role": "system", "content": system}, *turns, {"role": "user", "content": message}]
        async with aclosing(llm.stream_text(messages, max_tokens=max_tokens, temperature=temperature)) as stream:      # it can end early
            pieces = _without_filler(stream)
            async for piece in _until_question(pieces, question_after) if question_after else pieces:
                text += piece
                yield {"type": "token", "text": piece}
        if not text.strip():
            raise llm.AIError("The AI gave an empty answer. Please try again.")
        if question_after and "?" not in text and len(text.split()) < 30:
            more = False                                  # "Goodbye!" has no longer version
        yield {"type": "answer", "text": text.strip(), "more": more}

    def _opened(self, result):
        return {"type": "answer", "text": result.text, "opened": [_show(target) for target in result.opened],
                "choices": self.remember_choices(result.choices), "asked": bool(result.choices and not result.opened)}

    async def _save_word(self, word, settings):
        found = await coach.explain_word(word, settings["level"], settings["online_facts"])
        if not found:
            return {"type": "answer", "text": f"I don't think “{word}” is an English word. Please check the spelling."}
        saved = self.store.add_word(**found)
        return {"type": "answer", "text": f"Saved “{saved['word']}” to your words. It means: {saved['meaning']}",
                "saved_word": True}
