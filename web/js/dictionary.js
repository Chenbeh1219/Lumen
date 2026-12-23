// The Dictionary page: search a word, with suggestions while typing.
import { get, post } from "./api.js";
import { el, fill, icon } from "./dom.js";
import { tell } from "./state.js";

const FIRST_MEANINGS = 3;          // for each part of speech, before "Show more"
let last = "";                     // the word to show again when the user comes back to this page

const chinese = (text, options = {}) => el("span", { lang: "zh-CN", ...options }, text);
const quoted = (word) => `“${word}”`;

export function drawDictionary(page) {
  const input = el("input", {
    type: "text", id: "dictionary-input", maxlength: 60, placeholder: "Type an English word", autocomplete: "off",
    autocapitalize: "off", spellcheck: "false", role: "combobox", "aria-label": "English word", "aria-autocomplete": "list",
    "aria-expanded": "false", "aria-controls": "dictionary-suggestions",
  });
  const list = el("ul", { id: "dictionary-suggestions", class: "suggestions", role: "listbox", "aria-label": "Suggestions", hidden: true });
  const result = el("div", { class: "entry", "aria-live": "polite" });
  let words = [], active = -1, asked = 0, searches = 0, timer = 0;

  // ---- suggestions ----

  function close() {
    clearTimeout(timer);
    asked += 1;                    // an answer that is still on its way is too late now
    words = [];
    list.hidden = true;
    input.setAttribute("aria-expanded", "false");
    input.removeAttribute("aria-activedescendant");
    active = -1;
  }

  function mark(number) {
    active = number;
    [...list.querySelectorAll("[role=option]")].forEach((option, i) => {
      option.setAttribute("aria-selected", String(i === active));
      if (i === active) option.scrollIntoView({ block: "nearest" });
    });
    if (active < 0) input.removeAttribute("aria-activedescendant");
    else input.setAttribute("aria-activedescendant", `suggestion-${active}`);
  }

  async function suggest() {
    const number = ++asked, text = input.value.trim();
    if (!text) return close();
    const found = await get(`/api/dictionary/suggest?text=${encodeURIComponent(text)}`).catch(() => null);
    if (number !== asked) return;
    words = found ? [...found.words, ...found.similar] : [];
    if (!words.length) return close();
    const options = words.map((item, i) => el("li", {
      id: `suggestion-${i}`, role: "option", "aria-selected": "false",
      onmousedown: (event) => event.preventDefault(),            // keep the cursor in the box
      onclick: () => search(item.word),
    }, el("strong", {}, item.word), chinese(item.chinese)));
    fill(list, options.slice(0, found.words.length),
      found.similar.length ? el("li", { class: "hint", role: "presentation" }, "Did you mean:") : null,
      options.slice(found.words.length));
    list.hidden = false;
    input.setAttribute("aria-expanded", "true");
    mark(-1);
  }

  input.addEventListener("input", () => {
    clearTimeout(timer);
    timer = setTimeout(suggest, 100);
  });
  input.addEventListener("blur", close);
  input.addEventListener("keydown", (event) => {
    if (event.isComposing) return;
    if (event.key === "Escape" && !list.hidden) {
      event.preventDefault();
      close();
    } else if ((event.key === "ArrowDown" || event.key === "ArrowUp") && words.length) {
      event.preventDefault();
      const places = words.length + 1;                           // one extra place: nothing chosen
      mark((active + 1 + (event.key === "ArrowDown" ? 1 : -1) + places) % places - 1);
    }
  });

  // ---- one word ----

  async function search(text) {
    text = text.trim();
    if (!text) return input.focus();
    input.value = text;
    close();
    const number = ++searches;
    const found = await get(`/api/dictionary?word=${encodeURIComponent(text)}`).catch((error) => error);
    if (number !== searches) return;                             // a newer search has started
    if (found instanceof Error) return fill(result, el("div", { class: "problem" }, found.message));
    last = text;
    const others = found.similar.length ? el("div", { class: "row" }, el("span", {}, "Did you mean:"),
      found.similar.map((word) => el("button", { type: "button", class: "small", onclick: () => search(word) }, word))) : null;
    if (found.entry) fill(result, others, drawEntry(found.entry, found.saved, search));
    else {
      fill(result, el("p", {}, `${quoted(text)} is not in the dictionary.${others ? "" : " Please check the spelling, and type the word in English."}`), others);
    }
    page.scrollTop = 0;
  }

  fill(page,
    el("header", { class: "page-head" }, el("h1", {}, "Dictionary")),
    el("form", {
      class: "look-up",
      onsubmit(event) {
        event.preventDefault();
        search(active >= 0 ? words[active].word : input.value);
      },
    }, input, el("button", { type: "submit", class: "primary" }, "Search"), list),
    result,
    el("p", { class: "credits" }, "Chinese from ", link("https://github.com/skywind3000/ECDICT", "ECDICT"), " (MIT). English from ",
      link("https://en-word.net", "Open English WordNet"), " (CC BY 4.0). Sentences from ", link("https://tatoeba.org", "Tatoeba"), " (CC BY 2.0)."));
  if (last) search(last);
  else fill(result, el("p", { class: "soft" }, "Search a word to see its Chinese translation, English meaning and example sentences."));
  input.focus();
}

const link = (href, text) => el("a", { href, target: "_blank", rel: "noopener noreferrer" }, text);

function drawEntry(entry, saved, search) {
  const { base } = entry;
  const borrowed = !entry.senses.length && base;                 // "ran" has no meanings of its own, so show those of "run"
  return [
    el("header", { class: "entry-head" },
      el("h2", {}, entry.word), entry.sound ? el("span", { class: "soft" }, `/${entry.sound}/`) : null, saveButton(entry.word, saved)),
    base ? el("p", {}, `${quoted(entry.word)} is ${base.names.length ? `the ${base.names.join(" and ")} of` : "a form of"} `,
      el("button", { type: "button", class: "plain", onclick: () => search(base.word) }, base.word)) : null,
    drawChinese(borrowed ? base.chinese : entry.chinese),
    drawForms(entry.forms),
    el("section", {}, el("h3", {}, borrowed ? `Meaning of ${quoted(base.word)}` : "English meaning"),
      drawMeanings(borrowed ? base.senses : entry.senses)),
    entry.sentences.length ? el("section", {}, el("h3", {}, "Example sentences"),
      el("ul", { class: "sentences" }, entry.sentences.map((item) => el("li", {},
        el("p", {}, highlight(item.english, [entry.word, base?.word, ...entry.forms.map((form) => form.word)]), " ",
          el("a", { class: "source", href: `https://tatoeba.org/en/sentences/show/${item.id}`, target: "_blank",
            rel: "noopener noreferrer", "aria-label": "See this sentence on Tatoeba" }, "source")),
        item.chinese ? el("p", {}, chinese(item.chinese)) : null)))) : null,
  ].flat();
}

function drawChinese(lines) {
  const row = (line) => el("li", {}, line.part || line.subject ? el("span", { class: "part", lang: "zh-CN" }, line.part || line.subject) : null, chinese(line.text));
  const general = lines.filter((line) => !line.subject), special = lines.filter((line) => line.subject);
  if (!lines.length) return el("p", { class: "soft" }, "There is no Chinese translation for this word yet.");
  if (!general.length) return el("ul", { class: "chinese" }, special.map(row));
  return [
    el("ul", { class: "chinese" }, general.map(row)),
    special.length ? el("details", { class: "special" }, el("summary", {}, "In special subjects"), el("ul", { class: "chinese" }, special.map(row))) : null,
  ];
}

function drawForms(forms) {
  const names = new Map();                                       // "played" is both the past tense and the past participle
  for (const { name, word } of forms) names.set(word, [...(names.get(word) || []), name]);
  if (!names.size) return null;
  return el("p", { class: "forms" }, [...names].map(([word, kinds]) => el("span", {}, el("span", { class: "soft" }, `${kinds.join(", ")} `), word)));
}

function drawMeanings(senses) {
  if (!senses.length) return el("p", { class: "soft" }, "There is no English explanation for this word yet.");
  const groups = Map.groupBy ? Map.groupBy(senses, (sense) => sense.part)
    : senses.reduce((all, sense) => all.set(sense.part, [...(all.get(sense.part) || []), sense]), new Map());
  return [...groups].map(([part, group]) => {
    const items = group.map((sense, i) => el("li", { hidden: i >= FIRST_MEANINGS },
      el("p", {}, sense.as ? el("strong", {}, `${sense.as}: `) : null, sense.meaning, sense.chinese ? [" ", chinese(sense.chinese, { class: "soft" })] : null),
      sense.examples.map((example) => el("p", { class: "soft" }, example))));
    const more = group.length - FIRST_MEANINGS;
    return el("div", { class: "meanings" }, el("h4", {}, part), el("ol", {}, items),
      more > 0 ? el("button", {
        type: "button", class: "plain",
        onclick(event) {
          items.forEach((item) => { item.hidden = false; });
          event.currentTarget.remove();
        },
      }, `Show ${more} more`) : null);
  });
}

function highlight(text, words) {
  const options = words.filter(Boolean).sort((a, b) => b.length - a.length).map((word) => word.replace(/[.*+?^${}()|[\]\\]/g, "\\$&"));
  return text.split(new RegExp(`(?<![A-Za-z])(${options.join("|")})(?![A-Za-z])`, "i"))
    .map((part, i) => (i % 2 ? el("mark", {}, part) : part));
}

function saveButton(word, saved) {
  if (saved) return el("span", { class: "soft" }, "In your words");
  return el("button", {
    type: "button", class: "small",
    async onclick(event) {
      const button = event.currentTarget;
      button.disabled = true;
      try {
        await post("/api/dictionary/save", { word });
        button.replaceWith(el("span", { class: "soft", role: "status" }, "Saved to your words"));
        tell("coach");
      } catch (error) {
        button.disabled = false;
        button.after(el("span", { class: "soft", role: "status" }, error.message));
      }
    },
  }, icon("plus"), "Save to my words");
}
