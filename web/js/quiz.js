// The Quiz page: the quiz of the day, the user's own mistakes, sentences to build, and grammar topics to practise.
import { get, OLD, post, Problem, put } from "./api.js";
import { $, el, fill, icon, marked } from "./dom.js";
import { state } from "./state.js";
import { speak, stopSpeaking } from "./voice.js";

const LEVELS = {
  A2: ["Elementary", "You can talk about simple, everyday things."],
  B1: ["Intermediate", "You can talk about your plans, your past and your opinions."],
  B2: ["Upper intermediate", "You can talk about many topics in detail."],
  C1: ["Advanced", "You can use English easily for study and work."],
};
// How the kinds of mistakes from the chats are called in a sentence
const OFTEN_WRONG = {
  "verb tense": "verb tenses", "verb form": "verb forms", "a / an / the": "a, an and the", preposition: "prepositions",
  "word choice": "similar words", "word order": "the word order", "missing word": "small words that are missing", "singular / plural": "singular and plural",
};
const PRAISE = ["Right!", "Well done!", "Yes!", "Exactly!"];

const capital = (text) => text.charAt(0).toUpperCase() + text.slice(1);
const button = (name, onclick, ...inside) => el("button", { type: "button", class: name, onclick }, ...inside);
const listen = (sentence, label = "") => el("button", { type: "button", class: "small", "aria-label": label ? null : "Listen to the right sentence", title: "Listen",
  onclick: () => speak(sentence, state.settings) }, icon("sound"), label || null);

// The examples in a rule stand out from the explanation
const rule = (lines) => el("div", { class: "play-rule" }, lines.map((line) => el("p", {},
  line.split(/(“[^”]*”)/).filter(Boolean).map((part) => (part.startsWith("“") ? el("q", {}, part.slice(1, -1)) : part)))));

function bar(percent, before = percent) {
  const inside = el("i", {});
  inside.style.width = `${before}%`;
  if (before !== percent) requestAnimationFrame(() => requestAnimationFrame(() => { inside.style.width = `${percent}%`; }));      // it grows
  return el("span", { class: "play-bar", "aria-hidden": "true" }, inside);
}

// One small line for each question: right, wrong, or still to come
const steps = (results, total = results.length, playing = false) => el("div", {
  class: "play-steps", role: "img", "aria-label": playing ? `Question ${results.length + 1} of ${total}` : `${results.filter(Boolean).length} of ${results.length} right`,
}, Array.from({ length: total }, (_, i) => el("i", { class: i < results.length ? (results[i] ? "right" : "wrong") : playing && i === results.length ? "now" : "" })));

let keys = null;                 // what the keys do at the moment
document.addEventListener("keydown", (event) => {
  if (state.page === "quiz" && !event.ctrlKey && !event.altKey && !event.metaKey && !event.target.closest("input, textarea, select")) keys?.(event);
});

// Every view of this page has a title. On the right, there is a button that leads back, or something else
function view(page, title, side, ...content) {
  keys = null;
  dayOnPage = "";
  fill(page, el("header", { class: "page-head" }, el("h1", {}, title),
    typeof side === "string" ? button("small", () => drawQuiz(page), side) : side), ...content);
  page.scrollTop = 0;
}

function showProblem(page, error) {
  view(page, "Quiz", null, el("div", { class: "problem" }, error.message, button("small", () => drawQuiz(page), "Try again")));
}

// ---- the first page ----

let dayOnPage = "";              // the date on the first page while it is open

export async function drawQuiz(page) {
  stopSpeaking();
  const data = await get("/api/play").catch((error) => error);
  if (data instanceof Error) showProblem(page, data);
  else if (!data.groups) showProblem(page, new Problem(OLD));       // the program that is still running is from before this page
  else showHome(page, data);
}

export async function drawQuizBadge() {
  const data = await get("/api/play").catch(() => null);
  if (!data) return;
  $("#quiz-badge").hidden = data.today.finished;
  if (state.page === "quiz" && dayOnPage && dayOnPage !== data.today.date) showHome($("[data-view=quiz]"), data);
}
// If Lumen is still open on the next day, the next quiz is ready
document.addEventListener("visibilitychange", () => { if (!document.hidden) drawQuizBadge(); });

function showHome(page, data, message = "") {
  const { level: mine, today, streak } = data;
  $("#quiz-badge").hidden = today.finished;
  if (!mine.checked) firstTime(page);
  else {
    const panel = levelPanel(page, mine, message);
    const toggle = el("button", {
      type: "button", class: "small", "aria-expanded": String(!panel.hidden), "aria-controls": "play-level",
      onclick() {
        panel.hidden = !panel.hidden;
        toggle.setAttribute("aria-expanded", String(!panel.hidden));
      },
    }, "Level ", el("strong", {}, mine.name));
    view(page, "Quiz", el("div", { class: "play-facts" }, toggle,
      streak ? el("span", {}, el("b", {}, String(streak)), streak === 1 ? " day in a row" : " days in a row") : null),
    panel, todayCard(page, today), twoCards(page, data.mistakes), topicCards(page, data));
  }
  dayOnPage = today.date;
}

function firstTime(page) {
  view(page, "Quiz", null, el("section", { class: "play-today first" },
    el("h2", {}, "First, let's find your level"),
    el("p", {}, "Answer 12 short questions. They get easier or harder until they fit you. It takes about 5 minutes."),
    button("play-start", () => play(page, "check"), "Find my level"),
    el("p", {}, "Do you know your level already?"),
    el("div", { class: "row" }, Object.entries(LEVELS).map(([name, [title]]) => button("", () => setLevel(page, { level: name }), el("strong", {}, name), ` ${title}`)))));
}

// The questions follow the user's answers. This is only for the user who wants something else
function levelPanel(page, mine, message) {
  return el("section", { id: "play-level", class: "play-level", hidden: !message },
    el("p", {}, el("strong", {}, `${mine.name}, ${LEVELS[mine.name][0].toLowerCase()}. `), LEVELS[mine.name][1], " Your level moves with your answers, and the questions follow it."),
    message ? el("p", { role: "status" }, el("strong", {}, message)) : null,
    el("div", { class: "row" },
      button("small", () => setLevel(page, { change: "harder" }), "Too easy for me"),
      button("small", () => setLevel(page, { change: "easier" }), "Too hard for me"),
      button("small", () => play(page, "check"), "Check my level again")));
}

async function setLevel(page, change) {
  const data = await post("/api/play/level", change).catch((error) => error);
  if (data instanceof Error) return showProblem(page, data);
  showHome(page, data, change.change ? `OK. The next questions will be a little ${change.change}.` : "");
}

function todayCard(page, { results, total, finished }) {
  const done = results.length;
  return el("section", { class: "play-today", "aria-label": "Today's quiz" },
    el("div", {},
      el("h2", {}, "Today's quiz"),
      el("p", {}, finished ? `Done! ${results.filter(Boolean).length} of ${total} right. The next quiz comes tomorrow.`
        : done ? `Go on with question ${done + 1} of ${total}.` : `${total} questions for your level, about 5 minutes`),
      done ? steps(results, total) : null),
    finished ? null : button("play-start", () => play(page, "daily"), done ? "Continue" : "Start"));
}

function twoCards(page, mistakes) {
  const card = (kind, sign, title, text, play) => el("button", { type: "button", class: "play-wide", disabled: !play, onclick: play },
    el("span", { class: `play-sign ${kind}` }, sign), el("span", {}, el("strong", {}, title), el("span", {}, text)));
  return el("div", { class: "play-two" },
    card(mistakes ? "mistakes" : "", String(mistakes), "My mistakes", mistakes ? "Try them again" : "Nothing to practise at the moment",
      mistakes ? () => play(page, "mistakes") : null),
    card("order", "a b c", "Put words in order", "Build 8 sentences", () => play(page, "order")));
}

function topicCards(page, { groups, tip }) {
  const helps = tip && groups.flatMap((group) => group.topics).find((topic) => topic.id === tip.topic);
  return el("section", { class: "play-topics" },
    el("h2", {}, "Practise a topic"),
    helps ? el("p", { class: "soft" }, `In your chats, you often make mistakes with ${OFTEN_WRONG[tip.kind] || tip.kind}. This topic helps: `,
      button("plain", () => showTopic(page, helps), helps.title)) : null,
    groups.flatMap((group, number) => [
      el("h3", {}, group.title),
      el("ul", { class: `play-grid kind-${number + 1}` }, group.topics.map((topic) => el("li", {}, button("", () => showTopic(page, topic),
        el("span", { class: "play-sign" }, topic.sign), el("span", { class: "play-part" }, topic.new ? "New" : `${topic.percent}%`),
        el("strong", {}, topic.title), el("span", { class: "soft" }, topic.about), topic.new ? null : bar(topic.percent))))),
    ]));
}

// ---- one topic ----

function showTopic(page, topic) {
  const start = button("primary", () => play(page, "topic", topic.id), "Start: 8 questions");
  const one = topic.parts.length === 1;
  view(page, topic.title, "All topics",
    el("section", { class: "play-topic" },
      el("p", {}, topic.new ? "This topic is new for you." : topic.percent ? `You know ${topic.percent}% of the questions up to your level.` : "You have started this topic. The rules below can help you."), bar(topic.percent),
      el("div", { class: "row" }, start, el("span", { class: "soft" }, one ? "They fit your level." : "They come from all parts and fit your level."))),
    el("section", { class: "play-parts" },
      el("h2", {}, one ? "The rule" : "Read a rule, or practise one part"),
      topic.parts.map((part) => el("details", { open: one },
        el("summary", {}, el("span", { class: "play-name" }, el("strong", {}, part.title), el("span", { class: "soft" }, part.example)),
          el("span", { class: "play-part" }, part.new ? "New" : `${part.known} of ${part.total}`), el("span", { class: "play-mark", title: `Level ${part.level}` }, part.level)),
        rule(part.rule),
        one ? null : button("", () => play(page, "step", part.id), "Practise only this part")))));
  start.focus({ preventScroll: true });
}

// ---- playing ----

async function play(page, kind, name = "") {
  const round = await post("/api/play/start", { kind, name }).catch((error) => error);
  if (round instanceof Error) showProblem(page, round);
  else ask(page, round);
}

function ask(page, round) {
  const { item, results } = round, number = results.length;
  const task = el("p", { class: "play-task", role: "status" });
  const body = el("div", { class: "play-body" });
  const feedback = el("div", { class: "play-feedback", role: "status" });
  const card = el("div", { class: "play-card", tabindex: "-1" }, task, body, feedback);
  const line = steps(results, round.total, true);
  view(page, round.title, "Stop for now", el("div", { class: "play-where" }, line, el("span", { "aria-hidden": "true" }, `${number + 1} of ${round.total}`)), card);
  card.focus({ preventScroll: true });

  let sent = false, reveal;                       // reveal shows the right answer in the question
  const say = (title, text = "") => task.replaceChildren(el("strong", {}, title), text && ` ${text}`);
  // Sends the answer, and then shows what is right and why
  const answer = async (given) => {
    if (sent) return;
    sent = true;
    keys = null;
    const result = await post("/api/play/answer", { round: round.round, number, given }).catch((error) => error);
    if (result instanceof Error) return showProblem(page, result);
    line.children[number].className = result.right ? "right" : "wrong";
    body.querySelector(".give-up")?.remove();
    reveal(result, given);
    explain(page, item, result, feedback, given);
  };
  reveal = GAMES[item.game]({ item, body, say, answer });
}

const giveUp = (answer) => button("plain give-up", () => answer(""), "I don't know");
const right = (word) => el("ins", {}, word), wrong = (word) => el("del", {}, word);

// Buttons for the possible answers. The number keys work too
function offer(options, answer, names = options) {
  const buttons = options.map((option, i) => button("", () => answer(option), el("small", { "aria-hidden": "true" }, String(i + 1)), names[i]));
  keys = (event) => buttons[Number(event.key) - 1]?.click();
  return [buttons, (solution, given) => buttons.forEach((one, i) => {
    one.disabled = true;
    if (options[i] === solution) one.classList.add("is-right");
    else if (options[i] === given) one.classList.add("is-wrong");
  })];
}

// Every game draws its question and returns a function that shows the right answer in it
const GAMES = {
  gap({ item, body, say, answer }) {
    const gap = el("span", { class: "play-gap" }, el("span", { class: "hidden-label" }, "gap"));
    const [buttons, mark] = offer(item.options, answer);
    say("Fill the gap.", "Choose the right answer.");
    fill(body, el("p", { class: "play-sentence" }, item.before, gap, item.after), el("div", { class: "play-options" }, buttons));
    return (result, given) => {
      mark(result.answer, given);
      gap.classList.add("filled");
      fill(gap, result.right ? right(result.answer) : [wrong(given), " ", right(result.answer)]);
    };
  },

  type({ item, body, say, answer }) {
    const input = el("input", { type: "text", class: "play-input", maxlength: 60, autocomplete: "off", autocapitalize: "off", spellcheck: "false", "aria-label": "The missing word" });
    const gap = el("span", {}, input), check = () => (input.value.trim() ? answer(input.value.trim()) : input.focus());
    const checkButton = button("primary", check, "Check");
    input.addEventListener("keydown", (event) => { if (event.key === "Enter" && !event.isComposing) check(); });
    say("Write the word.", `Use the right form of “${item.hint}”.`);
    fill(body, el("p", { class: "play-sentence" }, item.before, gap, item.after), el("div", { class: "row" }, checkButton, giveUp(answer)));
    input.focus({ preventScroll: true });
    return (result, given) => {
      checkButton.remove();
      fill(gap, result.right || !given ? right(result.answer) : [wrong(given), " ", right(result.answer)]);
    };
  },

  pick({ item, body, say, answer }) {
    const [buttons, mark] = offer(item.options, answer);
    say("Which sentence is right?");
    fill(body, el("div", { class: "play-options sentences" }, buttons));
    return (result, given) => mark(result.answer, given);
  },

  judge({ item, body, say, answer }) {
    const sentence = el("p", { class: "play-sentence" }, item.text);
    const [buttons, mark] = offer(["right", "wrong"], answer, ["It is right", "It has a mistake"]);
    say("Right or wrong?", "Read the sentence slowly.");
    fill(body, sentence, el("div", { class: "play-options" }, buttons));
    return (result, given) => {
      mark(result.right ? given : given === "right" ? "wrong" : "right", given);
      fill(sentence, marked(result.marked));
    };
  },

  // First click on the mistake, then choose what is right there
  mistake({ item, body, say, answer }) {
    let tries = 2;
    const mistake = el("span", { class: "play-mistake" }), sentence = el("p", { class: "play-sentence tiles" }), choices = el("div", { class: "play-options" });
    let mark = () => {};
    const words = (text, isMistake) => text.split(/(\s+)/).map((part) => (!part.trim() ? part : el("button", {
      type: "button", class: "play-word",
      onclick(event) {
        if (isMistake) {
          mistake.replaceChildren(wrong(item.trap));
          for (const word of sentence.querySelectorAll("button")) word.disabled = true;
          say("You found it!", "What is right here?");
          const [buttons, show] = offer(item.options, answer);
          mark = show;
          return fill(choices, buttons);
        }
        tries -= 1;
        event.currentTarget.classList.add("is-fine");
        event.currentTarget.disabled = true;
        if (!tries) return answer("");
        say("Find the mistake.", `“${part.replace(/[.,!?]+$/, "")}” is right. Try one more time.`);
      },
    }, part)));

    const [, joined, rest] = item.after.match(/^(\S*)([^]*)$/);           // a full stop right after the mistake is not part of it
    mistake.replaceChildren(...words(item.trap, true));
    fill(sentence, words(item.before, false), mistake, joined, words(rest, false));
    say("Find the mistake.", "Click on the wrong word.");
    fill(choices, giveUp(answer));
    fill(body, sentence, choices);
    return (result, given) => {
      fill(mistake, wrong(item.trap), " ", result.answer === "-" ? null : right(result.answer));
      for (const word of sentence.querySelectorAll("button")) word.replaceWith(word.textContent);
      if (given) mark(result.answer, given);
    };
  },

  // The words move from below into the line, and back with another click
  order({ item, body, say, answer }) {
    const placed = [], start = item.start ? el("span", { class: "play-start-words" }, item.start) : null;
    const line = el("div", { class: "play-line", role: "group", "aria-label": "Your sentence" }), mark = el("span", { class: "play-end" }, item.mark);
    const check = el("button", { type: "button", class: "primary", disabled: true, onclick: () => answer(placed.map((tile) => tile.word).join(" ")) }, "Check");
    const tiles = item.options.map((word) => {
      const tile = { word, place: el("span", { class: "play-place" }) };
      tile.button = button("play-word", (event) => move(tile, event.detail === 0), word);
      tile.place.append(tile.button);
      return tile;
    });
    const draw = () => {
      placed.forEach((tile, i) => { tile.button.textContent = i || start ? tile.word : capital(tile.word); });
      fill(line, start, placed.map((tile) => tile.button), start || placed.length ? mark : null);
      check.disabled = placed.length < tiles.length;
    };
    const move = (tile, withKeys = false) => {
      const at = placed.indexOf(tile);
      if (at < 0) {
        tile.place.style.minWidth = `${tile.button.offsetWidth}px`;           // the other words stay where they are
        placed.push(tile);
      } else {
        placed.splice(at, 1);
        tile.button.textContent = tile.word;
        tile.place.append(tile.button);
      }
      draw();
      if (withKeys) (tiles.find((one) => !placed.includes(one))?.button || check).focus();
    };
    keys = (event) => {
      if (event.key === "Backspace" && placed.length) move(placed.at(-1));
      if (event.key === "Enter" && event.target.localName !== "button" && !check.disabled) check.click();
    };
    say("Put the words in order.", item.mark === "?" ? "Build a question." : "Build a sentence.");
    const buttons = el("div", { class: "row" }, check, giveUp(answer));
    fill(body, line, el("div", { class: "play-words", role: "group", "aria-label": "Words" }, tiles.map((tile) => tile.place)), buttons);
    draw();
    return (result, given) => {
      buttons.remove();
      body.lastChild.remove();
      for (const { button: one } of tiles) one.disabled = true;
      line.classList.add(result.right ? "is-right" : "is-wrong");
      if (!given) line.remove();
      if (!result.right) body.append(el("p", { class: "play-sentence" }, right(result.answer)));
    };
  },
};

function explain(page, item, result, feedback, given) {
  const last = !result.item, isFine = item.game === "judge" && !result.right && result.marked.length === 1;
  const next = button("primary", () => {
    stopSpeaking();
    if (last) showResult(page, result.summary);
    else ask(page, result);
  }, last ? "See my result" : "Next");
  feedback.classList.add(result.right ? "right" : "wrong");
  fill(feedback,
    el("p", {}, el("strong", {}, result.right ? PRAISE[Math.floor(Math.random() * PRAISE.length)] : isFine ? "This sentence is right." : given ? "Not quite." : "No problem."), " ", result.why),
    el("div", { class: "row" }, next, listen(result.sentence, "Listen"),
      result.right ? null : button("small", () => askLumen(item, result), icon("chat"), "Ask Lumen why")),
    el("details", {}, el("summary", {}, `The rule: ${result.topic}`), rule(result.rule)));
  next.focus({ preventScroll: true });
  feedback.scrollIntoView({ block: "nearest" });
}

// Puts a question in the message box of the chat. The user sends it, or changes it first
function askLumen(item, { marked: parts, sentence, why }) {
  const box = $("#message"), [bad, good] = ["removed", "added"].map((name) => parts.find(([kind]) => kind === name)?.[1]);
  const question = item.game === "order" ? (bad ? `Why is this the right word order: “${sentence}” and not “${bad}”?` : `Can you explain the word order in this sentence? ${sentence}`)
    : good && bad ? `Why is it “${good}” and not “${bad}” in this sentence? ${sentence}`
      : good ? `Why do I need “${good}” in this sentence? ${sentence}`
        : bad ? `Why is there no “${bad}” in this sentence? ${sentence}` : `Why is this sentence right? ${sentence}`;
  box.value = `${question}\nThe quiz says: ${why}\nPlease explain it in other words, and give me two more examples.`;
  addEventListener("hashchange", () => box.dispatchEvent(new Event("input")), { once: true });      // now the box can grow
  location.hash = "chat";
}

// ---- the end of a round ----

async function showResult(page, summary) {
  const data = await get("/api/play").catch((error) => error);
  if (data instanceof Error) return showProblem(page, data);
  $("#quiz-badge").hidden = data.today.finished;
  const { kind, name, score, results, missed, level: mine, progress } = summary;
  const total = results.length, share = score / total;
  const names = Object.keys(LEVELS), above = names.indexOf(mine.name) - names.indexOf(mine.chat);     // is the quiz level above the level of the chat?
  const again = () => play(page, kind, name), text = [];
  let title = share === 1 ? "Perfect!" : share >= 0.8 ? "Very good!" : share >= 0.6 ? "Well done!" : share >= 0.4 ? "Good work!" : "That was hard.";
  let main = null;

  if (kind === "check") {
    title = `Your level is ${mine.name}`;
    text.push(LEVELS[mine.name][1], "The questions start here. They get harder when you are ready.");
    main = data.today.finished ? null : button("play-start", () => play(page, "daily"), "Start today's quiz");
  } else {
    if (kind === "mistakes") {
      text.push(data.mistakes ? `${data.mistakes === 1 ? "1 mistake is" : `${data.mistakes} mistakes are`} left.` : "You have no mistakes left.");
    } else if (share < 0.6) text.push("You learn from every mistake. Read the reasons below, and then try them again.");
    if (summary.first_today) text.push(summary.streak > 1 ? `That is ${summary.streak} days in a row!` : "Come back tomorrow for 2 days in a row.");
    if (kind === "topic" || kind === "step") main = button("play-start", again, "8 more questions");
    if (kind === "order") main = button("play-start", again, "8 more sentences");
    if (data.mistakes && (missed.length || kind === "mistakes")) {
      const practise = button(main ? "" : "play-start", () => play(page, "mistakes"), kind === "mistakes" ? "Try them again" : "Practise my mistakes");
      main = main ? [main, practise] : practise;
    }
  }
  if (summary.change > 0) text.push(`Your level went up. You are now at ${mine.name}!`);
  if (summary.change < 0) text.push(`You get questions for ${mine.name} now, so you can build up again.`);

  view(page, summary.title, null,
    el("section", { class: "play-today result" },
      kind === "check" ? null : el("p", { class: "play-score" }, el("strong", {}, String(score)), ` of ${total} right`),
      steps(results), el("h2", { tabindex: "-1" }, title), text.map((line) => el("p", {}, line)),
      progress?.after ? el("div", { class: "play-grows" }, el("p", {}, progress.title, el("strong", {}, progress.after > progress.before ? `${progress.before}% → ${progress.after}%` : `${progress.after}%`)),
        bar(progress.after, progress.before)) : null,
      el("div", { class: "row" }, main, button("", () => drawQuiz(page), "Back to the quiz page"))),
    (kind === "check" ? above : summary.change * above > 0) ? chatLevel(mine) : null,
    missed.length ? el("section", { class: "play-list" }, el("h2", {}, missed.length === 1 ? "Look at this again" : "Look at these again"),
      el("ul", {}, missed.map((item) => el("li", {}, el("p", {}, marked(item.marked), " ", listen(item.sentence)), el("p", { class: "soft" }, item.why))))) : null);
  $("h2", page).focus({ preventScroll: true });
}

// The level of the chat is its own setting. Lumen only changes it when the user says so
function chatLevel(mine) {
  const box = el("div", { class: "play-note" }, el("p", {}, `In the chat, Lumen speaks English for ${mine.chat}.`),
    button("small", async () => {
      const saved = await put("/api/settings", { level: mine.name }).catch((error) => error);
      if (!(saved instanceof Error)) state.settings = saved;
      fill(box, el("p", {}, saved instanceof Error ? saved.message : `Done. Lumen speaks English for ${mine.name} in the chat now.`));
    }, `Use ${mine.name} in the chat too`));
  return box;
}
