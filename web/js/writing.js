// The Write page: checks essays, emails and exam answers.
import { stream, Problem } from "./api.js";
import { $, el, marked } from "./dom.js";
import { tell } from "./state.js";

const KINDS = [["essay", "Essay"], ["email", "Email"], ["ielts2", "IELTS Task 2 (essay)"], ["ielts1", "IELTS Task 1 (report)"], ["other", "Something else"]];
const GOAL = { ielts2: 250, ielts1: 150 };
const LONGEST = 6000;
let working = null;

export function drawWriting(page) {
  if (page.childElementCount) return;          // keep the text when the user comes back
  const count = el("span", { class: "soft" }, "0 words");
  const kind = el("select", { onchange: recount }, KINDS.map(([value, name]) => el("option", { value }, name)));
  const task = el("textarea", { rows: 2, maxlength: 1500, placeholder: "Paste the exam question or say who the email is for" });
  const text = el("textarea", { id: "writing-text", maxlength: LONGEST, placeholder: "Write or paste your text here", oninput: recount });
  const button = el("button", { type: "submit", class: "primary" }, "Check my writing");
  const status = el("div", { class: "row", role: "status" });
  const result = el("div", { class: "result" });

  function recount() {
    const words = (text.value.match(/\S+/g) || []).length;
    const goal = GOAL[kind.value];
    count.textContent = `${words} ${words === 1 ? "word" : "words"}${goal ? ` of at least ${goal}` : ""}`
      + (text.value.length >= LONGEST ? ". This is the longest text I can check at once." : "");
  }

  async function check(event) {
    event.preventDefault();
    if (working) return working.abort();
    working = new AbortController();
    button.textContent = "Stop";
    const bar = el("progress", { max: 1, value: 0 });
    status.replaceChildren(bar, "Reading your text…");
    const textBox = el("div", { class: "marked" }), reasons = el("ul", {});
    let mistakes = 0;
    result.replaceChildren();
    try {
      await stream("/api/writing", { text: text.value, kind: kind.value, task: task.value }, (reply) => {
        if (reply.type === "piece") {
          if (!textBox.isConnected) result.append(el("section", {}, el("h3", {}, "Your text with corrections"), textBox));
          textBox.append(...marked(reply.parts));
          for (const item of reply.mistakes) {
            mistakes += 1;
            reasons.append(el("li", {}, item.wrong ? el("del", {}, item.wrong) : null, " ", item.right ? el("ins", {}, item.right) : null, ` ${item.why}`));
          }
          if (reply.total) {
            bar.max = reply.total + 1;
            bar.value = reply.done;
            status.lastChild.textContent = reply.done < reply.total ? `Checked ${reply.done} of ${reply.total} parts` : "Writing your feedback…";
          }
        } else if (reply.type === "feedback") {
          result.append(
            el("section", {}, el("h3", {}, mistakes ? "Mistakes to learn from" : "Grammar and spelling"), mistakes ? reasons : el("p", {}, "No mistakes found.")),
            reply.good.length ? el("section", {}, el("h3", {}, "What is good"), el("ul", {}, reply.good.map((item) => el("li", {}, item)))) : "",
            reply.improve.length ? el("section", {}, el("h3", {}, "What to improve"), el("ul", {}, reply.improve.map((item) => el("li", {}, el("strong", {}, item.what), el("br"), item.how)))) : "",
            reply.answers_task ? el("section", {}, el("h3", {}, "Does it answer the task?"), el("p", {}, reply.answers_task)) : "",
            el("p", { class: "soft" }, "This feedback comes from a small AI on your PC. It can miss things, so I don't give a score or an IELTS band."));
        } else if (reply.type === "error") throw new Problem(reply.text);
      }, working.signal);
      status.replaceChildren();
      tell("coach");
    } catch (error) {
      status.replaceChildren(error.name === "AbortError" ? "Stopped." : el("div", { class: "problem" }, error.message));
    } finally {
      working = null;
      button.textContent = "Check my writing";
    }
  }

  page.append(
    el("header", { class: "page-head" }, el("h1", {}, "Check my writing")),
    el("form", { class: "fields", onsubmit: check },
      el("label", {}, "What is it?", kind),
      el("label", {}, "The task (optional)", task),
      el("label", {}, "Your text", text),
      el("div", { class: "row" }, button, count), status),
    result);
}
