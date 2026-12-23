const form = document.querySelector("#chat-form");
const input = document.querySelector("#message-input");
const messages = document.querySelector("#messages");
const chatScroll = document.querySelector("#chat-scroll");
const typing = document.querySelector("#typing");
const sendButton = document.querySelector("#send-button");
const charCount = document.querySelector("#char-count");
const onlineToggle = document.querySelector("#online-toggle");
const statusText = document.querySelector("#server-status");
const clearButton = document.querySelector("#clear-chat");
const turns = [];
const API_BASE = window.location.port === "8765" ? "" : "http://127.0.0.1:8765";
const micButton = document.querySelector("#mic-button");
const speakToggle = document.querySelector("#speak-toggle");
const voiceLang = document.querySelector("#voice-lang");
const SITES = {
  youtube: "https://www.youtube.com", google: "https://www.google.com", gmail: "https://mail.google.com",
  github: "https://github.com", wikipedia: "https://www.wikipedia.org", facebook: "https://www.facebook.com",
  instagram: "https://www.instagram.com", tiktok: "https://www.tiktok.com", whatsapp: "https://web.whatsapp.com",
  netflix: "https://www.netflix.com", spotify: "https://open.spotify.com", bilibili: "https://www.bilibili.com",
  steam: "https://store.steampowered.com", roblox: "https://www.roblox.com", poki: "https://poki.com",
  games: "https://poki.com", game: "https://poki.com", gaming: "https://poki.com", "游戏": "https://poki.com",
};

function findSite(text) {
  const match = text.trim().match(/^(?:please\s+|can you\s+|帮我|请)?(?:(?:open|go to|visit|launch|buka)\s+(?!source)|(?:打开|開啟)\s*)(.+?)[.!?。？]*$/i);
  if (!match) return null;
  const name = match[1].replace(/^(the|a)\s+/i, "").replace(/\s*(websites?|sites?|app|for me|please|网站)$/i, "").trim();
  const key = name.toLowerCase().replace(/\s+/g, "");
  if (Object.hasOwn(SITES, key)) return { name, url: SITES[key] };
  if (/^(https?:\/\/)?[\w-]+(\.[\w-]+)+(\/\S*)?$/i.test(name)) {
    return { name, url: /^https?:/i.test(name) ? name : `https://${name}` };
  }
  if (name.split(/\s+/).length > 4) return null;
  return { name, url: `https://www.google.com/search?q=${encodeURIComponent(name)}` };
}

function speak(text) {
  if (!speakToggle.checked || !window.speechSynthesis) return;
  speechSynthesis.cancel();
  const utterance = new SpeechSynthesisUtterance(text.replace(/https?:\/\/\S+|[*#`_]/g, ""));
  utterance.lang = /[\u4e00-\u9fff]/.test(text) ? "zh-CN" : voiceLang.value === "ms-MY" ? "ms-MY" : "en-US";
  speechSynthesis.speak(utterance);
}

const Recognition = window.SpeechRecognition || window.webkitSpeechRecognition;
if (!Recognition) {
  micButton.disabled = true;
  micButton.title = "Voice input needs Chrome, Edge or Safari";
} else {
  const recognition = new Recognition();
  let listening = false;
  recognition.onstart = () => { listening = true; micButton.classList.add("listening"); };
  recognition.onend = () => { listening = false; micButton.classList.remove("listening"); };
  recognition.onerror = (event) => addAssistantMessage({ answer: `Microphone problem: ${event.error}` });
  recognition.onresult = (event) => {
    input.value = event.results[0][0].transcript.slice(0, 420);
    resizeInput();
    form.requestSubmit();
  };
  micButton.addEventListener("click", () => {
    if (listening) return recognition.stop();
    window.speechSynthesis?.cancel();
    recognition.lang = voiceLang.value;
    recognition.start();
  });
}

function setTypingMessage(message) {
  const label = typing.querySelector("span");
  if (label) label.textContent = message;
}

function scrollToBottom() {
  chatScroll.scrollTop = chatScroll.scrollHeight;
}

function resizeInput() {
  input.style.height = "auto";
  input.style.height = `${Math.min(input.scrollHeight, 126)}px`;
  charCount.textContent = `${input.value.length} / 420`;
}

function addUserMessage(text) {
  const row = document.createElement("div");
  row.className = "user-row";
  const bubble = document.createElement("div");
  bubble.className = "user-message";
  bubble.textContent = text;
  row.append(bubble);
  messages.append(row);
}

function addAssistantMessage(data) {
  const row = document.createElement("div");
  row.className = "assistant-row";
  const avatar = document.createElement("div");
  avatar.className = "avatar bot-avatar small";
  avatar.textContent = "✳";
  const bubble = document.createElement("article");
  bubble.className = "message assistant-message";
  const text = document.createElement("p");
  text.textContent = data.answer;
  bubble.append(text);
  (data.sources || []).forEach((source) => {
    if (!/^https?:\/\//i.test(source.url)) return;
    const link = document.createElement("a");
    link.className = "source-link";
    link.href = source.url;
    link.target = "_blank";
    link.rel = "noopener noreferrer";
    link.textContent = `${source.title} ↗`;
    bubble.append(link, document.createElement("br"));
  });
  row.append(avatar, bubble);
  messages.append(row);
}

async function sendMessage(text) {
  addUserMessage(text);
  let reply;
  const site = findSite(text);
  if (site) {
    const tab = window.open(site.url, "_blank"); // before any await, so typed commands are not blocked
    if (tab) tab.opener = null;
    reply = {
      answer: tab ? `Opening ${site.name}…` : `Your browser blocked the pop-up. Click the link to open ${site.name}.`,
      sources: [{ title: site.name, url: site.url }],
    };
  } else {
    typing.classList.remove("hidden");
    sendButton.disabled = input.disabled = true;
    scrollToBottom();
    try {
      const response = await fetch(`${API_BASE}/api/chat`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ message: text, history: turns.slice(-8), online: onlineToggle.checked }),
        signal: AbortSignal.timeout(45000),
      });
      reply = await response.json();
      if (!response.ok) reply = { answer: reply.error };
    } catch (error) {
      reply = {
        answer: error.name === "TimeoutError" ? "The answer took too long. Please try again."
          : error.name === "SyntaxError" ? "The page got a wrong reply. Open http://127.0.0.1:8765/ and try again."
          : "I can't reach the Python server. Run web_chat.py, keep it running, then open http://127.0.0.1:8765/",
      };
    }
    typing.classList.add("hidden");
    sendButton.disabled = input.disabled = false;
    input.focus();
  }
  turns.push({ role: "user", text }, { role: "assistant", text: reply.answer });
  addAssistantMessage(reply);
  speak(reply.answer);
  scrollToBottom();
}

form.addEventListener("submit", (event) => {
  event.preventDefault();
  const text = input.value.trim();
  if (!text || sendButton.disabled) return;
  input.value = "";
  resizeInput();
  sendMessage(text);
});

input.addEventListener("input", resizeInput);
input.addEventListener("keydown", (event) => {
  if (event.key === "Enter" && !event.shiftKey) {
    event.preventDefault();
    form.requestSubmit();
  }
});

document.querySelectorAll(".prompt-chip").forEach((chip) => {
  chip.addEventListener("click", () => {
    input.value = chip.dataset.prompt || "";
    resizeInput();
    input.focus();
  });
});

clearButton.addEventListener("click", () => {
  messages.replaceChildren();
  turns.length = 0;
  window.speechSynthesis?.cancel();
  input.value = "";
  resizeInput();
  input.focus();
});

fetch(`${API_BASE}/api/status`)
  .then((response) => response.json())
  .then((status) => {
    statusText.textContent = status.ready ? "Python model ready · local" : "Model is not ready";
  })
  .catch(() => {
    statusText.textContent = "Python server offline";
  });

resizeInput();
