// Minimal DOM mock so the real viewer scripts can run in Node.
// The Python tests append the sample topology, the script under test, and
// scenario checks that use `elements`, `assert`, and `clone`.

class FakeElement {
  constructor(tagName) {
    this.tagName = tagName;
    this.children = [];
    this.attributes = {};
    this.style = {};
    this.listeners = {};
    this._textContent = "";
    this._innerHTML = "";
    this.className = "";
    this.id = "";
    this.type = "";
    this.value = "";
    this.parent = null;
  }
  setAttribute(name, value) { this.attributes[name] = String(value); }
  getAttribute(name) {
    return Object.prototype.hasOwnProperty.call(this.attributes, name) ? this.attributes[name] : null;
  }
  appendChild(child) { this.children.push(child); child.parent = this; return child; }
  removeChild(child) {
    const index = this.children.indexOf(child);
    if (index >= 0) this.children.splice(index, 1);
    child.parent = null;
  }
  get firstChild() { return this.children.length ? this.children[0] : null; }
  remove() { if (this.parent) this.parent.removeChild(this); }
  addEventListener(type, handler) { (this.listeners[type] = this.listeners[type] || []).push(handler); }
  dispatch(type, event) {
    const payload = Object.assign(
      { preventDefault() {}, stopPropagation() {}, button: 0, pointerId: 1, clientX: 0, clientY: 0 },
      event || {}
    );
    (this.listeners[type] || []).forEach(handler => handler(payload));
  }
  setPointerCapture() {}
  releasePointerCapture() {}
  select() {}
  click() { this.dispatch("click"); }
  querySelector(selector) {
    const found = [];
    const walk = element => {
      for (const child of element.children) {
        if (child.tagName === selector) found.push(child);
        walk(child);
      }
    };
    walk(this);
    return found.length ? found[0] : null;
  }
  get textContent() { return this._textContent; }
  set textContent(value) { this._textContent = String(value); }
  get innerHTML() { return this._innerHTML; }
  set innerHTML(value) { this._innerHTML = String(value); this.children = []; }
}

const elements = {};
function elementFor(id) {
  if (!elements[id]) {
    const element = new FakeElement("div");
    element.id = id;
    elements[id] = element;
  }
  return elements[id];
}
[
  "svg", "links", "nodes", "status", "detailBody", "search",
  "fileTopology", "fileIos", "btnExport", "btnFit",
  "topology-svg", "site-links", "site-nodes", "viewer-status", "node-detail",
  "viewer-reset", "viewer-download", "viewer-file"
].forEach(elementFor);

function setUpSvg(id) {
  const element = elements[id];
  element.tagName = "svg";
  element.createSVGPoint = function () {
    return {
      x: 0,
      y: 0,
      matrixTransform(matrix) {
        return { x: this.x * matrix.a + matrix.e, y: this.y * matrix.d + matrix.f };
      }
    };
  };
  element.getScreenCTM = function () {
    return { a: 1, d: 1, e: 0, f: 0, inverse() { return this; } };
  };
}
setUpSvg("svg");
setUpSvg("topology-svg");

globalThis.window = globalThis;
globalThis.location = { protocol: "file:" };
globalThis.navigator = {};
globalThis.document = {
  body: new FakeElement("body"),
  getElementById: elementFor,
  createElement: tag => new FakeElement(tag),
  createElementNS: (_namespace, tag) => new FakeElement(tag),
  querySelectorAll: selector => {
    const match = selector.match(/^#([\w-]+)\s+\.([\w-]+)$/);
    if (!match || !elements[match[1]]) return [];
    return elements[match[1]].children.filter(
      child => (child.getAttribute("class") || "").split(" ").includes(match[2])
    );
  },
  execCommand: () => true
};
globalThis.fetch = () => Promise.reject(new Error("no network in harness"));
globalThis.URL.createObjectURL = () => "blob:harness";
globalThis.URL.revokeObjectURL = () => {};

function assert(condition, message) { if (!condition) throw new Error(message); }
function clone(value) { return JSON.parse(JSON.stringify(value)); }
