"""How Lumen answers a message.

1. Exact tools: time, maths, and clear commands such as "open YouTube". No AI is needed for these.
2. Think: the AI works out what the user really wants and what is missing.
3. Act on that: chat, ask a question, open something, offer a web search, or answer with checked facts.
   Common English questions get a checked note word for word, because a small AI changes rules when it retells them.
4. Coach: check the English in the message and show corrections below the answer.

reply() yields small events, so the page can show each step as soon as it happens.
"""
import asyncio
import re
from datetime import datetime

from . import coach, llm, lookup, prompts, quicktools

HISTORY_LETTERS = 6000       # how much of the chat the AI rereads each time
SUMMARISE_AFTER = 24         # messages before older ones are turned into short notes
KEEP_RECENT = 10
MOST_QUESTIONS = 2           # questions in a row before Lumen must help with what it knows

_TEXT = {"type": "string"}


def _form(action, **fields):
    fields = {"goal": _TEXT, "missing": _TEXT, "action": {"type": "string", "enum": [action]}, **fields}
    return {"type": "object", "properties": fields, "required": list(fields)}


# The AI fills in one of these. Each action has only the fields it needs, which keeps the thinking step short.
PLAN_FORM = {"anyOf": [
    _form("chat"),
    _form("answer", topic=_TEXT),
    _form("ask", question=_TEXT, options={"type": "array", "items": _TEXT, "maxItems": 4}),
    _form("open", target=_TEXT),
    _form("current", search=_TEXT),
]}
RIGHT_FORM = {"type": "object", "properties": {"correct": _TEXT}, "required": ["correct"]}
EMPTY_PLAN = {"goal": "", "missing": "", "action": "answer", "topic": "", "question": "", "options": [], "target": "", "search": ""}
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
    r"(?:(?P<a>chat|speak(?:ing)?|writ(?:e|ing)|dictionary|words?|settings?)\s+page|(?P<b>dictionary|word list|vocabulary list|(?:(?<=my )|(?<=saved ))(?:words|vocabulary)))(?:\s+(?:please|now))?\s*[.!?]*$", re.I)
PAGES = {"chat": "chat", "spea": "speak", "writ": "write", "dict": "dictionary", "word": "words", "voca": "words", "sett": "settings"}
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
    found = OWN_PAGE.match(message.strip())
    return PAGES[(found["a"] or found["b"]).lower()[:4]] if found else None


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


class Brain:
    def __init__(self, store, launcher, remember_choices):
        self.store = store
        self.launcher = launcher
        self.remember_choices = remember_choices      # gives each choice an ID the page can send back

    # ---- memory ----

    def _history(self, chat, before_id):
        """The recent conversation, notes about anything older, and how many questions Lumen has just asked in a row."""
        turns, letters, asked = [], 0, 0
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
            letters += len(text)
            if turns and letters > HISTORY_LETTERS:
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
        if len(messages) <= SUMMARISE_AFTER:
            return
        old = messages[:-KEEP_RECENT]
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

    async def _plan(self, message, turns, summary, asked=0):
        talk = "\n".join(f"{'User' if turn['role'] == 'user' else 'Lumen'}: {turn['content'][:500]}" for turn in turns[-8:])
        text = (f"Notes from earlier: {summary}\n\n" if summary else "") + \
               (f"Conversation so far:\n{talk}\n\n" if talk else "Nothing was said before this.\n\n") + \
               f"LAST message from the user:\n{message}"
        plan = await llm.ask_json([{"role": "system", "content": prompts.PLAN + (prompts.REPLYING if asked else "")},
                                   {"role": "user", "content": text}], PLAN_FORM, max_tokens=300)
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
        result = self.launcher.command(message)
        if result:
            yield self._opened(result)
            return
        word = None if speaking else _found(SAVES_WORD, message)
        if word:
            yield await self._save_word(word, settings)
            return

        turns, summary, asked = self._history(chat, message_id)
        if speaking:
            system = prompts.SPEAK.format(today=_today(), topic=topic,
                                          level=_kind_of_english(settings["level"]))
            if summary:
                system += f"\n\nNotes from earlier in this talk: {summary}"
            async for event in self._write(system, turns, message, max_tokens=120):
                yield event
        else:
            async for event in self._think_and_answer(message, turns, summary, asked, settings):
                yield event

        if settings["corrections"]:
            yield {"type": "checking"}
            # In "Is 'I am agree' correct?", the words in quotes are a question, not a mistake of the user
            own_words = QUOTED.sub("“…”", message) if lookup.ASKS_IF_RIGHT.search(message.lower()) else message
            checked, correction = await coach.check_quietly(own_words)
            yield {"type": "correction", "message_id": message_id, "checked": checked, "correction": correction}

    async def _think_and_answer(self, message, turns, summary, asked, settings):
        form = lookup.word_form(message)
        if form:
            yield {"type": "answer", **form}
            return
        last_reply = turns[-1]["content"] if turns and turns[-1]["role"] == "assistant" else ""
        note = lookup.whole_answer(message)
        if note and note.text not in last_reply:
            yield {"type": "answer", "text": note.text, "checked": True}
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
            yield await self._is_it_right(message, message, rule)
            return
        word = _found(ASKS_MEANING, message)
        if word:
            plan = EMPTY_PLAN | {"goal": f"Understand what “{word}” means and how to use it."}
        else:
            plan = await self._plan(message, turns, summary, asked)
        yield {"type": "goal", "text": "" if plan["action"] == "chat" else plan["goal"]}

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
            async for event in self._write(prompts.CHAT.format(**about) + earlier, turns, message, max_tokens=150):
                yield event
            return
        question = plan["goal"] if len(message) > 200 else f"{message} {plan['goal']}"
        rule = None if word else lookup.rule_for(question)
        if rule:                                          # "Is that correct?" is about something said before
            before = next((turn["content"] for turn in reversed(turns) if turn["role"] == "user"), "")
            yield await self._is_it_right(message, f"{before}\n{message}", rule)
            return
        notes, sources = await self._checked_facts(message, question, plan, word, settings["online_facts"])
        if plan.get("unsure"):
            notes += prompts.STILL_MISSING.format(missing=plan["missing"])
        if last_reply and _is_lost(message, last_reply, note):
            notes += prompts.EXPLAIN_AGAIN
        # A low temperature keeps the AI close to the facts
        async for event in self._write(prompts.ANSWER.format(notes=notes, **about) + earlier, turns, message, max_tokens=450,
                                       temperature=0 if notes else 0.3):
            if event["type"] == "answer":
                event |= {"sources": sources, "word": word or ""}
            yield event

    @staticmethod
    async def _is_it_right(message, words, rule):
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
        return {"type": "answer", "text": start + rule.text, "checked": True}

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

    async def _write(self, system, turns, message, max_tokens, temperature=0.6):
        """Stream the AI's text."""
        text = ""
        messages = [{"role": "system", "content": system}, *turns, {"role": "user", "content": message}]
        async for piece in _without_filler(llm.stream_text(messages, max_tokens=max_tokens, temperature=temperature)):
            text += piece
            yield {"type": "token", "text": piece}
        if not text.strip():
            raise llm.AIError("The AI gave an empty answer. Please try again.")
        yield {"type": "answer", "text": text.strip()}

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
