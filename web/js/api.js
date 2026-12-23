// Talks to the Lumen server on this PC.

export const VERSION = 3;            // the same number is in lumen/config.py

export class Problem extends Error {}

const OFFLINE = "Lumen is not running. Start it again, then reload this page.";
export const OLD = "Lumen has an update. Close the black Lumen window, start Lumen again, then reload this page.";      // the page is newer than the server

async function call(method, path, body, options = {}) {
  let response;
  try {
    response = await fetch(path, {
      method,
      headers: body instanceof Blob ? { "Content-Type": body.type } : body ? { "Content-Type": "application/json" } : {},
      body: body instanceof Blob ? body : body && JSON.stringify(body),
      ...options,
    });
  } catch (error) {
    if (error.name === "AbortError") throw error;
    throw new Problem(OFFLINE);
  }
  if (response.ok) return response;
  const reply = await response.json().catch(() => ({}));
  throw new Problem(reply.error || ([404, 405].includes(response.status) ? OLD : "Something went wrong. Please try again."));
}

const json = async (...args) => (await call(...args)).json();
export const get = (path) => json("GET", path);
export const post = (path, body) => json("POST", path, body);
export const put = (path, body) => json("PUT", path, body);
export const remove = (path) => json("DELETE", path);
export const sound = async (path, body, signal) => (await call("POST", path, body, { signal })).arrayBuffer();

// Read a reply that arrives in pieces, one JSON event per line.
export async function stream(path, body, onEvent, signal) {
  const response = await call("POST", path, body, { signal });
  const reader = response.body.pipeThrough(new TextDecoderStream()).getReader();
  let waiting = "";
  try {
    for (;;) {
      const { value, done } = await reader.read();
      if (done) break;
      waiting += value;
      const lines = waiting.split("\n");
      waiting = lines.pop();
      for (const line of lines) if (line) onEvent(JSON.parse(line));
    }
  } catch (error) {
    if (error.name === "AbortError" || error instanceof Problem) throw error;      // it already says what is wrong
    throw new Problem("The answer was cut off. Please try again.");
  }
}
