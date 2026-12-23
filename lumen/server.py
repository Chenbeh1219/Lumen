"""The local web server. It shows the page and connects it to the brain, the coach and speech."""
import asyncio
import json
import logging
import random
import secrets
from contextlib import asynccontextmanager
from datetime import date
from typing import Literal
from urllib.parse import urlsplit

from fastapi import FastAPI, HTTPException, Query, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import FileResponse, JSONResponse, Response, StreamingResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field, field_validator

from . import coach, config, llm, prompts
from .brain import Brain
from .daily import Daily
from .dictionary import Dictionary
from .launcher import Launcher
from .quiz import add_routes as add_quiz_page
from .speech import Listener, SpeechError
from .store import Store
from .voice import NAME as UK_VOICE
from .voice import Speaker, VoiceError

log = logging.getLogger("lumen")
TOPICS = {key: {"key": key, "title": title, "about": about, "rules": rules, "first": first}
          for key, title, about, rules, first in prompts.TOPICS}
BIGGEST_RECORDING = 4_000_000        # two minutes of sound


class OnlyThisPage:
    """Lumen can open apps and files, so only its own page may talk to it. Other websites that are
    open in the browser are refused, even if they try to reach this address."""

    HEADERS = [
        (b"content-security-policy", b"default-src 'self'; img-src 'self' data:; object-src 'none'; base-uri 'none'; "
                                     b"form-action 'none'; frame-ancestors 'none'"),
        (b"x-content-type-options", b"nosniff"), (b"referrer-policy", b"no-referrer"), (b"cache-control", b"no-cache"),
    ]

    def __init__(self, app, port):
        self.app = app
        self.hosts = {f"127.0.0.1:{port}", f"localhost:{port}"}
        self.origins = {f"http://{host}" for host in self.hosts}

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http":
            return await self.app(scope, receive, send)
        headers = {name.decode("latin-1"): value.decode("latin-1") for name, value in scope["headers"]}
        from_here = (headers.get("host") in self.hosts
                     and headers.get("origin", "http://" + headers.get("host", "")) in self.origins
                     and not (scope["path"].startswith("/api/")
                              and headers.get("sec-fetch-site", "same-origin") not in ("same-origin", "none")))
        if not from_here:
            return await JSONResponse({"error": "Not allowed."}, 403)(scope, receive, send)

        async def send_with_headers(message):
            if message["type"] == "http.response.start":
                message = {**message, "headers": [*message.get("headers", []), *self.HEADERS]}
            await send(message)
        await self.app(scope, receive, send_with_headers)


class ChatIn(BaseModel):
    message: str = Field(min_length=1, max_length=config.MAX_MESSAGE)
    chat_id: str | None = None


class TalkIn(BaseModel):
    topic: str


class OpenIn(BaseModel):
    id: str
    chat_id: str | None = None


class ReadAloudIn(BaseModel):
    text: str = Field(min_length=1, max_length=1000)
    speed: float = Field(1, ge=0.5, le=1.5)


class WritingIn(BaseModel):
    text: str = Field(min_length=1, max_length=config.MAX_WRITING)
    kind: Literal["essay", "email", "ielts1", "ielts2", "other"] = "essay"
    task: str = Field("", max_length=1500)


class WordIn(BaseModel):
    word: str = Field(min_length=1, max_length=40)


class DictionaryWordIn(BaseModel):
    word: str = Field(min_length=1, max_length=60)


class CardWordIn(BaseModel):
    word: str = Field(min_length=1, max_length=40)


class ReviewIn(BaseModel):
    id: int
    correct: bool


class Shortcut(BaseModel):
    name: str = Field(min_length=1, max_length=40)
    url: str = Field(max_length=500)

    @field_validator("name")
    @classmethod
    def _name(cls, name):
        if not name.strip():
            raise ValueError("A shortcut needs a name.")
        return name.strip()

    @field_validator("url")
    @classmethod
    def _address(cls, url):
        url = url.strip()
        url = url if url.lower().startswith(("http://", "https://")) else f"https://{url}"
        parts = urlsplit(url)
        if not parts.hostname or "." not in parts.hostname or "@" in parts.netloc or " " in url:
            raise ValueError("That is not a website address. It should look like example.com.")
        return url


class SettingsIn(BaseModel):
    level: Literal["A2", "B1", "B2", "C1"] | None = None
    answer_length: Literal["short", "auto", "detailed"] | None = None
    corrections: bool | None = None
    online_facts: bool | None = None
    speak_replies: bool | None = None
    check_before_send: bool | None = None
    voice: str | None = Field(None, max_length=200)
    voice_speed: float | None = Field(None, ge=0.5, le=1.5)
    shortcuts: list[Shortcut] | None = Field(None, max_length=50)


def _line(event):
    return json.dumps(event, ensure_ascii=False) + "\n"


def _kept(answer):
    """What the page needs to know when it shows an old answer again."""
    return {name: answer[name] for name in ("opened", "choices", "options", "sources", "word", "asked", "checked", "page", "more") if answer.get(name)}


def create_app(store=None, launcher=None, listener=None, wake_ai=True, dictionary=None, speaker=None):
    store = store or Store(config.DATA_FILE)
    launcher = launcher or Launcher(shortcuts=lambda: store.settings()["shortcuts"])
    listener = listener or Listener()
    speaker = speaker or Speaker()
    dictionary = dictionary or Dictionary(config.DICTIONARY_FILE)
    daily = Daily(store)
    choices, background = {}, set()
    awake = {"ready": False, "trying": False}

    def remember_choices(targets):
        """Give each choice a random ID. The page can only open things Lumen offered."""
        shown = []
        for target in targets:
            key = secrets.token_urlsafe(9)
            choices[key] = target
            shown.append({"id": key, "kind": target.kind, "name": target.name, "detail": target.detail})
        while len(choices) > 500:
            choices.pop(next(iter(choices)))
        return shown

    brain = Brain(store, launcher, remember_choices)

    def later(work):
        task = asyncio.create_task(work)
        background.add(task)
        task.add_done_callback(background.discard)

    async def wake_up():
        """Get everything slow out of the way before the first message."""
        await asyncio.to_thread(lambda: launcher.apps)
        await asyncio.to_thread(llm.start_ollama)
        await load_model()

    async def load_model():
        if awake["trying"] or awake["ready"] or not (await llm.status())["model_ready"]:
            return
        awake["trying"] = True
        try:
            awake["ready"] = await llm.warm_up()
        finally:
            awake["trying"] = False

    async def prepare_voice():
        """The UK voice needs a few seconds to load, so do it before it has to speak."""
        if speaker.ready and store.settings()["voice"] == UK_VOICE:
            try:
                await asyncio.to_thread(speaker.load)
            except VoiceError:
                log.exception("The UK voice did not start")       # the page explains it when the voice is used

    @asynccontextmanager
    async def lifespan(_):
        if wake_ai:
            later(wake_up())
            later(prepare_voice())
        yield
        for task in list(background):
            task.cancel()
        if awake["ready"]:
            await asyncio.to_thread(llm.free_memory)
        store.close()
        dictionary.close()

    app = FastAPI(title="Lumen", lifespan=lifespan, docs_url=None, redoc_url=None, openapi_url=None)
    app.add_middleware(OnlyThisPage, port=config.PORT)

    @app.exception_handler(HTTPException)
    async def show_problem(_, problem):
        return JSONResponse({"error": problem.detail}, problem.status_code)

    @app.exception_handler(RequestValidationError)
    async def show_bad_input(_, problem):
        first = problem.errors()[0]
        kind, field = first["type"], str(first["loc"][-1])
        if kind == "string_too_long":
            text = f"That is too long. Please keep it under {first['ctx']['max_length']} characters."
        elif kind == "string_too_short":
            text = "Please write something first."
        elif kind == "value_error":
            text = first["msg"].removeprefix("Value error, ")
        else:
            text = f"Something is wrong with “{field}”. Please check it and try again."
        return JSONResponse({"error": text}, 422)

    @app.exception_handler(llm.AIError)
    async def show_ai_problem(_, problem):
        return JSONResponse({"error": str(problem)}, 503)

    def get_chat(chat_id):
        chat = store.chat(chat_id)
        if not chat:
            raise HTTPException(404, "I can't find that chat. It may have been deleted.")
        return chat

    # ---- status and settings ----

    @app.get("/api/status")
    async def status():
        now = await llm.status()
        if wake_ai and now["model_ready"] and not awake["ready"]:
            later(load_model())                   # Ollama may have been started after Lumen
        return {"app": "lumen", "version": config.VERSION, "speech": listener.ready, "voice": speaker.ready, "awake": awake["ready"], **now}

    @app.get("/api/settings")
    def settings():
        return store.settings()

    @app.put("/api/settings")
    async def save_settings(changes: SettingsIn):
        saved = store.save_settings(changes.model_dump(exclude_none=True))
        if changes.voice:
            later(prepare_voice())
        return saved

    # ---- chat ----

    @app.get("/api/chats")
    def chats():
        return store.chats()

    @app.get("/api/chats/{chat_id}")
    def chat(chat_id: str):
        return get_chat(chat_id) | {"messages": store.messages(chat_id)}

    @app.delete("/api/chats/{chat_id}")
    def delete_chat(chat_id: str):
        get_chat(chat_id)
        store.delete_chat(chat_id)
        return {"ok": True}

    @app.get("/api/topics")
    def topics():
        return [{"key": item["key"], "title": item["title"], "about": item["about"]} for item in TOPICS.values()]

    @app.post("/api/talks")
    def new_talk(talk: TalkIn):
        """Start a speaking practice. Lumen says the first line."""
        topic = TOPICS.get(talk.topic)
        if not topic:
            raise HTTPException(404, "I don't know that topic.")
        new = store.new_chat("speak", topic["title"], topic["key"])
        store.add_message(new["id"], "assistant", topic["first"])
        return new | {"messages": store.messages(new["id"])}

    @app.post("/api/chat")
    async def send(sent: ChatIn):
        message = sent.message.strip()
        if not message:
            raise HTTPException(422, "Please write something first.")
        chat = get_chat(sent.chat_id) if sent.chat_id else store.new_chat("chat", message)
        earlier = store.messages(chat["id"])
        if earlier and earlier[-1]["role"] == "user" and earlier[-1]["text"] == message:
            message_id = earlier[-1]["id"]                # trying again after a problem
        else:
            message_id = store.add_message(chat["id"], "user", message)
        topic = TOPICS.get(chat["topic"], {}).get("rules", "")

        async def events():
            partial, answered = "", False
            try:
                yield _line({"type": "start", "chat_id": chat["id"], "title": chat["title"], "message_id": message_id})
                async for event in brain.reply(chat, message_id, message, topic):
                    if event["type"] == "token":
                        partial += event["text"]
                    elif event["type"] == "answer":
                        event["id"] = store.add_message(chat["id"], "assistant", event["text"], **_kept(event))
                        answered = True
                    elif event["type"] == "correction" and event["correction"]:
                        store.update_extra(message_id, correction=event["correction"])
                        store.add_mistakes(message_id, event["correction"]["mistakes"])
                    yield _line(event)
                yield _line({"type": "done"})
                later(brain.tidy_memory(chat["id"]))
            except llm.AIError as problem:
                yield _line({"type": "error", "text": str(problem)})
            except Exception:
                log.exception("Could not answer a message")
                yield _line({"type": "error", "text": "Something went wrong in Lumen. Please try again."})
            finally:
                if partial.strip() and not answered:      # the user pressed Stop
                    store.add_message(chat["id"], "assistant", partial.strip(), stopped=True)

        return StreamingResponse(events(), media_type="application/x-ndjson")

    @app.post("/api/messages/{message_id}/detail")
    async def more_detail(message_id: int):
        """Write an answer again, long and complete. The new text takes the place of the old one."""
        answer = store.message(message_id)
        chat = answer and store.chat(answer["chat_id"])
        earlier = [message for message in store.messages(chat["id"]) if message["id"] < message_id and message["role"] == "user"] if chat else []
        if not earlier or not answer["extra"].get("more"):
            raise HTTPException(404, "I can't write a longer version of this answer.")
        question = earlier[-1]

        async def events():
            try:
                async for event in brain.in_detail(chat, question["id"], question["text"], TOPICS.get(chat["topic"], {}).get("rules", "")):
                    if event["type"] == "answer":
                        event["id"] = message_id
                        store.replace_message(message_id, event["text"], **_kept(event))
                    yield _line(event)
                yield _line({"type": "done"})
            except llm.AIError as problem:
                yield _line({"type": "error", "text": str(problem)})
            except Exception:
                log.exception("Could not write a longer answer")
                yield _line({"type": "error", "text": "Something went wrong in Lumen. Please try again."})

        return StreamingResponse(events(), media_type="application/x-ndjson")

    @app.post("/api/open")
    def open_choice(choice: OpenIn):
        target = choices.get(choice.id)
        if not target:
            raise HTTPException(410, "That button is from an earlier session. Please ask me again.")
        result = launcher.open([target])
        shown = [{"kind": item.kind, "name": item.name, "detail": item.detail} for item in result.opened]
        if choice.chat_id and store.chat(choice.chat_id):
            store.add_message(choice.chat_id, "assistant", result.text, opened=shown)
        return {"text": result.text, "opened": shown}

    @app.delete("/api/messages/{message_id}/correction")
    def not_a_mistake(message_id: int):
        store.forget_mistakes(message_id)
        return {"ok": True}

    # ---- speech ----

    @app.post("/api/speech")
    async def speech(request: Request):
        if request.headers.get("content-type") != "audio/wav":
            raise HTTPException(415, "I can't read this kind of recording.")
        recording = bytearray()
        async for part in request.stream():
            recording += part
            if len(recording) > BIGGEST_RECORDING:
                raise HTTPException(413, "That recording is too long. Please keep it under two minutes.")
        try:
            return await asyncio.to_thread(listener.hear, bytes(recording))
        except SpeechError as problem:
            raise HTTPException(422, str(problem)) from None
        except Exception:
            log.exception("Speech recognition failed")
            raise HTTPException(500, "I couldn't process that recording. Please try again.") from None

    @app.post("/api/voice")
    async def read_aloud(sent: ReadAloudIn):
        """One sentence, spoken by the UK voice."""
        try:
            return Response(await asyncio.to_thread(speaker.say, sent.text, sent.speed), media_type="audio/wav")
        except VoiceError as problem:
            raise HTTPException(503, str(problem)) from None
        except Exception:
            log.exception("Reading aloud failed")
            raise HTTPException(500, "I couldn't read that aloud. Please try again.") from None

    # ---- writing ----

    @app.post("/api/writing")
    async def writing(sent: WritingIn):
        if len(sent.text.split()) < 5:
            raise HTTPException(422, "Please write at least one full sentence, so there is something to check.")

        async def events():
            try:
                async for event in coach.check_writing(sent.text.strip(), sent.kind, sent.task.strip(),
                                                       store.settings()["level"]):
                    if event["type"] == "piece":
                        store.add_mistakes(None, event["mistakes"])
                    yield _line(event)
                yield _line({"type": "done"})
            except llm.AIError as problem:
                yield _line({"type": "error", "text": str(problem)})
            except Exception:
                log.exception("Could not check a text")
                yield _line({"type": "error", "text": "Something went wrong while checking. Please try again."})

        return StreamingResponse(events(), media_type="application/x-ndjson")

    # ---- dictionary ----

    def check_dictionary():
        if not dictionary.ready:
            raise HTTPException(503, "The dictionary is not on this PC yet. Close Lumen, then run this in a terminal: "
                                     r".venv\Scripts\python.exe build_dictionary.py")

    def saved_word(word):
        return next((item for item in store.words() if item["word"].lower() == word.lower()), None)

    @app.get("/api/dictionary")
    def look_up(word: str = Query(min_length=1, max_length=60)):
        check_dictionary()
        entry = dictionary.look_up(word)
        if not entry:
            return {"entry": None, "similar": dictionary.similar(word), "saved": False}
        # The data has some misspelled words, like "accomodate". They never have an English explanation.
        unsure = not entry["senses"] and not entry["base"]
        return {"entry": entry, "similar": dictionary.similar(word, 3) if unsure else [], "saved": bool(saved_word(entry["word"]))}

    @app.get("/api/dictionary/suggest")
    def suggest(text: str = Query(min_length=1, max_length=60)):
        check_dictionary()
        return dictionary.suggest(text)

    @app.post("/api/dictionary/save")
    def save_from_dictionary(sent: DictionaryWordIn):
        """Saves a word with its dictionary meaning. This also works when the AI is not running."""
        check_dictionary()
        found = dictionary.for_word_list(sent.word)
        if not found:
            raise HTTPException(404, "That word is not in the dictionary.")
        return saved_word(found["word"]) or store.add_word(**found)

    # ---- words of the day ----

    def sound_of(word):
        """How to say a word, such as "/əˈbændən/". Only the dictionary knows it, and it may not be on this PC."""
        entry = dictionary.look_up(word) if dictionary.ready else None
        return f"/{entry['sound']}/" if entry and entry["sound"] and entry["word"].lower() == word.lower() else ""

    @app.get("/api/daily")
    def daily_cards():
        day, level = date.today(), store.settings()["level"]
        saved = {item["word"].lower() for item in store.words()}
        return {"day": f"{day:%A}, {day.day} {day:%B}", "level": level,
                "cards": [card._asdict() | {"sound": sound_of(card.word), "saved": card.word.lower() in saved} for card in daily.today(level, day)]}

    @app.post("/api/daily/save")
    def save_card(sent: CardWordIn):
        """Puts the word of a card into My words. This also works when the AI is not running."""
        card = daily.find(sent.word)
        if not card:
            raise HTTPException(404, "I can't find that card. Please reload the page.")
        return saved_word(card.word) or store.add_word(card.word, card.meaning, card.example, card.part, sound_of(card.word), "card")

    # ---- words, quiz and coach panel ----

    @app.get("/api/words")
    def words():
        return {"words": store.words(), "due": len(store.due_words())}

    @app.post("/api/words")
    async def add_word(sent: WordIn):
        word = " ".join(sent.word.split()).strip(".,!?;:\"“”()")
        known = next((item for item in store.words() if item["word"].lower() == word.lower()), None)
        if known:
            return known | {"already": True}
        options = store.settings()
        found = await coach.explain_word(word, options["level"], options["online_facts"]) if word else None
        if not found:
            raise HTTPException(422, f"I don't think “{word}” is an English word. Please check the spelling.")
        return store.add_word(**found)

    @app.delete("/api/words/{word_id}")
    def delete_word(word_id: int):
        if not store.delete_word(word_id):
            raise HTTPException(404, "That word is already gone.")
        return {"ok": True}

    @app.get("/api/quiz")
    def quiz(everything: bool = False):
        every_word = store.words()
        chosen = random.sample(every_word, len(every_word)) if everything else store.due_words()
        return [coach.make_question(word, every_word) for word in chosen[:10]]

    @app.post("/api/quiz")
    def review(sent: ReviewIn):
        word = store.review_word(sent.id, sent.correct)
        if not word:
            raise HTTPException(404, "That word was deleted.")
        return word

    @app.get("/api/coach")
    def panel():
        return {"mistakes": store.recent_mistakes(), "weak_points": store.weak_points(),
                "due": len(store.due_words()), "words": store.words()[:4]}

    add_quiz_page(app, store)

    # ---- the page ----

    @app.get("/")
    def page():
        return FileResponse(config.WEB_DIR / "index.html")

    app.mount("/", StaticFiles(directory=config.WEB_DIR), name="web")
    return app
