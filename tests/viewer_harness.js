// Minimal DOM mock so the real web/topology_viewer.html script can run in Node.
// The Python test fills in the sample topology and the extracted viewer script.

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
["svg", "links", "nodes", "status", "detailBody", "search",
 "fileTopology", "fileIos", "btnExport", "btnFit"].forEach(elementFor);
elements.svg.tagName = "svg";
elements.svg.createSVGPoint = function () {
  return {
    x: 0,
    y: 0,
    matrixTransform(matrix) {
      return { x: this.x * matrix.a + matrix.e, y: this.y * matrix.d + matrix.f };
    }
  };
};
elements.svg.getScreenCTM = function () {
  return { a: 1, d: 1, e: 0, f: 0, inverse() { return this; } };
};

globalThis.window = globalThis;
globalThis.location = { protocol: "file:" };
globalThis.navigator = {};
globalThis.document = {
  body: new FakeElement("body"),
  getElementById: elementFor,
  createElement: tag => new FakeElement(tag),
  createElementNS: (_namespace, tag) => new FakeElement(tag),
  querySelectorAll: selector => {
    if (selector === "#nodes .node") {
      return elements.nodes.children.filter(
        child => (child.getAttribute("class") || "").split(" ").includes("node")
      );
    }
    return [];
  },
  execCommand: () => true
};
globalThis.fetch = () => Promise.reject(new Error("no network in harness"));
globalThis.URL.createObjectURL = () => "blob:harness";
globalThis.URL.revokeObjectURL = () => {};

const SAMPLE = __SAMPLE_JSON__;

__VIEWER_SCRIPT__

const results = {};
function check(name, scenario) {
  try {
    scenario();
    results[name] = "pass";
  } catch (error) {
    results[name] = "fail: " + (error && error.message ? error.message : String(error));
  }
}
function assert(condition, message) { if (!condition) throw new Error(message); }
function clone(value) { return JSON.parse(JSON.stringify(value)); }
function status() { return elements.status.textContent; }
function nodeGroups() {
  return elements.nodes.children.filter(child => child.getAttribute("class") === "node");
}
const viewer = window.traceToPTViewer;

check("loads sample", () => {
  viewer.loadTopology(clone(SAMPLE));
  assert(status().indexOf("Loaded 7 nodes") === 0, status());
  assert(status().indexOf("5 links") > 0, status());
  assert(viewer.state.nodes.length === 7, "node count");
  assert(Object.keys(viewer.state.positions).length === 7, "positions");
  assert(Object.keys(viewer.state.ios).length === 7, "ios snippets");
  assert(nodeGroups().length === 7, "rendered nodes");
  assert(elements.links.children.length === 5, "rendered links");
});

check("restores canvas_position", () => {
  const topology = clone(SAMPLE);
  topology.nodes[0].canvas_position = { x: 300, y: 160 };
  viewer.loadTopology(topology);
  const position = viewer.state.positions[topology.nodes[0].id];
  assert(position.x === 300 && position.y === 160, JSON.stringify(position));
});

check("applies coordinate file", () => {
  const id = SAMPLE.nodes[0].id;
  viewer.loadTopology({ nodes: { [id]: { x: 420, y: 220 } } });
  const position = viewer.state.positions[id];
  assert(position.x === 420 && position.y === 220, JSON.stringify(position));
  assert(status().indexOf("Applied 1 coordinate") === 0, status());
});

check("coordinate file needs topology", () => {
  viewer.state.topology = null;
  viewer.loadTopology({ nodes: { abc: { x: 1, y: 2 } } });
  assert(status().indexOf("Load topology.json first") >= 0, status());
  viewer.loadTopology(clone(SAMPLE));
});

check("rejects manifest", () => {
  viewer.loadTopology({ devices: [] });
  assert(status().indexOf("pt_wiring_manifest.json") >= 0, status());
});

check("rejects garbage", () => {
  viewer.loadTopology([1, 2]);
  assert(status().indexOf("Unrecognised JSON") >= 0, status());
  viewer.loadTopology(42);
  assert(status().indexOf("Unrecognised JSON") >= 0, status());
});

check("rejects node without id", () => {
  const topology = clone(SAMPLE);
  delete topology.nodes[0].id;
  viewer.loadTopology(topology);
  assert(status().indexOf("has no string id") >= 0, status());
});

check("rejects duplicate node id", () => {
  const topology = clone(SAMPLE);
  const duplicate = topology.nodes[0].id;
  topology.nodes[1].id = duplicate;
  viewer.loadTopology(topology);
  assert(status().indexOf("duplicate node id") >= 0, status());
});

check("skips links with unknown endpoints", () => {
  const topology = clone(SAMPLE);
  topology.links.push({ id: "link_bad", source: topology.nodes[0].id, target: "ghost" });
  viewer.loadTopology(topology);
  assert(status().indexOf("1 link(s) skipped") >= 0, status());
  assert(viewer.state.links.length === 5, "kept links");
  assert(elements.links.children.length === 5, "rendered links");
});

check("shapes match device types", () => {
  viewer.loadTopology(clone(SAMPLE));
  const shapes = {};
  nodeGroups().forEach(group => { shapes[group.getAttribute("data-id")] = group.getAttribute("data-shape"); });
  const byType = {};
  viewer.state.nodes.forEach(node => {
    byType[(node.pt_mapping || {}).device_type || "unknown"] = shapes[node.id];
  });
  assert(byType.router === "hexagon", JSON.stringify(byType));
  assert(byType.switch === "square", JSON.stringify(byType));
  assert(byType.pc === "pill", JSON.stringify(byType));
  const synthetic = {
    schema_version: "1.0",
    nodes: [
      {
        id: "srv", label: "server", role: "l2_neighbor", addresses: [],
        confidence: { score: 0.8, level: "medium", reasons: [] },
        pt_mapping: { device_type: "server" }
      },
      {
        id: "mystery", label: "mystery", role: "host", addresses: [],
        confidence: { score: 0.4, level: "low", reasons: [] },
        pt_mapping: { device_type: "unknown" }
      }
    ],
    links: []
  };
  viewer.loadTopology(synthetic);
  const syntheticShapes = {};
  nodeGroups().forEach(group => { syntheticShapes[group.getAttribute("data-id")] = group.getAttribute("data-shape"); });
  assert(syntheticShapes.srv === "rack", JSON.stringify(syntheticShapes));
  assert(syntheticShapes.mystery === "dashed", JSON.stringify(syntheticShapes));
});

check("fit view shows all nodes", () => {
  viewer.loadTopology(clone(SAMPLE));
  const box = elements.svg.getAttribute("viewBox").split(" ").map(Number);
  Object.values(viewer.state.positions).forEach(position => {
    assert(position.x >= box[0] && position.x <= box[0] + box[2], "x " + JSON.stringify(position));
    assert(position.y >= box[1] && position.y <= box[1] + box[3], "y " + JSON.stringify(position));
  });
});

check("wheel zooms the view", () => {
  viewer.loadTopology(clone(SAMPLE));
  const before = Number(elements.svg.getAttribute("viewBox").split(" ")[2]);
  elements.svg.dispatch("wheel", { deltaY: -100, clientX: 300, clientY: 200 });
  const after = Number(elements.svg.getAttribute("viewBox").split(" ")[2]);
  assert(after < before, before + " -> " + after);
});

check("background drag pans", () => {
  viewer.loadTopology(clone(SAMPLE));
  const before = elements.svg.getAttribute("viewBox").split(" ").map(Number);
  elements.svg.dispatch("pointerdown", { clientX: 400, clientY: 300, pointerId: 5 });
  elements.svg.dispatch("pointermove", { clientX: 340, clientY: 260, pointerId: 5 });
  elements.svg.dispatch("pointerup", { pointerId: 5 });
  const after = elements.svg.getAttribute("viewBox").split(" ").map(Number);
  assert(after[0] > before[0] && after[1] > before[1], before + " -> " + after);
});

check("detail is descriptive", () => {
  viewer.loadTopology(clone(SAMPLE));
  nodeGroups()[0].dispatch("click");
  function text(element) {
    return (element.textContent || "") + element.children.map(child => text(child)).join(" ");
  }
  const content = text(elements.detailBody);
  assert(content.indexOf("Connections") >= 0, content.slice(0, 200));
  assert(content.indexOf("PT rationale") >= 0, content.slice(0, 200));
  assert(content.indexOf("Evidence") >= 0, content.slice(0, 200));
});

check("selection works with NodeList-like children", () => {
  viewer.loadTopology(clone(SAMPLE));
  const group = nodeGroups()[0];
  const children = group.children;
  // Real browsers expose an HTMLCollection without forEach.
  group.children = {
    length: children.length,
    [Symbol.iterator]: () => children[Symbol.iterator]()
  };
  group.dispatch("click");
  assert(viewer.state.selected === group.getAttribute("data-id"), "selection failed");
});

check("drags node with grid snapping", () => {
  viewer.loadTopology(clone(SAMPLE));
  const group = nodeGroups()[0];
  const id = group.getAttribute("data-id");
  const start = Object.assign({}, viewer.state.positions[id]);
  group.dispatch("pointerdown", { clientX: 100, clientY: 100 });
  group.dispatch("pointermove", { clientX: 133, clientY: 117 });
  group.dispatch("pointerup", {});
  const end = viewer.state.positions[id];
  assert(end.x % 20 === 0 && end.y % 20 === 0, JSON.stringify(end));
  assert(end.x !== start.x || end.y !== start.y, "did not move");
});

check("arrow key moves node", () => {
  viewer.loadTopology(clone(SAMPLE));
  const group = nodeGroups()[1];
  const id = group.getAttribute("data-id");
  const before = viewer.state.positions[id].x;
  group.dispatch("keydown", { key: "ArrowRight" });
  assert(viewer.state.positions[id].x === before + 20, "arrow move");
});

check("fit view sets viewBox", () => {
  viewer.loadTopology(clone(SAMPLE));
  elements.btnFit.dispatch("click");
  assert(elements.svg.getAttribute("viewBox"), "no viewBox");
});

check("exports coordinates", () => {
  viewer.loadTopology(clone(SAMPLE));
  elements.btnExport.dispatch("click");
  assert(status().indexOf("Exported topology_coordinates.json") >= 0, status());
});

check("search dims non-matching nodes", () => {
  viewer.loadTopology(clone(SAMPLE));
  elements.search.value = "gateway";
  elements.search.dispatch("input");
  const dimmed = nodeGroups().filter(
    group => group.children.some(child => child.getAttribute("opacity") === "0.35")
  );
  assert(dimmed.length > 0 && dimmed.length < nodeGroups().length, String(dimmed.length));
});

check("selects node and renders details", () => {
  viewer.loadTopology(clone(SAMPLE));
  const group = nodeGroups()[0];
  group.dispatch("click");
  assert(viewer.state.selected === group.getAttribute("data-id"), "selection");
  assert(elements.detailBody.children.length > 0, "no detail content");
});

console.log(JSON.stringify(results, null, 2));
