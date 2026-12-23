// The Quiz page: the quiz of the day, the level map and the two games.
import { get, post, put } from "./api.js";
import { $, el, fill, icon } from "./dom.js";
import { state } from "./state.js";
import { speak, stopSpeaking } from "./voice.js";

const LEVELS = {
  A2: ["Elementary", "You can talk about simple, everyday things."],
  B1: ["Intermediate", "You can talk about your plans, your past and your opinions."],
  B2: ["Upper intermediate", "You can talk about many topics in detail."],
  C1: ["Advanced", "You can use English easily for study and work."],
};
// How the kinds of mistakes from the chats are called in a sentence
const FOCUS = {
  "verb tense": "verb tenses", "verb form": "verb forms", "a / an / the": "a, an and the", preposition: "prepositions",
  "word choice": "choosing the right word", spelling: "spelling", "word order": "word order", "missing word": "missing words",
  "singular / plural": "singular and plural",
};
const PRAISE = ["Right!", "Well done!", "Yes!", "Exactly!"];
const TICK = "M4 13c2 1.500 3.500 3.500 5 6c2.500-6 5.500-10.500 11-14.500";
const STAR = "M12 3.500l2.600 5.400 5.900.8-4.300 4.100 1 5.900-5.200-2.900-5.200 2.900 1-5.900L3.500 9.700l5.900-.8z";
const LOCK = "M7 11V8a5 5 0 0 1 10 0v3M5.500 11h13v9h-13z";

const shown = (word) => (word === "-" ? "no word" : word);
const days = (count) => (count === 1 ? "1 day" : `${count} days`);
const inDay = (iso, options) => new Intl.DateTimeFormat("en-GB", options).format(new Date(`${iso}T12:00`));

function shape(path, name) {
  const svg = document.createElementNS("http://www.w3.org/2000/svg", "svg");
  const line = document.createElementNS("http://www.w3.org/2000/svg", "path");
  svg.setAttribute("viewBox", "0 0 24 24");
  svg.setAttribute("aria-hidden", "true");
  svg.setAttribute("class", name);
  line.setAttribute("d", path);
  line.setAttribute("pathLength", "1");
  svg.append(line);
  return svg;
}
const stars = (count, name = "") => el("span", { class: `play-stars ${name}`, role: "img", "aria-label": `${count} of 3 stars` },
  [1, 2, 3].map((number) => shape(STAR, number <= count ? "star won" : "star")));

// The examples in a rule stand out from the explanation
const rule = (lines) => lines.map((line) => el("p", {},
  line.split(/(“[^”]*”)/).filter(Boolean).map((part) => (part.startsWith("“") ? el("q", {}, part.slice(1, -1)) : part))));

let keys = null;                 // what the number keys do at the moment
document.addEventListener("keydown", (event) => {
  if (state.page === "quiz" && !event.ctrlKey && !event.altKey && !event.metaKey && !event.target.closest("input, textarea, select")) keys?.(event);
});

// Every view of this page has a title, and most of them have a button that leads back
function view(page, title, back, ...content) {
  keys = null;
  dayOnPage = "";
  fill(page, el("header", { class: "page-head" }, el("h1", {}, title),
    back ? el("button", { type: "button", class: "small", onclick: () => drawQuiz(page) }, back) : null), ...content);
  page.scrollTop = 0;
}

function showProblem(page, error) {
  view(page, "Quiz", "", el("div", { class: "problem" }, error.message,
    el("button", { type: "button", class: "small", onclick: () => drawQuiz(page) }, "Try again")));
}

// ---- the first page ----

let dayOnPage = "";              // the date on the first page while it is open

export async function drawQuiz(page) {
  stopSpeaking();
  const data = await get("/api/play").catch((error) => error);
  if (data instanceof Error) showProblem(page, data);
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
  $("#quiz-badge").hidden = data.today.finished;
  view(page, "Quiz", "", data.level.checked ? [today(page, data), level(page, data, message), map(page, data)] : firstTime(page));
  dayOnPage = data.today.date;
}

function firstTime(page) {
  return el("section", { class: "play-board" },
    el("div", {},
      el("h2", {}, "First, let's find your level"),
      el("p", {}, "Answer 12 short questions. They get easier or harder until they fit you. It takes about 5 minutes."),
      el("p", {}, "Mistakes are fine. They show Lumen where to start."),
      el("button", { type: "button", class: "play-start", onclick: () => play(page, "check") }, "Find my level"),
      el("p", { class: "play-choose" }, "Do you know your level already?"),
      el("div", { class: "row" }, Object.entries(LEVELS).map(([name, [title]]) => el("button", {
        type: "button", class: "play-pick", onclick: () => setLevel(page, { level: name }),
      }, el("strong", {}, name), ` ${title}`)))));
}

function today(page, { today: quiz, streak, days: played, focus }) {
  const topics = focus.slice(0, 2).map((kind) => FOCUS[kind] || kind).join(" and ");
  const text = quiz.finished ? [
    el("p", {}, `Done for today: ${quiz.score} of ${quiz.total} right. The next quiz comes tomorrow.`),
    el("p", {}, "Do you want to play more? Choose a step on your map."),
  ] : [
    el("p", {}, `${quiz.total} questions for your level, about 5 minutes.`),
    topics ? el("p", {}, `Some are about ${topics}, because you often get this wrong in your chats.`) : null,
    el("button", { type: "button", class: "play-start", onclick: () => play(page, "daily") },
      quiz.answered ? `Continue: question ${quiz.answered + 1} of ${quiz.total}` : "Start"),
  ];
  return el("section", { class: "play-board", "aria-label": "Today's quiz" },
    el("div", { class: "play-today" },
      el("p", { class: "play-date", "aria-hidden": "true" }, el("span", {}, inDay(quiz.date, { weekday: "long" })),
        el("strong", {}, inDay(quiz.date, { day: "numeric" })), el("span", {}, inDay(quiz.date, { month: "long" }))),
      el("div", {}, el("h2", {}, "Today's quiz"), text)),
    calendar(quiz.date, played, streak),
    quiz.finished && quiz.missed.length ? el("details", { class: "play-again" },
      el("summary", {}, quiz.missed.length === 1 ? "Look at your mistake again" : "Look at your mistakes again"), missed(quiz.missed)) : null);
}

// The month, with a teacher's tick on every day you played
function calendar(date, played, streak, isNew = false) {
  const [year, month, now] = date.split("-").map(Number);
  const before = (new Date(year, month - 1, 1).getDay() + 6) % 7;             // the week starts on Monday
  const cells = [..."MTWTFSS"].map((letter) => el("span", { class: "weekday" }, letter));
  for (let day = 1; day <= new Date(year, month, 0).getDate(); day++) {
    const done = played.includes(`${date.slice(0, 8)}${String(day).padStart(2, "0")}`);
    const cell = el("span", { class: ["day", done && "done", day === now && "now", day === now && isNew && "new"].filter(Boolean).join(" ") }, String(day),
      done ? shape(TICK, "tick") : null);
    if (day === 1) cell.style.gridColumnStart = before + 1;
    cells.push(cell);
  }
  return el("div", { class: "play-streak" },
    el("p", {}, streak ? [el("strong", {}, String(streak)), streak === 1 ? " day in a row" : " days in a row"] : "Play today to start a streak"),
    el("div", { class: "play-month", role: "img", "aria-label": `${inDay(date, { month: "long" })}: you played on ${days(played.length)}` }, cells));
}

function level(page, { level: mine }, message) {
  const marker = el("i", {});
  marker.style.left = `${mine.place * 100}%`;
  return el("section", { class: "play-level" },
    el("h2", {}, `Your level: ${mine.name}`, el("span", {}, LEVELS[mine.name][0])),
    el("div", { class: "play-ruler", role: "img", "aria-label": `A line from A2 to C1. You are at ${mine.name}` },
      marker, Object.keys(LEVELS).map((name) => el("span", { class: name === mine.name ? "now" : "" }, name))),
    el("p", { class: "soft", role: "status" }, message || "It moves with your answers, and the next questions follow it."),
    el("div", { class: "row" },
      el("button", { type: "button", class: "small", onclick: () => setLevel(page, { change: "harder" }) }, "Too easy"),
      el("button", { type: "button", class: "small", onclick: () => setLevel(page, { change: "easier" }) }, "Too hard"),
      el("button", { type: "button", class: "small", onclick: () => play(page, "check") }, "Check my level again")));
}

async function setLevel(page, change) {
  const data = await post("/api/play/level", change).catch((error) => error);
  if (data instanceof Error) return showProblem(page, data);
  showHome(page, data, change.change ? `OK. The next questions will be a little ${change.change}.` : "");
}

// ---- the level map ----

function map(page, { path, now, level: mine }) {
  const place = Object.keys(LEVELS).indexOf(mine.name);
  return el("section", { class: "play-map" },
    el("h2", {}, "Your map"),
    el("p", { class: "soft" }, "Each step is one grammar topic. One star opens the next step."),
    path.map(({ level: name, steps }, number) => {
      const done = steps.filter((step) => step.stars).length;
      return el("details", { open: number === place || steps.some((step) => step.id === now) },
        el("summary", {}, el("strong", {}, name), ` ${LEVELS[name][0]}`,
          el("span", {}, `${done} of ${steps.length} steps done${number < place ? ", below your level" : number > place ? ", above your level" : ""}`)),
        el("ol", { class: "play-steps" }, steps.map((step, i) => {
          const kind = step.id === now ? "next" : step.stars ? "done" : step.open ? "open" : "locked";
          const inside = [
            el("span", { class: "play-stone" }, kind === "locked" ? shape(LOCK, "lock") : kind === "done" ? shape(TICK, "tick") : String(i + 1)),
            el("span", { class: "play-name" }, step.title, step.stars ? stars(step.stars) : kind === "next" ? el("b", {}, "Play") : null),
          ];
          return el("li", { class: kind }, step.open
            ? el("button", { type: "button", onclick: () => showRule(page, step) }, inside)
            : el("div", { title: "Finish the step before it first" }, inside, el("span", { class: "hidden-label" }, "locked")));
        })));
    }));
}

function showRule(page, step) {
  const start = el("button", { type: "button", class: "primary", onclick: () => play(page, "step", step.id) }, "Start: 8 questions");
  view(page, step.title, "Back", el("div", { class: "play-card" },
    el("p", { class: "play-task" }, el("strong", {}, "The rule"), step.stars ? stars(step.stars) : null),
    el("div", { class: "play-rule" }, rule(step.rule)),
    el("div", { class: "row" }, start, el("span", { class: "soft" }, "8 right = 3 stars, 6 = 2 stars, 5 = 1 star"))));
  start.focus();
}

// ---- playing ----

async function play(page, kind, step = "") {
  const round = await post("/api/play/start", { kind, step }).catch((error) => error);
  if (round instanceof Error) showProblem(page, round);
  else ask(page, round);
}

const titleOf = (kind, step) => (kind === "daily" ? "Today's quiz" : kind === "check" ? "What is your level?" : step.title);

function ask(page, round) {
  const { item, results } = round, number = results.length;
  const name = item.game === "mistake" ? "Find the mistake" : "Fill the gap";
  const sentence = el("p", { class: "play-sentence" });
  const task = el("p", { class: "play-task", role: "status" });
  const choices = el("div", { class: "play-options" });
  const feedback = el("div", { class: "play-feedback", role: "status" });
  const card = el("div", { class: "play-card", tabindex: "-1" }, task, sentence, choices, feedback);
  const dots = el("div", { class: "play-dots", role: "img", "aria-label": `Question ${number + 1} of ${round.total}` },
    Array.from({ length: round.total }, (_, i) => el("i", { class: i === number ? "now" : i > number ? "" : results[i] ? "right" : "wrong" })));
  view(page, titleOf(round.kind, round.step), "Stop for now", dots, card);
  card.focus({ preventScroll: true });

  const say = (text = "") => task.replaceChildren(el("strong", {}, name), text);
  let sent = false, reveal;                       // reveal shows the right answer in the sentence
  // Sends the answer, and then shows what is right and why
  const answer = async (given, show = reveal) => {
    if (sent) return;
    sent = true;
    keys = null;
    const result = await post("/api/play/answer", { round: round.round, number, given }).catch((error) => error);
    if (result instanceof Error) return showProblem(page, result);
    dots.children[number].className = result.right ? "right" : "wrong";
    giveUp?.remove();
    show(result, given);
    say();
    explain(page, item, given, result, feedback);
  };
  const giveUp = round.kind === "check" || item.game === "type"
    ? el("button", { type: "button", class: "plain", onclick: () => answer("") }, "I don't know") : null;

  // Buttons for the possible answers. The number keys work too
  const offer = () => {
    const buttons = item.options.map((option, i) => el("button", {
      type: "button",
      onclick: () => answer(option, (result, given) => {
        buttons.forEach((button, j) => {
          button.disabled = true;
          if (item.options[j] === result.answer) button.classList.add("is-right");
          else if (j === i) button.classList.add("is-wrong");
        });
        reveal(result, given);
      }),
    }, el("small", { "aria-hidden": "true" }, String(i + 1)), option === "-" ? el("em", {}, shown(option)) : option));
    fill(choices, buttons, giveUp);
    keys = (event) => buttons[Number(event.key) - 1]?.click();
  };

  if (item.game === "mistake") {
    reveal = findTheMistake({ item, sentence, choices, giveUp, say, answer, offer });
    return;
  }
  const gap = el("span", { class: "play-gap" }, el("span", { class: "hidden-label" }, "gap"));
  fill(sentence, item.before, gap, item.after);
  reveal = (result, given = "") => {
    const right = el("ins", {}, shown(result.answer));
    gap.classList.add("filled");
    fill(gap, result.right || !given ? right : [el("del", {}, shown(given)), " ", right]);
    if (item.game === "type") choices.replaceChildren();
  };
  if (item.game === "gap") {
    say(item.options.includes("-") ? " Choose the right word, or “no word”." : " Choose the right answer.");
    return offer();
  }
  const input = el("input", { type: "text", class: "play-input", maxlength: 60, autocomplete: "off", autocapitalize: "off", spellcheck: "false", "aria-label": "The missing word" });
  const check = () => (input.value.trim() ? answer(input.value.trim()) : input.focus());
  input.addEventListener("keydown", (event) => { if (event.key === "Enter" && !event.isComposing) check(); });
  gap.classList.add("filled");
  gap.replaceChildren(input);
  say(` Write the right form of “${item.hint}”.`);
  fill(choices, el("button", { type: "button", class: "primary", onclick: check }, "Check"), giveUp);
  input.focus();
}

// First click on the mistake, then choose what is right there
function findTheMistake({ item, sentence, choices, giveUp, say, answer, offer }) {
  let tries = 2, found = false;
  const mistake = el("span", { class: "play-mistake" });
  const words = (text, isMistake) => text.split(/(\s+)/).map((part) => (!part.trim() ? part : el("button", {
    type: "button", class: "play-word",
    onclick(event) {
      if (isMistake) {
        found = true;
        mistake.replaceChildren(el("del", {}, item.trap));
        for (const button of sentence.querySelectorAll("button")) button.disabled = true;
        say(" You found it! What is right here?");
        return offer();
      }
      tries -= 1;
      event.currentTarget.classList.add("is-fine");
      event.currentTarget.disabled = true;
      if (!tries) return answer("");
      say(` “${part.replace(/[.,!?]+$/, "")}” is right. Try one more time.`);
    },
  }, part)));

  const [, joined, rest] = item.after.match(/^(\S*)([^]*)$/);           // a full stop right after the mistake is not part of it
  mistake.replaceChildren(...words(item.trap, true));
  sentence.classList.add("tiles");
  fill(sentence, words(item.before, false), mistake, joined, words(rest, false));
  say(" Something is wrong here. Click on it.");
  fill(choices, giveUp);
  return (result) => {
    fill(mistake, el("del", {}, item.trap), " ", el("ins", {}, shown(result.answer)));
    for (const button of sentence.querySelectorAll("button")) button.replaceWith(button.textContent);
    if (!found) choices.replaceChildren();
  };
}

function explain(page, item, given, result, feedback) {
  const last = !result.item;
  const wrong = item.game === "mistake" ? item.trap : given;
  const next = el("button", {
    type: "button", class: "primary",
    onclick() {
      stopSpeaking();
      if (last) showResult(page, result.summary);
      else ask(page, result);
    },
  }, last ? "See my result" : "Next");
  feedback.classList.add(result.right ? "right" : "wrong");
  fill(feedback,
    el("p", {}, el("strong", {}, result.right ? PRAISE[Math.floor(Math.random() * PRAISE.length)] : "Not quite."), " ", result.why),
    el("div", { class: "row" }, next,
      el("button", { type: "button", class: "small", onclick: () => speak(result.sentence, state.settings) }, icon("sound"), "Listen"),
      wrong && wrong !== result.answer ? el("button", { type: "button", class: "small", onclick: () => askLumen(result, wrong) }, icon("chat"), "Ask Lumen why") : null),
    el("details", {}, el("summary", {}, `The rule: ${result.topic}`), el("div", { class: "play-rule" }, rule(result.rule))));
  next.focus({ preventScroll: true });
  feedback.scrollIntoView({ block: "nearest" });
}

// Puts a question in the message box of the chat. The user sends it, or changes it first
function askLumen({ sentence, answer, why }, wrong) {
  const box = $("#message"), say = (word) => (word === "-" ? "nothing" : `“${word}”`);
  box.value = `Why is it ${say(answer)} and not ${say(wrong)} in this sentence? ${sentence}\nThe quiz says: ${why}\nPlease explain it in other words, and give me two more examples.`;
  addEventListener("hashchange", () => box.dispatchEvent(new Event("input")), { once: true });      // now the box can grow
  location.hash = "chat";
}

// ---- the end of a round ----

const missed = (items) => el("ul", { class: "play-missed" }, items.map((item) => el("li", {},
  el("p", {}, item.before, item.given ? [el("del", {}, shown(item.given)), " "] : null, el("ins", {}, shown(item.answer)), item.after,
    " ", el("button", { type: "button", class: "small", "aria-label": "Listen to the right sentence", onclick: () => speak(item.sentence, state.settings) }, icon("sound"))),
  el("p", { class: "soft" }, item.why))));

async function showResult(page, summary) {
  const data = await get("/api/play").catch((error) => error);
  if (data instanceof Error) return showProblem(page, data);
  $("#quiz-badge").hidden = data.today.finished;
  const { kind, score, total, level: mine } = summary;
  const steps = data.path.flatMap((one) => one.steps);
  const nextStep = steps.find((step) => step.id === data.now), thisStep = steps.find((step) => step.id === summary.step);
  const share = score / total, one = summary.missed.length === 1;
  const names = Object.keys(LEVELS), above = names.indexOf(mine.name) - names.indexOf(mine.chat);     // is the quiz level above the level of the chat?
  let title, text, buttons;

  if (kind === "check") {
    title = `Your level is ${mine.name}`;
    text = [LEVELS[mine.name][1], "The questions start here. They get harder when you are ready."];
    buttons = [el("button", { type: "button", class: "play-start", onclick: () => drawQuiz(page) }, "Go to today's quiz")];
  } else if (kind === "step") {
    title = ["Not yet", "You did it!", "Very good!", "Perfect!"][summary.stars];
    text = [`${score} of ${total} right.`, summary.stars ? null : "Read the rule once more, and try again. You need 5 right answers for a star."];
    const again = el("button", { type: "button", class: summary.stars && nextStep ? "" : "play-start", onclick: () => showRule(page, thisStep) }, "Play it again");
    buttons = [summary.stars && nextStep ? el("button", { type: "button", class: "play-start", onclick: () => showRule(page, nextStep) }, `Next step: ${nextStep.title}`) : null, again];
  } else {
    title = `${score} of ${total} right`;
    text = [share >= 0.9 ? "Excellent!" : share >= 0.7 ? "Well done!" : share >= 0.5 ? "Good work. You learn from every mistake."
      : "That was hard today. The next questions will be a little easier."];
    buttons = [nextStep ? el("button", { type: "button", class: "play-start", onclick: () => showRule(page, nextStep) }, `Play on: ${nextStep.title}`) : null];
  }
  if (summary.change > 0) text.push(`Your level went up. You are now at ${mine.name}!`);
  if (summary.change < 0) text.push(`You get questions for ${mine.name} now, so you can build up again.`);

  view(page, titleOf(kind, thisStep), "",
    el("section", { class: "play-board" },
      el("div", {}, kind === "step" ? stars(summary.stars, "big") : null, el("h2", { tabindex: "-1" }, title), text.filter(Boolean).map((line) => el("p", {}, line)),
        el("div", { class: "row" }, buttons)),
      calendar(data.today.date, data.days, summary.streak, summary.first_today)),
    (kind === "check" ? above : summary.change * above > 0) ? chatLevel(mine) : null,
    summary.missed.length ? el("section", { class: "play-list" }, el("h2", {}, one ? "Your mistake" : "Your mistakes"), missed(summary.missed),
      kind === "daily" ? el("p", { class: "soft" }, one ? "This question comes back on another day." : "These questions come back on another day.") : null) : null,
    el("p", {}, el("button", { type: "button", onclick: () => drawQuiz(page) }, "Back to the quiz page")));
  $("h2", page).focus({ preventScroll: true });
}

// The level of the chat is its own setting. Lumen only changes it when the user says so
function chatLevel(mine) {
  const box = el("div", { class: "play-note" }, el("p", {}, `In the chat, Lumen speaks English for ${mine.chat}.`),
    el("button", {
      type: "button", class: "small",
      async onclick() {
        const saved = await put("/api/settings", { level: mine.name }).catch((error) => error);
        if (!(saved instanceof Error)) state.settings = saved;
        fill(box, el("p", {}, saved instanceof Error ? saved.message : `Done. Lumen speaks English for ${mine.name} in the chat now.`));
      },
    }, `Use ${mine.name} in the chat too`));
  return box;
}
