// Site preview scenarios. The Python test prepends tests/dom_mock.js, the
// sample topology, and the script from site/app.js.

const results = {};
function check(name, scenario) {
  try {
    scenario();
    results[name] = "pass";
  } catch (error) {
    results[name] = "fail: " + (error && error.message ? error.message : String(error));
  }
}
function status() { return elements["viewer-status"].textContent; }
function nodeGroups() {
  return elements["site-nodes"].children.filter(
    child => (child.getAttribute("class") || "").split(" ").includes("site-node")
  );
}
const site = window.traceToPTPreview;

check("site loads sample", () => {
  site.load(clone(SAMPLE));
  assert(status().indexOf("Loaded 7 nodes") === 0, status());
  assert(site.state.nodes.length === 7, "node count");
  assert(Object.keys(site.state.positions).length === 7, "positions");
  assert(nodeGroups().length === 7, "rendered nodes");
  assert(elements["site-links"].children.length === 5, "rendered links");
});

check("site restores canvas_position", () => {
  const topology = clone(SAMPLE);
  topology.nodes[0].canvas_position = { x: 261, y: 143 };
  site.load(topology);
  const position = site.state.positions[topology.nodes[0].id];
  assert(position.x === 260 && position.y === 140, JSON.stringify(position));
});

check("site rejects node without id", () => {
  const topology = clone(SAMPLE);
  delete topology.nodes[0].id;
  site.load(topology);
  assert(status().indexOf("has no string id") >= 0, status());
});

check("site rejects duplicate node id", () => {
  const topology = clone(SAMPLE);
  topology.nodes[1].id = topology.nodes[0].id;
  site.load(topology);
  assert(status().indexOf("duplicate node id") >= 0, status());
});

check("site skips links with unknown endpoints", () => {
  const topology = clone(SAMPLE);
  topology.links.push({ id: "link_bad", source: topology.nodes[0].id, target: "ghost" });
  site.load(topology);
  assert(status().indexOf("1 link(s) skipped") >= 0, status());
  assert(site.state.links.length === 5, "kept links");
});

check("site shapes match device types", () => {
  site.load(clone(SAMPLE));
  const shapes = {};
  nodeGroups().forEach(group => { shapes[group.getAttribute("data-id")] = group.getAttribute("data-shape"); });
  const byType = {};
  site.state.nodes.forEach(node => {
    byType[(node.pt_mapping || {}).device_type || "unknown"] = shapes[node.id];
  });
  assert(byType.router === "hexagon", JSON.stringify(byType));
  assert(byType.switch === "square", JSON.stringify(byType));
  assert(byType.pc === "pill", JSON.stringify(byType));
});

check("site detail is descriptive", () => {
  site.load(clone(SAMPLE));
  nodeGroups()[0].dispatch("click");
  function text(element) {
    return (element.textContent || "") + element.children.map(child => text(child)).join(" ");
  }
  const content = text(elements["node-detail"]);
  assert(content.indexOf("Connections") >= 0, content.slice(0, 200));
  assert(content.indexOf("PT rationale") >= 0, content.slice(0, 200));
});

check("site drags node with grid snapping", () => {
  site.load(clone(SAMPLE));
  const group = nodeGroups()[0];
  const id = group.getAttribute("data-id");
  const start = Object.assign({}, site.state.positions[id]);
  group.dispatch("pointerdown", { clientX: 100, clientY: 100 });
  group.dispatch("pointermove", { clientX: 137, clientY: 111 });
  group.dispatch("pointerup", {});
  const end = site.state.positions[id];
  assert(end.x % 20 === 0 && end.y % 20 === 0, JSON.stringify(end));
  assert(end.x !== start.x || end.y !== start.y, "did not move");
});

check("site selects node and renders details", () => {
  site.load(clone(SAMPLE));
  const group = nodeGroups()[0];
  group.dispatch("click");
  assert(site.state.selected === group.getAttribute("data-id"), "selection");
  assert(elements["node-detail"].children.length > 0, "no detail content");
});

check("site exports topology with canvas_position", () => {
  site.load(clone(SAMPLE));
  elements["viewer-download"].dispatch("click");
  assert(status().indexOf("Exported topology.json") >= 0, status());
});

console.log(JSON.stringify(results, null, 2));
