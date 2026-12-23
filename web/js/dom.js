// Small helpers for building the page. Text is always added as text, never as HTML,
// so nothing the AI or a website writes can run as code.

export const $ = (selector, root = document) => root.querySelector(selector);

const real = (children) => children.flat().filter((child) => child !== null && child !== undefined && child !== false);

// Replace everything inside a node. Empty parts (null) are left out.
export const fill = (node, ...children) => node.replaceChildren(...real(children));

export function el(tag, options = {}, ...children) {
  const node = document.createElement(tag);
  for (const [name, value] of Object.entries(options)) {
    if (value === undefined || value === null || value === false) continue;
    if (name.startsWith("on")) node.addEventListener(name.slice(2), value);
    else if (name === "class") node.className = value;
    else if (name in node && typeof value !== "string") node[name] = value;
    else node.setAttribute(name, value === true ? "" : value);
  }
  node.append(...real(children));
  return node;
}

export function icon(name) {
  const svg = document.createElementNS("http://www.w3.org/2000/svg", "svg");
  const use = document.createElementNS("http://www.w3.org/2000/svg", "use");
  use.setAttribute("href", `#i-${name}`);
  svg.setAttribute("aria-hidden", "true");
  svg.append(use);
  return svg;
}

// **bold**, *italic* and `code`
function inline(text) {
  return text.split(/(\*\*[^*]+\*\*|\*[^*\s][^*]*\*|`[^`]+`)/).filter(Boolean).map((part) => {
    if (/^\*\*[^*]+\*\*$/.test(part)) return el("strong", {}, part.slice(2, -2));
    if (/^\*[^*]+\*$/.test(part)) return el("em", {}, part.slice(1, -1));
    if (/^`[^`]+`$/.test(part)) return el("code", {}, part.slice(1, -1));
    return part;
  });
}

// Turn the simple formatting the AI uses into paragraphs and lists.
export function richText(text) {
  const blocks = [];
  let list = null;
  for (const line of text.split("\n")) {
    const bullet = line.match(/^\s*[-*•]\s+(.*)/);
    const number = line.match(/^\s*(\d+)[.)]\s+(.*)/);
    if (bullet || number) {
      const kind = number ? "ol" : "ul";
      if (!list || list.localName !== kind) {
        list = el(kind, number ? { start: number[1] } : {});
        blocks.push(list);
      }
      list.append(el("li", {}, inline(number ? number[2] : bullet[1])));
    } else if (line.trim()) {
      list = null;
      blocks.push(el("p", {}, inline(line.replace(/^#{1,6}\s+/, ""))));
    }
  }
  return blocks;
}

// The red and green words of a correction
export function marked(parts) {
  return parts.map(([kind, text]) =>
    kind === "removed" ? el("del", {}, text) : kind === "added" ? el("ins", {}, text) : text);
}
