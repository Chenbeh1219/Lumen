// Starts the page and switches between its parts.
import { get, OLD, VERSION } from "./api.js";
import { drawCards } from "./cards.js";
import { drawList, show as showTalk, startNew } from "./chat.js";
import { drawCoach } from "./coach.js";
import { drawDictionary } from "./dictionary.js";
import { $ } from "./dom.js";
import { drawQuiz, drawQuizBadge } from "./quiz.js";
import { drawSettings, loadSettings } from "./settings.js";
import { on, state } from "./state.js";
import { drawWords } from "./words.js";
import { drawWriting } from "./writing.js";

const PAGES = ["chat", "speak", "write", "quiz", "dictionary", "cards", "words", "settings"];
let quizNext = false;

function go() {
  const name = location.hash.slice(1);
  state.page = PAGES.includes(name) ? name : "chat";
  for (const view of document.querySelectorAll("[data-view]")) view.hidden = !view.dataset.view.split(" ").includes(state.page);
  for (const button of document.querySelectorAll("[data-page]")) {
    if (button.dataset.page === state.page) button.setAttribute("aria-current", "page");
    else button.removeAttribute("aria-current");
  }
  const page = $(`[data-view="${state.page}"]`);
  showTalk();                                  // also stops the voice when leaving a talk
  if (state.page === "write") drawWriting(page);
  if (state.page === "quiz") drawQuiz(page);
  if (state.page === "dictionary") drawDictionary(page);
  if (state.page === "cards") drawCards(page);
  if (state.page === "words") drawWords(page, quizNext);
  if (state.page === "settings") drawSettings(page);
  quizNext = false;
}

on("quiz", () => {
  quizNext = true;
  if (state.page === "words") go();
  else location.hash = "words";
});

// ---- is the AI ready? ----

const notice = $("#notice");
let asking = false;

async function watchStatus() {
  if (asking) return;
  asking = true;
  for (;;) {
    const status = await get("/api/status").catch(() => null);
    const text = !status ? "Lumen is not running. Start it again, then reload this page."
      : status.version !== VERSION ? OLD
      : !status.running ? "The local AI is not running. Open Ollama from the Start menu. I'll notice when it's ready."
      : !status.model_ready ? `The AI model is not on this PC yet. In a terminal, run: ollama pull ${status.model}`
      : !status.awake ? "Waking up the AI. The first answer can take a moment."
      : "";
    notice.textContent = text;
    notice.hidden = !text;
    if (!text) break;
    await new Promise((resolve) => setTimeout(resolve, 3000));
  }
  asking = false;
}
on("status", watchStatus);

// ---- start ----

for (const button of document.querySelectorAll("[data-page]")) {
  button.addEventListener("click", () => {
    if (state.page === button.dataset.page) go();
    else location.hash = button.dataset.page;
  });
}
$("#new-chat").addEventListener("click", () => startNew("chat"));
addEventListener("hashchange", go);

loadSettings().catch(() => {}).finally(() => {
  go();
  drawList();
  drawCoach();
  drawQuizBadge();
  watchStatus();
});
