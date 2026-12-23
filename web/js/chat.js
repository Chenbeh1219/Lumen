// The Chat and Speak pages.
import { get, post, put, remove, stream, Problem } from "./api.js";
import { $, el, fill, icon, marked, richText } from "./dom.js";
import { state, on, tell } from "./state.js";
import { Recorder, speak, startReading, stopSpeaking } from "./voice.js";

const messages = $("#messages"), scroll = $("#scroll"), welcome = $("#welcome");
const form = $("#composer"), box = $("#message"), sendButton = $("#send"), mic = $("#mic");
const listening = $("#listening"), listeningText = $("#listening-text");
const lengths = document.querySelectorAll("#length input");

// Chat and Speak each keep their own open conversation
const open = { chat: null, speak: null };
let busy = null;               // stops the current answer
let topics = [];
let lengthSaved = Promise.resolve();       // the next answer waits for this, so it has the length that was just chosen

const STARTERS = [
  ["Improve my speaking", "How can I speak English more fluently?"],
  ["Explain grammar", "What is the difference between “since” and “for”?"],
  ["Learn words", "Teach me 5 useful words for a job interview."],
  ["Open something", "Open YouTube"],
];

const mode = () => (state.page === "speak" ? "speak" : "chat");
const toBottom = () => { scroll.scrollTop = scroll.scrollHeight; };

// Show the newest text. A long answer stops moving when its beginning is at the top, so the user can read it from there
function toNewest() {
  const question = [...messages.querySelectorAll(".you")].at(-1), answer = question?.nextElementSibling;
  if (!answer) return toBottom();
  const start = answer.getBoundingClientRect().top - scroll.getBoundingClientRect().top + scroll.scrollTop;
  scroll.scrollTop = Math.min(scroll.scrollHeight - scroll.clientHeight, start - Math.min(question.offsetHeight + 28, 120));
}

// Change the conversation, and follow it only if the user has not scrolled up to read something
function follow(change) {
  const nearEnd = scroll.scrollHeight - scroll.scrollTop - scroll.clientHeight < 120;
  change();
  if (nearEnd) toNewest();
}

// ---- showing messages ----

// Shown below Lumen's answer: first the reply, then the correction
function fixCard(id, correction) {
  if (!correction) return null;
  if (correction.translation) {
    return el("div", { class: "message fix" }, el("p", { class: "label" }, "Say it in English"), el("p", {}, correction.corrected));
  }
  const card = el("div", { class: "message fix" },
    el("p", { class: "label" }, "Your message, corrected"),
    el("p", {}, marked(correction.parts)),
    correction.mistakes.length ? el("ul", {}, correction.mistakes.map((item) => el("li", {}, item.why))) : null,
    el("button", {
      type: "button", class: "plain", title: "Remove this correction and do not count it",
      async onclick() {
        await remove(`/api/messages/${id}/correction`).catch(() => {});
        card.remove();
        tell("coach");
      },
    }, "This is not a mistake"));
  return card;
}

const userMessage = (text) => el("div", { class: "message you" }, el("div", { class: "bubble" }, text));

function sourceLinks(sources = []) {
  return sources.filter((source) => /^https:\/\//.test(source.url)).map((source) =>
    el("a", { href: source.url, target: "_blank", rel: "noopener noreferrer" }, source.title));
}

function lumenMessage(text, extra = {}) {
  const bubble = el("div", { class: "bubble" }, richText(text));
  const node = el("div", { class: "message lumen" }, bubble);
  const options = (extra.options || []).map((option) => el("button", { type: "button", onclick: () => send(option) }, option));
  const choices = (extra.choices || []).map((choice) =>
    el("button", { type: "button", onclick: (event) => openChoice(choice, event.currentTarget) },
      choice.name, choice.detail ? el("small", {}, choice.detail) : null));
  const page = extra.page && $(`button[data-page="${extra.page}"]`);
  if (page) {
    choices.push(el("button", { type: "button", onclick: () => page.click() }, `Open the ${extra.page[0].toUpperCase()}${extra.page.slice(1)} page`));
  }
  if (options.length) node.append(el("div", { class: "choices options" }, options));
  if (choices.length) node.append(el("div", { class: "choices" }, choices));
  node.append(el("div", { class: "extras" },
    extra.more && extra.id ? el("button", { type: "button", class: "small more", title: "Write a longer answer with reasons and examples",
      onclick: () => moreDetail(node, extra.id) }, icon("plus"), "More detail") : null,
    (extra.opened || []).length ? el("span", { class: "opened" }, icon("open"), "Opened on your PC") : null,
    sourceLinks(extra.sources),
    extra.checked ? el("span", { class: "soft" }, "Checked grammar note") : null,
    extra.word ? el("button", { type: "button", class: "small", onclick: (event) => saveWord(extra.word, event.currentTarget) },
      icon("plus"), `Save “${extra.word}”`) : null,
    extra.stopped ? el("span", { class: "soft" }, "Stopped") : null,
    extra.goal ? el("details", {}, el("summary", {}, "How I understood you"), extra.goal) : null,
    text ? el("button", { type: "button", class: "small", "aria-label": "Read aloud", title: "Read aloud",
      onclick: () => speak(text, state.settings) }, icon("sound")) : null));
  return node;
}

async function saveWord(word, button) {
  button.disabled = true;
  try {
    const saved = await post("/api/words", { word });
    button.replaceWith(el("span", { class: "soft" }, saved.already ? "Already in your words" : "Saved to your words"));
    tell("coach");
  } catch (error) {
    button.disabled = false;
    button.after(el("span", { class: "soft" }, error.message));
  }
}

async function openChoice(choice, button) {
  button.disabled = true;
  const place = mode();
  try {
    const result = await post("/api/open", { id: choice.id, chat_id: open[place]?.id });
    messages.append(lumenMessage(result.text, result));
  } catch (error) {
    messages.append(el("div", { class: "problem" }, error.message));
  }
  button.disabled = false;
  toBottom();
}

// ---- sending ----

function setBusy(controller) {
  busy = controller;
  sendButton.replaceChildren(icon(busy ? "stop" : "send"));
  sendButton.setAttribute("aria-label", busy ? "Stop" : "Send");
  mic.disabled = Boolean(busy);
}

// Shows an answer while the AI writes it. In a talk, the voice starts with the first sentence
function incoming(waiting, place) {
  const now = { written: "", answer: null };
  let goal = "", drawing = false, voice = null;
  const here = () => state.page === place && (now.answer || waiting).isConnected;
  const reader = () => (voice ||= startReading(state.settings));
  const draw = () => {
    drawing = false;
    if (now.answer) return;
    follow(() => {
      waiting.firstChild.className = "bubble";
      waiting.firstChild.replaceChildren(...richText(now.written));
    });
  };
  now.take = (event) => {
    if (event.type === "goal") {
      goal = event.text;
      waiting.firstChild.textContent = event.next || "Writing";
    } else if (event.type === "token") {
      now.written += event.text;
      if (!drawing) { drawing = true; requestAnimationFrame(draw); }
      if (place === "speak" && here()) reader().add(now.written);
    } else if (event.type === "answer") {
      now.answer = lumenMessage(event.text, { ...event, goal: event.opened?.length ? "" : goal });
      follow(() => waiting.replaceWith(now.answer));
      if (here() && (place === "speak" || state.settings.speak_replies)) reader().end(event.text);
    } else if (event.type === "error") {
      throw new Problem(event.text);
    }
  };
  return now;
}

// Writes an answer again, long and complete, in the place of the short one
async function moreDetail(old, id) {
  if (busy) return;
  stopSpeaking();
  const waiting = el("div", { class: "message lumen" }, el("div", { class: "bubble waiting" }, "Writing"));
  const now = incoming(waiting, mode()), controller = new AbortController(), button = $(".more", old), before = [...button.childNodes];
  if (old.nextElementSibling?.matches(".problem")) old.nextElementSibling.remove();
  button.disabled = true;
  button.replaceChildren("Writing a longer answer…");
  setBusy(controller);
  try {
    await stream(`/api/messages/${id}/detail`, {}, (event) => {
      if (["token", "answer"].includes(event.type) && old.isConnected) old.replaceWith(waiting);       // the short answer stays until there is something new
      now.take(event);
    }, controller.signal);
  } catch (error) {
    if (now.answer) return;
    stopSpeaking();
    button.disabled = false;
    button.replaceChildren(...before);
    waiting.replaceWith(old);
    if (error.name !== "AbortError") {
      old.after(el("div", { class: "problem" }, error.message));
      tell("status");
    }
  } finally {
    if (busy === controller) setBusy(null);
  }
}

// `again` is the message on the page when the user presses "Try again"
export async function send(text, again = null) {
  text = text.trim();
  if (!text || busy) return;
  stopSpeaking();
  const place = mode();
  if (place === "speak" && !open.speak) return;
  welcome.replaceChildren();
  $("#leave-talk").hidden = place !== "speak";
  messages.querySelectorAll(".options, .problem button").forEach((old) => old.remove());      // these belong to earlier messages

  const mine = again || messages.appendChild(userMessage(text));
  const waiting = el("div", { class: "message lumen" },
    el("div", { class: "bubble waiting" }, place === "speak" ? "Thinking" : "Working out what you need"));
  messages.append(waiting);
  toBottom();

  const controller = new AbortController();
  setBusy(controller);
  const now = incoming(waiting, place);
  let checking = null;

  try {
    await lengthSaved;
    await stream("/api/chat", { message: text, chat_id: open[place]?.id }, (event) => {
      now.take(event);
      if (event.type === "start") {
        if (!open[place]) open[place] = { id: event.chat_id, title: event.title };
        tell("chats");
      } else if (event.type === "answer") {
        if (event.saved_word) tell("coach");
        if (event.go && state.page === place && mine.isConnected) location.hash = event.page;
      } else if (event.type === "checking") {
        checking = el("p", { class: "checked" }, "Checking your English…");
        follow(() => now.answer.after(checking));
        setBusy(null);                       // the answer is there, so the user can go on
      } else if (event.type === "correction") {
        const result = fixCard(event.message_id, event.correction) || (event.checked ? el("p", { class: "checked" }, "No mistakes found") : "");
        follow(() => checking.replaceWith(result));
        if (event.correction) tell("coach");
      }
    }, controller.signal);
  } catch (error) {
    checking?.remove();
    if (!now.answer) stopSpeaking();           // the rest of this text will never come
    if (error.name === "AbortError") {
      if (!now.answer && now.written) waiting.replaceWith(lumenMessage(now.written, { stopped: true }));
      else if (!now.answer) waiting.remove();
    } else if (!now.answer) {
      const box = el("div", { class: "problem" }, error.message,
        el("button", { type: "button", class: "small", onclick: () => { box.remove(); send(text, mine); } }, "Try again"));
      waiting.replaceWith(box);
      tell("status");
      toNewest();
    }
  } finally {
    if (busy === controller) setBusy(null);
  }
}

form.addEventListener("submit", (event) => {
  event.preventDefault();
  if (busy) return busy.abort();
  const text = box.value;
  if (!text.trim()) return box.focus();
  box.value = "";
  grow();
  send(text);
});
box.addEventListener("keydown", (event) => {
  if (event.key === "Enter" && !event.shiftKey && !event.isComposing) {
    event.preventDefault();
    if (!busy) form.requestSubmit();
  }
});
const grow = () => { box.style.height = "auto"; box.style.height = `${box.scrollHeight + 2}px`; };
box.addEventListener("input", grow);

// ---- how long the answers are ----

const showLength = () => { for (const input of lengths) input.checked = input.value === state.settings.answer_length; };
for (const input of lengths) {
  input.addEventListener("change", () => {
    lengthSaved = put("/api/settings", { answer_length: input.value })
      .then((settings) => { state.settings = settings; }, () => tell("status"))
      .finally(showLength);
  });
}

// ---- speaking to Lumen ----

const stopReading = $("#stop-reading");
stopReading.addEventListener("click", stopSpeaking);
on("reading", (now) => { stopReading.hidden = !now; });

const recorder = new Recorder((level) => $("#level").style.setProperty("--loud", level));

function showListening(text, live = false) {
  listening.hidden = !text;
  $("#level").hidden = !live;                  // the bar only means something while recording
  listeningText.textContent = text || "";
}

function say(text) {
  showListening(text);
  setTimeout(() => { if (listeningText.textContent === text) showListening(""); }, 7000);
}

mic.addEventListener("click", async () => {
  if (recorder.active) return recorder.stop();
  if (busy) return;
  stopSpeaking();
  mic.setAttribute("aria-pressed", "true");
  mic.setAttribute("aria-label", "Finish speaking");
  showListening("Starting the microphone…");
  try {
    const recording = await recorder.record(() => showListening("Listening… stop talking or click again when you finish", true));
    $("#level").style.setProperty("--loud", 0);
    if (!recording) return showListening("");
    mic.disabled = true;
    showListening("Writing down what you said…");
    const heard = await post("/api/speech", recording);
    showListening("");
    if (heard.sure && !state.settings.check_before_send) send(heard.text);
    else {
      box.value = heard.text;
      grow();
      box.focus();
      if (!heard.sure) say("I'm not sure I heard that right. Please check the text, then send it.");
    }
  } catch (error) {
    say(error.message);
  } finally {
    mic.setAttribute("aria-pressed", "false");
    mic.setAttribute("aria-label", "Speak");
    mic.disabled = Boolean(busy);
  }
});

// ---- pages ----

function showChatWelcome() {
  welcome.replaceChildren(el("div", { class: "welcome" },
    el("h2", {}, "What do you want to say in English today?"),
    el("p", { class: "soft" }, "Ask a question, practise a conversation, or tell me to open something on your PC. I check your English as you write."),
    el("div", { class: "starters" }, STARTERS.map(([title, text]) =>
      el("button", { type: "button", onclick: () => send(text) }, el("strong", {}, title), el("span", {}, text))))));
}

async function showTopics() {
  if (!topics.length) topics = await get("/api/topics").catch(() => []);
  if (state.page !== "speak" || open.speak) return;
  welcome.replaceChildren(el("div", { class: "welcome" },
    el("h2", {}, "Choose a conversation"),
    el("p", { class: "soft" }, "I speak first. Then click the microphone and answer out loud, or type."),
    el("div", { class: "starters" }, topics.map((topic) =>
      el("button", { type: "button", onclick: () => startTalk(topic.key) }, el("strong", {}, topic.title), el("span", {}, topic.about))))));
}

async function startTalk(topic) {
  try {
    const talk = await post("/api/talks", { topic });
    open.speak = talk;
    draw(talk);
    speak(talk.messages[0].text, state.settings);
    tell("chats");
  } catch (error) {
    welcome.append(el("div", { class: "problem" }, error.message));
  }
}

function draw(chat) {
  welcome.replaceChildren();
  const last = chat.messages.at(-1), nodes = [];
  let fix = null;                              // waits for the answer it belongs under
  for (const message of chat.messages) {
    if (message.role === "user") {
      nodes.push(fix, userMessage(message.text));
      fix = fixCard(message.id, message.extra.correction);
    } else {
      nodes.push(lumenMessage(message.text, { ...message.extra, id: message.id, ...(message === last ? {} : { options: [] }) }), fix);
      fix = null;
    }
  }
  fill(messages, nodes, fix);
  $("#talk-title").textContent = chat.title;
  $("#leave-talk").hidden = state.page !== "speak";
  form.hidden = false;
  toBottom();
}

export async function show() {
  busy?.abort();
  recorder.stop(true);
  stopSpeaking();
  const place = mode(), current = open[place];
  document.body.classList.toggle("speaking", place === "speak");
  messages.replaceChildren();
  welcome.replaceChildren();
  $("#talk-title").textContent = place === "speak" ? "Speak" : "Chat";
  $("#leave-talk").hidden = true;
  form.hidden = place === "speak" && !current;
  showLength();
  box.placeholder = place === "speak" ? "Click the microphone, or type your answer" : "Ask anything, or “open YouTube”";
  if (current) {
    try {
      draw(await get(`/api/chats/${current.id}`));
    } catch {
      open[place] = null;
      return show();
    }
  } else if (place === "speak") showTopics();
  else showChatWelcome();
  if (!form.hidden) box.focus();
  tell("chats");
}

export function startNew(place = "chat") {
  open[place] = null;
  if (state.page === place) show();
  else location.hash = place;
}

export function openChat(chat) {
  open[chat.mode] = chat;
  if (state.page === chat.mode) show();
  else location.hash = chat.mode;
}

$("#leave-talk").addEventListener("click", () => startNew("speak"));

// ---- the list of old chats ----

export async function drawList() {
  const chats = await get("/api/chats").catch(() => null);
  if (!chats) return;
  const now = open[mode()]?.id;
  $("#chat-list").replaceChildren(...(chats.length ? chats.map((chat) =>
    el("li", { class: chat.id === now && ["chat", "speak"].includes(state.page) ? "now" : "" },
      el("button", { type: "button", title: chat.title, onclick: () => openChat(chat) }, chat.mode === "speak" ? `Speak: ${chat.title}` : chat.title),
      el("button", {
        type: "button", class: "delete", "aria-label": `Delete ${chat.title}`, title: "Delete this chat",
        async onclick() {
          if (!confirm(`Delete “${chat.title}”? You can't get it back.`)) return;
          await remove(`/api/chats/${chat.id}`).catch(() => {});
          if (open[chat.mode]?.id === chat.id) startNew(chat.mode);
          drawList();
        },
      }, icon("close"))))
    : [el("li", {}, el("p", { class: "soft empty" }, "Your chats will be listed here."))]));
}
on("chats", drawList);
