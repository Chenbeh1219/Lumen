// The coach panel on the right, and the small window that saves a selected word.
import { get, post } from "./api.js";
import { $, el, fill, icon } from "./dom.js";
import { state, on, tell } from "./state.js";
import { speak } from "./voice.js";

export async function drawCoach() {
  const data = await get("/api/coach").catch(() => null);
  if (!data) return;
  const badge = $("#due-badge");
  badge.hidden = !data.due;
  badge.textContent = data.due;
  badge.title = "Words to review";
  fill($("#coach-body"),
    el("section", {}, el("h3", {}, "Your last mistakes"),
      data.mistakes.length
        ? el("ul", {}, data.mistakes.map((item) => el("li", {},
            item.wrong ? el("del", {}, item.wrong) : null, item.right ? el("ins", {}, item.right) : null,
            el("p", {}, item.why))))
        : el("p", { class: "soft" }, "Write or say something in English. Your corrections will be collected here.")),
    data.weak_points.length
      ? el("section", {}, el("h3", {}, "What to practise"),
          el("ul", {}, data.weak_points.map((item) => el("li", { class: "bar" },
            el("span", {}, item.kind), el("span", { class: "soft" }, item.times === 1 ? "1 mistake" : `${item.times} mistakes`)))))
      : null,
    el("section", {}, el("h3", {}, "My words"),
      data.words.length
        ? el("ul", {}, data.words.map((item) => el("li", {}, el("strong", {}, item.word), el("p", {}, item.meaning))))
        : el("p", { class: "soft" }, "Select a word in any answer to save it."),
      data.due ? el("p", { class: "review" }, el("button", { type: "button", class: "primary", onclick: () => tell("quiz") },
        `Review ${data.due} ${data.due === 1 ? "word" : "words"}`)) : null));
}
on("coach", drawCoach);

// On narrow windows the panel slides in over the page
const panel = $("#coach"), toggle = $("#coach-toggle");
function slide(isOpen) {
  panel.classList.toggle("open", isOpen);
  toggle.setAttribute("aria-expanded", isOpen);
}
toggle.addEventListener("click", () => slide(true));
$("#coach-close").addEventListener("click", () => { slide(false); toggle.focus(); });
document.addEventListener("pointerdown", (event) => { if (!event.target.closest("#coach, #coach-toggle, #pop")) slide(false); });
document.addEventListener("keydown", (event) => { if (event.key === "Escape") slide(false); });

// ---- select a word to save it ----

const pop = $("#pop");
const hide = () => { pop.hidden = true; };

function selectedWord() {
  const selection = getSelection();
  const text = selection.toString().trim().replace(/^[^a-z]+|[^a-z]+$/gi, "");
  if (!/^[a-z][a-z' -]{1,38}$/i.test(text) || text.split(/\s+/).length > 4 || !selection.rangeCount) return null;
  const parent = selection.anchorNode?.parentElement;
  return parent?.closest(".bubble, .fix, .marked, .result, .coach li") ? { text, box: selection.getRangeAt(0).getBoundingClientRect() } : null;
}

function showPop({ text, box }) {
  const status = el("p", { class: "soft" });
  pop.replaceChildren(el("div", { class: "row" },
    el("button", {
      type: "button", class: "small",
      async onclick(event) {
        event.currentTarget.disabled = true;
        status.textContent = "Looking up the meaning…";
        try {
          const saved = await post("/api/words", { word: text });
          status.textContent = `${saved.already ? "Already saved" : "Saved"}. ${saved.meaning}`;
          tell("coach");
        } catch (error) {
          status.textContent = error.message;
        }
      },
    }, icon("plus"), `Save “${text}”`),
    el("button", { type: "button", class: "small", onclick: () => speak(text, state.settings) }, icon("sound"), "Listen")), status);
  pop.hidden = false;
  pop.style.left = `${Math.max(8, Math.min(box.left, innerWidth - pop.offsetWidth - 8))}px`;
  pop.style.top = box.bottom + pop.offsetHeight + 60 < innerHeight ? `${box.bottom + 8}px` : `${Math.max(8, box.top - pop.offsetHeight - 50)}px`;
}

document.addEventListener("pointerup", (event) => {
  if (pop.contains(event.target)) return;
  if (event.target.closest("button")) return hide();
  setTimeout(() => {                         // the selection is final after the click
    const word = selectedWord();
    if (word) showPop(word);
    else hide();
  });
});
document.addEventListener("keydown", (event) => { if (event.key === "Escape") hide(); });
document.addEventListener("scroll", hide, true);
