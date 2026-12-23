// The Cards page: ten words of the day. A click turns a card to its English meaning. The Chinese needs one more click,
// so nobody reads it before trying to understand the English.
import { get, post } from "./api.js";
import { el, icon } from "./dom.js";
import { state, tell } from "./state.js";
import { speak } from "./voice.js";

const listen = (text, label) => el("button", { type: "button", class: "listen", "aria-label": label, title: "Listen", onclick: () => speak(text, state.settings) }, icon("sound"));

// Marks the word of the card in its example sentence. It can look different there, so this takes the place that starts with
// the most letters of the word: "carry" finds "carried", and "forgive" finds "forgave"
function withMark(sentence, word) {
  const text = sentence.toLowerCase();
  let best = 0, from = 0;
  for (const { index } of text.matchAll(/\b[a-z]/g)) {
    let same = 0;
    while (same < word.length && text[index + same] === word[same].toLowerCase()) same++;
    if (same > best) [best, from] = [same, index];
  }
  if (best < word.length / 2) return [sentence];
  const end = from + best + text.slice(from + best).match(/^[a-z]*/)[0].length;
  return [sentence.slice(0, from), el("mark", {}, sentence.slice(from, end)), sentence.slice(end)];
}

function saveButton(card) {
  const done = () => el("span", { class: "soft" }, "In my words");
  if (card.saved) return done();
  const button = el("button", {
    type: "button", class: "small", "aria-label": `Save “${card.word}” to my words`,
    async onclick() {
      const next = button.nextElementSibling;
      button.disabled = true;
      try {
        await post("/api/daily/save", { word: card.word });
        button.replaceWith(done());
        if (document.activeElement === document.body) next.focus();        // so people who use the keyboard stay on the card
        tell("coach");
      } catch (error) {
        button.disabled = false;
        button.title = error.message;
        button.lastChild.textContent = "Try again";
      }
    },
  }, icon("plus"), "Save");
  return button;
}

function drawCard(card) {
  const chinese = el("div", { class: "card-chinese", lang: "zh-Hans", hidden: true }, el("p", {}, card.chinese), el("p", {}, card.example_chinese));
  const showChinese = (shown) => {
    chinese.hidden = !shown;
    chineseButton.textContent = shown ? "Hide Chinese" : "Show Chinese";
    chineseButton.setAttribute("aria-expanded", shown);
  };
  const chineseButton = el("button", { type: "button", class: "small", "aria-expanded": "false", onclick: () => showChinese(chinese.hidden) }, "Show Chinese");

  const front = el("div", { class: "card-side front" },
    el("button", { type: "button", class: "card-word", "aria-label": `${card.word}, ${card.part}. Turn the card`, onclick: () => turn(true) },
      el("span", { class: "card-list" }, card.list === "IELTS" ? "IELTS" : `Level ${card.list}`),
      el("strong", {}, card.word),
      el("span", {}, [card.part, card.sound].filter(Boolean).join("  ")),
      el("span", { class: "card-hint" }, "What does it mean?")),
    listen(card.word, `Listen to ${card.word}`));
  const back = el("div", { class: "card-side back", tabindex: "-1", inert: true, onclick: (event) => { if (!event.target.closest("button")) turn(false); } },
    el("p", { class: "card-name" }, el("strong", {}, card.word), " ", el("em", {}, card.part)),
    el("p", { class: "card-meaning" }, card.meaning),
    el("p", { class: "card-example" }, withMark(card.example, card.word)),
    chinese,
    el("div", { class: "card-buttons" }, chineseButton, saveButton(card),
      el("button", { type: "button", class: "small", onclick: () => turn(false) }, "Turn back")),
    listen(card.example, "Listen to the example"));
  const node = el("li", { class: `card${card.list === "IELTS" ? " exam" : ""}` }, el("div", { class: "card-turn" }, front, back));

  function turn(over) {
    node.classList.toggle("over", over);
    front.inert = over;                        // the side that nobody sees can't be clicked or read aloud
    back.inert = !over;
    (over ? back : front.firstChild).focus({ preventScroll: true });
    if (!over) showChinese(false);             // so the next try starts with English again
  }
  return node;
}

export async function drawCards(page) {
  const today = await get("/api/daily").catch((error) => error);
  if (today instanceof Error) return page.replaceChildren(el("div", { class: "problem" }, today.message));
  const exam = today.cards.filter((card) => card.list === "IELTS").length;
  page.replaceChildren(
    el("header", { class: "page-head" }, el("h1", {}, "Words of the day"), el("span", { class: "soft" }, today.day)),
    el("p", { class: "lead" }, `${today.cards.length - exam} words for your level (${today.level}) and ${exam} words for IELTS. Say what a word means, then click the card to check. New cards come tomorrow.`),
    el("ul", { class: "cards" }, today.cards.map(drawCard)));
}
