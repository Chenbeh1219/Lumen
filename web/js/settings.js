// The Settings page. Every change is saved at once.
import { get, put } from "./api.js";
import { el, icon } from "./dom.js";
import { state } from "./state.js";
import { englishVoices, speak, UK_VOICE, whenVoicesReady } from "./voice.js";

const LEVELS = [["A2", "A2: Elementary"], ["B1", "B1: Intermediate"], ["B2", "B2: Upper intermediate"], ["C1", "C1: Advanced"]];
const ACCENTS = { "en-gb": "UK English", "en-us": "US English" };
const SPEEDS = [[0.75, "Slow"], [0.9, "A little slow"], [1, "Normal"], [1.15, "Fast"]];

export async function loadSettings() {
  state.settings = await get("/api/settings");
}

export async function drawSettings(page) {
  await loadSettings().catch(() => {});
  const status = await get("/api/status").catch(() => null);
  const problem = el("div", { class: "problem", hidden: true });
  const save = async (changes) => {
    try {
      state.settings = await put("/api/settings", changes);
      problem.hidden = true;
      return true;
    } catch (error) {
      problem.textContent = error.message;
      problem.hidden = false;
      return false;
    }
  };
  const onOff = (name, title, about) => el("label", { class: "switch" },
    el("input", { type: "checkbox", checked: state.settings[name], onchange: (event) => save({ [name]: event.target.checked }) }),
    el("span", {}, title), el("small", {}, about));
  const pick = (options, value, onchange) => el("select", { onchange },
    options.map(([key, name]) => el("option", { value: String(key), selected: String(key) === String(value) }, name)));

  const voices = el("select", { onchange: (event) => save({ voice: event.target.value }) });
  const oneVoice = (value, name, disabled = false) => el("option", { value, disabled, selected: value === state.settings.voice }, name);
  whenVoicesReady(() => {
    const groups = { "UK English": [status?.voice === false ? oneVoice(UK_VOICE, "Cori, UK English (start Lumen again to download it)", true)
      : oneVoice(UK_VOICE, "Cori, UK English (natural, on this PC)")], "US English": [], "Other English": [] };
    for (const voice of englishVoices()) {
      groups[ACCENTS[voice.lang.toLowerCase().replace("_", "-")] || "Other English"].push(
        oneVoice(voice.name, `${voice.name}${voice.localService ? "" : " (online)"}`));
    }
    voices.replaceChildren(oneVoice("", "Automatic"),
      ...Object.entries(groups).filter(([, list]) => list.length).map(([label, list]) => el("optgroup", { label }, list)));
  });
  const listen = el("button", {
    type: "button",
    async onclick() {
      listen.textContent = "Getting the voice ready…";
      await speak("Hello! This is how I sound when I read to you.", state.settings, (trouble = "") => {
        listen.textContent = "Listen to the voice";
        problem.textContent = trouble;
        problem.hidden = !trouble;
      });
      listen.textContent = "Listen to the voice";
    },
  }, "Listen to the voice");

  const list = el("ul", { class: "shortcuts" });
  const drawShortcuts = () => list.replaceChildren(...state.settings.shortcuts.map((item) => el("li", {},
    el("strong", {}, item.name), el("span", {}, item.url),
    el("button", {
      type: "button", class: "small", "aria-label": `Delete ${item.name}`,
      onclick: async () => { if (await save({ shortcuts: state.settings.shortcuts.filter((other) => other !== item) })) drawShortcuts(); },
    }, icon("close")))));
  drawShortcuts();
  const name = el("input", { type: "text", maxlength: 40, placeholder: "Name, like “school”", "aria-label": "Shortcut name" });
  const url = el("input", { type: "text", maxlength: 500, placeholder: "Address, like example.com", "aria-label": "Website address" });
  const add = async (event) => {
    event.preventDefault();
    if (!name.value.trim() || !url.value.trim()) return (name.value.trim() ? url : name).focus();
    const others = state.settings.shortcuts.filter((item) => item.name.toLowerCase() !== name.value.trim().toLowerCase());
    if (await save({ shortcuts: [...others, { name: name.value, url: url.value }] })) {
      name.value = url.value = "";
      drawShortcuts();
    }
  };

  page.replaceChildren(
    el("header", { class: "page-head" }, el("h1", {}, "Settings")),
    el("div", { class: "settings" }, problem,
      el("fieldset", {}, el("legend", {}, "English"),
        el("label", { class: "field" }, "My level", pick(LEVELS, state.settings.level, (event) => save({ level: event.target.value }))),
        onOff("corrections", "Correct my English", "Check every message and show corrections under the answer.")),
      el("fieldset", {}, el("legend", {}, "Voice"),
        el("label", { class: "field" }, "Lumen's voice", voices),
        el("label", { class: "field" }, "Speed", pick(SPEEDS, state.settings.voice_speed, (event) => save({ voice_speed: Number(event.target.value) }))),
        el("div", {}, listen),
        onOff("speak_replies", "Read answers aloud in Chat", "Answers on the Speak page are always read aloud."),
        onOff("check_before_send", "Let me check my words first", "Put what you said in the message box, and wait for you to send it.")),
      el("fieldset", {}, el("legend", {}, "Facts and privacy"),
        onOff("online_facts", "Look up facts and words online",
          "Sends only the topic or word to Wikipedia or a dictionary. Your chats and your voice stay on this PC.")),
      el("fieldset", {}, el("legend", {}, "My website shortcuts"),
        el("p", { class: "soft" }, "Give any website your own name. Then type “open” and that name."),
        list, el("form", { class: "new-shortcut", onsubmit: add }, name, url, el("button", { type: "submit" }, "Add"))),
      el("p", { class: "soft" }, status ? `AI model: ${status.model}. ${status.model_ready ? "It runs on this PC." : "It is not ready yet."}` : "")));
}
