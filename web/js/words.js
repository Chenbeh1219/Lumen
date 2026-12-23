// The Words page: saved words and the quiz.
import { get, post, remove } from "./api.js";
import { el, icon } from "./dom.js";
import { state, tell } from "./state.js";
import { speak } from "./voice.js";

const when = (due) => {
  const days = Math.ceil((due * 1000 - Date.now()) / 86400000);
  return due * 1000 <= Date.now() ? "Review now" : days <= 1 ? "Review soon" : `Review in ${days} days`;
};

export async function drawWords(page, startQuiz = false) {
  if (startQuiz) return quiz(page);
  const data = await get("/api/words").catch((error) => error);
  if (data instanceof Error) return page.replaceChildren(el("div", { class: "problem" }, data.message));

  const input = el("input", { type: "text", maxlength: 40, placeholder: "Add a word or phrase, like “look forward to”", "aria-label": "New word" });
  const button = el("button", { type: "submit", class: "primary" }, "Add");
  const status = el("p", { class: "soft", role: "status" });
  const add = async (event) => {
    event.preventDefault();
    if (!input.value.trim()) return input.focus();
    button.disabled = true;
    status.textContent = "Looking up the meaning…";
    try {
      const saved = await post("/api/words", { word: input.value });
      tell("coach");
      if (!saved.already) return drawWords(page);
      status.textContent = `“${saved.word}” is already in your list.`;
    } catch (error) {
      status.textContent = error.message;
    }
    button.disabled = false;
  };

  page.replaceChildren(
    el("header", { class: "page-head" }, el("h1", {}, "My words"),
      data.words.length ? el("div", { class: "row" },
        data.due ? el("button", { type: "button", class: "primary", onclick: () => quiz(page) }, `Review ${data.due} ${data.due === 1 ? "word" : "words"}`)
          : el("button", { type: "button", onclick: () => quiz(page, true) }, "Practise anyway")) : null),
    el("form", { class: "add-word", onsubmit: add }, input, button), status,
    data.words.length
      ? el("ul", { class: "word-list" }, data.words.map((word) => el("li", {},
          el("div", {}, el("strong", {}, word.word), " ", el("em", {}, [word.part, word.sound].filter(Boolean).join(", "))),
          el("p", {}, word.meaning),
          word.example ? el("p", { class: "soft" }, word.example) : null,
          el("p", { class: "soft" }, `${when(word.due)}${word.source === "ai" ? ". Meaning written by the AI, not a dictionary" : ""}`),
          el("div", { class: "row" },
            el("button", { type: "button", class: "small", "aria-label": `Listen to ${word.word}`, onclick: () => speak(word.word, state.settings) }, icon("sound")),
            el("button", {
              type: "button", class: "small", "aria-label": `Delete ${word.word}`,
              async onclick() {
                if (!confirm(`Delete “${word.word}” from your words?`)) return;
                await remove(`/api/words/${word.id}`).catch(() => {});
                tell("coach");
                drawWords(page);
              },
            }, icon("close"))))))
      : el("p", { class: "soft" }, "No words yet. Add one above, or select a word in any answer and click Save."));
  input.focus();
}

async function quiz(page, everything = false) {
  const questions = await get(`/api/quiz?everything=${everything}`).catch((error) => error);
  if (questions instanceof Error) return page.replaceChildren(el("div", { class: "problem" }, questions.message));
  if (!questions.length) return drawWords(page);
  let right = 0;

  const ask = (number) => {
    if (number === questions.length) {
      tell("coach");
      return page.replaceChildren(el("header", { class: "page-head" }, el("h1", {}, "Quiz finished")),
        el("p", { class: "lead" }, `You got ${right} of ${questions.length} right. Words you missed will come back in 10 minutes.`),
        el("button", { type: "button", class: "primary", onclick: () => drawWords(page) }, "Back to my words"));
    }
    const item = questions[number];
    const feedback = el("div", { class: "row", role: "status" });
    const next = el("button", { type: "button", class: "primary", onclick: () => ask(number + 1) },
      number + 1 === questions.length ? "Finish" : "Next");
    const finish = async (correct) => {
      right += correct;
      feedback.replaceChildren(next, el("span", {}, correct ? "Correct!" : `The answer is “${item.answer}”.`));
      next.focus();
      await post("/api/quiz", { id: item.id, correct }).catch((error) => feedback.append(el("span", { class: "soft" }, error.message)));
    };

    let answers;
    if (item.type === "choice") {
      const buttons = item.choices.map((choice) => el("button", {
        type: "button",
        onclick(event) {
          buttons.forEach((button, i) => {
            button.disabled = true;
            if (item.choices[i] === item.answer) button.classList.add("is-right");
          });
          if (choice !== item.answer) event.currentTarget.classList.add("is-wrong");
          finish(choice === item.answer);
        },
      }, choice));
      answers = el("div", { class: "answers" }, buttons);
    } else {
      const input = el("input", { type: "text", "aria-label": "Missing word", autocomplete: "off", spellcheck: "false" });
      const button = el("button", { type: "submit", class: "primary" }, "Check");
      answers = el("form", {
        class: "add-word",
        onsubmit(event) {
          event.preventDefault();
          if (!input.value.trim() || input.disabled) return;
          input.disabled = button.disabled = true;
          finish(input.value.trim().toLowerCase() === item.answer.toLowerCase());
        },
      }, input, button);
      queueMicrotask(() => input.focus());
    }
    page.replaceChildren(
      el("header", { class: "page-head" }, el("h1", {}, `Question ${number + 1} of ${questions.length}`),
        el("button", { type: "button", class: "small", onclick: () => drawWords(page) }, "Stop")),
      el("div", { class: "quiz" },
        el("p", { class: "soft" }, item.type === "choice" ? "What does this mean?" : `Write the missing word: ${item.hint}`),
        el("p", { class: "ask" }, item.question), answers, feedback));
  };
  ask(0);
}
