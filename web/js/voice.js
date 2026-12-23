// Microphone recording and reading aloud.
import { Problem, sound } from "./api.js";
import { tell } from "./state.js";

const RATE = 16000;            // what the speech recognition expects
const PAUSE = 2.2;             // seconds of silence that mean "I have finished"
const NOTHING = 8;             // stop if nobody speaks for this long
const LONGEST = 110;

const WHY = {
  NotAllowedError: "The microphone is blocked. Click the icon next to the page address, allow the microphone, then try again.",
  NotFoundError: "I can't find a microphone. Connect one, then try again.",
  NotReadableError: "Another app is using the microphone. Close it, then try again.",
};

function toWav(blocks) {
  const length = blocks.reduce((sum, block) => sum + block.length, 0);
  const view = new DataView(new ArrayBuffer(44 + length * 2));
  const text = (at, letters) => [...letters].forEach((letter, i) => view.setUint8(at + i, letter.charCodeAt(0)));
  text(0, "RIFF"); view.setUint32(4, 36 + length * 2, true); text(8, "WAVEfmt ");
  view.setUint32(16, 16, true); view.setUint16(20, 1, true); view.setUint16(22, 1, true);
  view.setUint32(24, RATE, true); view.setUint32(28, RATE * 2, true);
  view.setUint16(32, 2, true); view.setUint16(34, 16, true);
  text(36, "data"); view.setUint32(40, length * 2, true);
  let at = 44;
  for (const block of blocks) for (const sample of block) {
    view.setInt16(at, Math.max(-1, Math.min(1, sample)) * 32767, true);
    at += 2;
  }
  return new Blob([view], { type: "audio/wav" });
}

// Records until stop() is called or the speaker pauses. Resolves with the recording, or null if cancelled.
// onReady tells the user to start talking. It is called when sound is really arriving, not before.
export class Recorder {
  constructor(onLevel) {
    this.onLevel = onLevel;
    this.active = false;
  }

  async record(onReady) {
    this.active = true;
    this.cancelled = false;
    let microphone, context;
    try {
      // Prepare everything first and open the microphone last, so the first word is not lost
      context = new AudioContext({ sampleRate: RATE });
      await context.audioWorklet.addModule(new URL("recorder-worklet.js", import.meta.url));
      microphone = await navigator.mediaDevices.getUserMedia({
        audio: { channelCount: 1, echoCancellation: true, noiseSuppression: true, autoGainControl: true },
      });
      if (!this.active) return null;
      const blocks = [];
      await new Promise((resolve) => {
        this.finish = resolve;
        let time = 0, spokeAt = 0, noise = 0.004, loud = 0;
        const tap = new AudioWorkletNode(context, "tap");
        tap.port.onmessage = ({ data }) => {
          if (!blocks.length) onReady();
          blocks.push(data);
          time += data.length / RATE;
          const level = Math.sqrt(data.reduce((sum, sample) => sum + sample * sample, 0) / data.length);
          loud = Math.max(level, loud * 0.9);
          // Learn how loud the room is, so a noisy fan does not count as speech
          if (level < noise * 2) noise = Math.max(0.002, noise * 0.995 + level * 0.005);
          if (loud > Math.max(0.012, noise * 3.5)) spokeAt = time;
          this.onLevel(Math.min(1, loud * 9));
          if (time > LONGEST || (spokeAt ? time - spokeAt > PAUSE : time > NOTHING)) resolve();
        };
        context.createMediaStreamSource(microphone).connect(tap);
      });
      return this.cancelled ? null : toWav(blocks);
    } catch (error) {
      throw new Problem(WHY[error.name] || "I couldn't use the microphone. Please try again.");
    } finally {
      this.active = false;
      microphone?.getTracks().forEach((track) => track.stop());
      context?.close();
    }
  }

  stop(cancel = false) {
    this.cancelled = cancel;
    this.active = false;
    this.finish?.();
  }
}

// ---- reading aloud ----

export const UK_VOICE = "cori";        // speaks on this PC, through the Lumen server. All other voices belong to the browser
const synth = window.speechSynthesis;
const sentences = new Intl.Segmenter("en-GB", { granularity: "sentence" });
let reading = null;                    // stops what is being read now

export function englishVoices() {
  return (synth?.getVoices() || []).filter((voice) => voice.lang.toLowerCase().startsWith("en"))
    .sort((a, b) => b.localService - a.localService || a.name.localeCompare(b.name));
}

export function whenVoicesReady(callback) {
  callback();
  synth?.addEventListener("voiceschanged", callback);
}

// The sentences of an answer, without links, symbols and other things that nobody says
function toSay(text) {
  const plain = text.replace(/https?:\/\/\S+/g, "")
    .replace(/\/[^/\s]*[ˈˌəɪʊɒæɑɔʌɛθðʃʒŋː][^/\s]*\//g, "")             // how a word sounds: /ˈbɒrəʊ/
    .replace(/^\s*[-•]\s+/gm, "").replace(/[*#`_\u200d\ufe0f]|\p{Extended_Pictographic}/gu, "")
    .replace(/\s=\s/g, ": ").replace(/\s*→\s*/g, ", ")
    .replace(/\be\.g\./gi, "for example").replace(/\bi\.e\./gi, "that is").replace(/\b(Mr|Mrs|Ms|Dr|St)\. /g, "$1 ")
    .replace(/\band\/or\b/gi, "or").replace(/\b(\p{L}{2,}|a)\/(?=\p{L}{2})/gu, "$1 or ");      // he/she
  return [...sentences.segment(plain)].flatMap(({ segment }) => segment.trim().match(/.{1,600}(?:\s|$)|.{1,600}/gs) || [])
    .filter((part) => /\w/.test(part));
}

let saying = null;                     // without this, Chrome can forget to tell us that a sentence is finished

function sayInBrowser(text, name, speed, signal) {
  const voices = englishVoices();
  // Without a choice, use a voice that works on this PC, so the text is not sent anywhere
  const chosen = voices.find((item) => item.name === name) || voices.find((item) => item.localService) || null;
  return new Promise((resolve) => {
    if (!synth || signal.aborted) return resolve();
    saying = new SpeechSynthesisUtterance(text);
    if (chosen) saying.voice = chosen;
    saying.lang = chosen?.lang || "en-US";
    saying.rate = speed;
    saying.onend = saying.onerror = resolve;
    signal.addEventListener("abort", resolve);
    synth.speak(saying);
  });
}

// `sentence(number)` waits for the next sentence. `spoken` is told how many are done, so the browser can take over in the middle if there is a problem
async function sayOnThisPC(sentence, speed, signal, onStart, spoken) {
  const player = new AudioContext();
  const close = () => player.close().catch(() => {});      // closing twice is fine
  signal.addEventListener("abort", close);
  const load = async (number) => {
    const text = await sentence(number);
    return text && player.decodeAudioData(await sound("/api/voice", { text, speed }, signal));
  };
  try {
    let number = 0, buffer = await load(0);
    while (buffer) {
      const next = load(++number);                       // made while this one is playing
      next.catch(() => {});                              // a problem is reported when it is its turn
      onStart();
      await new Promise((resolve) => {
        const source = new AudioBufferSourceNode(player, { buffer });
        source.onended = resolve;
        signal.addEventListener("abort", resolve);
        source.connect(player.destination);
        source.start(player.currentTime + 0.15);         // a short pause between sentences
      });
      if (signal.aborted) return;
      spoken(number);
      buffer = await next;
    }
  } finally {
    close();
  }
}

// Reads a text aloud, also while the AI is still writing it:
//   const voice = startReading(settings); voice.add("Hello! How are"); voice.end("Hello! How are you?");
// `voice.over` waits until everything is read. onStart gets the problem if the UK voice did not work and a voice of the browser is used.
export function startReading({ voice = "", voice_speed: speed = 1 } = {}, onStart = () => {}) {
  stopSpeaking();
  const now = reading = new AbortController(), parts = [], waiting = [];
  let complete = false;
  const wake = () => waiting.splice(0).forEach((go) => go());
  now.signal.addEventListener("abort", wake);
  const sentence = async (number) => {
    while (number >= parts.length && !complete && !now.signal.aborted) await new Promise((go) => waiting.push(go));
    return now.signal.aborted ? undefined : parts[number];
  };
  const hear = (text, whole) => {
    const found = toSay(text);
    parts.push(...found.slice(parts.length, whole ? found.length : -1));       // the last sentence may still go on
    complete = whole;
    wake();
  };
  const readAll = async () => {
    let number = 0, trouble = "";
    if (voice === UK_VOICE) {
      try {
        return await sayOnThisPC(sentence, speed, now.signal, onStart, (done) => { number = done; });
      } catch (error) {
        if (now.signal.aborted) return;
        trouble = error instanceof Problem ? error.message : "The UK voice did not work. This is a voice from your browser.";
      }
    }
    for (let text; (text = await sentence(number)); number++) {
      onStart(trouble);
      await sayInBrowser(text, trouble ? "" : voice, speed, now.signal);
    }
  };
  tell("reading", true);
  const over = readAll().finally(() => { if (reading === now) stopSpeaking(); });
  return { add: (text) => hear(text, false), end: (text) => hear(text, true), over };
}

// Reads a complete text aloud
export function speak(text, settings, onStart) {
  const voice = startReading(settings, onStart);
  voice.end(text);
  return voice.over;
}

export function stopSpeaking() {
  if (!reading) return;
  reading.abort();
  reading = null;
  synth?.cancel();
  tell("reading", false);
}
