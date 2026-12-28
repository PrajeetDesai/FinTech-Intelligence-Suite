/* Builds elements. Text always goes in as text nodes, so data from a file can never become markup. */

const SVG_NS = "http://www.w3.org/2000/svg";

function apply(node, attributes) {
  for (const [name, value] of Object.entries(attributes)) {
    if (value === undefined || value === null || value === false) continue;
    if (name.startsWith("on")) node.addEventListener(name.slice(2), value);
    else if (name === "class") node.classList.add(...value.split(" ").filter(Boolean));
    else if (name === "vars") for (const [key, setting] of Object.entries(value)) node.style.setProperty(key, setting);
    else if (name === "data") Object.assign(node.dataset, value);
    else if (name === "value" || name === "checked" || name === "selected" || name === "indeterminate") node[name] = value;
    else node.setAttribute(name, value === true ? "" : value);
  }
}

function append(node, children) {
  for (const child of children.flat(Infinity)) {
    if (child === undefined || child === null || child === false || child === "") continue;
    node.append(child instanceof Node ? child : String(child));
  }
}

function build(node, first, rest) {
  const plain = first && typeof first === "object" && !(first instanceof Node) && !Array.isArray(first);
  if (plain) apply(node, first);
  append(node, plain ? rest : [first, ...rest]);
  return node;
}

/** h("div.panel.flush", {onclick}, "text", otherNode) */
export function h(tag, first, ...rest) {
  const [name, ...classes] = tag.split(".");
  const node = document.createElement(name || "div");
  if (classes.length) node.className = classes.join(" ");
  return build(node, first, rest);
}

export function svg(tag, first, ...rest) {
  const [name, ...classes] = tag.split(".");
  const node = document.createElementNS(SVG_NS, name);
  if (classes.length) node.setAttribute("class", classes.join(" "));
  return build(node, first, rest);
}

export function fill(node, ...children) {
  node.replaceChildren();
  append(node, children);
  return node;
}

export function debounce(action, wait = 280) {
  let timer;
  return (...values) => {
    clearTimeout(timer);
    timer = setTimeout(() => action(...values), wait);
  };
}

let counter = 0;
export const uid = (prefix = "id") => `${prefix}-${++counter}`;
