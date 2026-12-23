// What the page needs to remember while it is open.
export const state = {
  settings: { answer_length: "auto", corrections: true, speak_replies: false, check_before_send: false, voice: "", voice_speed: 1 },
  page: "chat",
};

// Lets one part of the page tell the others that something changed
const listeners = {};
export const on = (name, callback) => (listeners[name] ||= []).push(callback);
export const tell = (name, detail) => (listeners[name] || []).forEach((callback) => callback(detail));
