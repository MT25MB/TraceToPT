(function () {
  "use strict";

  const NS = "http://www.w3.org/2000/svg";
  const GRID = 20;
  const svg = document.getElementById("topology-svg");
  const linksLayer = document.getElementById("site-links");
  const nodesLayer = document.getElementById("site-nodes");
  const status = document.getElementById("viewer-status");
  const detail = document.getElementById("node-detail");

  const state = { graph: null, nodes: [], links: [], positions: {}, selected: null, drag: null };

  function make(name, attrs, parent) {
    const node = document.createElementNS(NS, name);
    Object.keys(attrs || {}).forEach(function (key) {
      node.setAttribute(key, String(attrs[key]));
    });
    if (parent) parent.appendChild(node);
    return node;
  }

  function tier(role) {
    return { gateway: 0, host: 1, l2_neighbor: 1, route_next_hop: 2, l3_hop: 3 }[role || ""] || 2;
  }

  function initialPositions() {
    const groups = {};
    const positions = {};
    state.nodes.forEach(function (node) {
      const saved = node.canvas_position || {};
      const x = Number(saved.x);
      const y = Number(saved.y);
      if (Number.isFinite(x) && Number.isFinite(y)) {
        positions[String(node.id)] = {
          x: Math.round(x / GRID) * GRID,
          y: Math.round(y / GRID) * GRID,
          tier: tier(node.role)
        };
        return;
      }
      const key = tier(node.role);
      (groups[key] = groups[key] || []).push(String(node.id));
    });
    Object.keys(groups).forEach(function (key) {
      const ids = groups[key].sort();
      const level = Number(key);
      ids.forEach(function (id, index) {
        const x = Math.round((450 + (index - (ids.length - 1) / 2) * 230) / GRID) * GRID;
        const y = Math.round((100 + level * 125) / GRID) * GRID;
        positions[id] = { x: x, y: y, tier: level };
      });
    });
    return positions;
  }

  function fitView() {
    if (!state.nodes.length) return;
    const xs = state.nodes.map(function (node) { return state.positions[node.id].x; });
    const ys = state.nodes.map(function (node) { return state.positions[node.id].y; });
    const minX = Math.min.apply(null, xs);
    const minY = Math.min.apply(null, ys);
    const width = Math.max(600, Math.max.apply(null, xs) - minX + 220);
    const height = Math.max(400, Math.max.apply(null, ys) - minY + 170);
    svg.setAttribute("viewBox", [minX - 110, minY - 85, width, height].join(" "));
  }

  function badgeFill(level) {
    return level === "high" ? "#2e5a4c" : level === "medium" ? "#956400" : "#9b3f3b";
  }

  function drawLinks() {
    while (linksLayer.firstChild) linksLayer.removeChild(linksLayer.firstChild);
    state.links.forEach(function (link) {
      const a = state.positions[link.source];
      const b = state.positions[link.target];
      if (!a || !b) return;
      const line = make("line", { x1: a.x, y1: a.y, x2: b.x, y2: b.y }, linksLayer);
      const title = make("title", {}, line);
      title.textContent = link.type + " · " + (link.evidence || []).join(", ");
    });
  }

  function drawNodes() {
    while (nodesLayer.firstChild) nodesLayer.removeChild(nodesLayer.firstChild);
    state.nodes.forEach(function (node) {
      const pos = state.positions[node.id];
      const conf = node.confidence || {};
      const group = make("g", {
        "class": "site-node" + (state.selected === node.id ? " selected" : ""),
        "data-id": node.id,
        transform: "translate(" + pos.x + "," + pos.y + ")",
        tabindex: "0",
        role: "button",
        "aria-label": node.label + ", confidence " + (conf.level || "unknown")
      }, nodesLayer);
      make("rect", { "class": "node-box", x: -88, y: -28, width: 176, height: 56, rx: 3 }, group);
      const label = make("text", { "class": "node-label", x: -76, y: -6 }, group);
      label.textContent = String(node.label || node.id).slice(0, 24);
      const sub = make("text", { "class": "node-sub", x: -76, y: 13 }, group);
      sub.textContent = ((node.addresses || [])[0] || node.mac || node.role || "").slice(0, 28);
      const badgeLevel = ["high", "medium", "low"].indexOf(conf.level) >= 0 ? conf.level : "low";
      const badge = make("g", {
        "class": "badge" + (badgeLevel === "medium" ? " mid" : ""),
        transform: "translate(50,-23)"
      }, group);
      make("rect", { x: 0, y: 0, width: 36, height: 15, rx: 2, fill: badgeFill(badgeLevel) }, badge);
      const score = make("text", { x: 18, y: 10.5, "text-anchor": "middle" }, badge);
      score.textContent = Number(conf.score || 0).toFixed(2);

      group.addEventListener("pointerdown", function (event) {
        if (event.button !== undefined && event.button !== 0) return;
        event.preventDefault();
        try { group.setPointerCapture(event.pointerId); } catch (error) { /* synthetic pointer */ }
        const matrix = svg.getScreenCTM();
        state.drag = {
          id: node.id,
          group: group,
          pointerId: event.pointerId,
          startX: event.clientX,
          startY: event.clientY,
          originX: pos.x,
          originY: pos.y,
          scale: matrix && matrix.a ? matrix.a : 1
        };
        select(node.id);
      });
      group.addEventListener("pointermove", function (event) {
        const drag = state.drag;
        if (!drag || drag.id !== node.id) return;
        const point = state.positions[node.id];
        point.x = Math.round((drag.originX + (event.clientX - drag.startX) / drag.scale) / GRID) * GRID;
        point.y = Math.round((drag.originY + (event.clientY - drag.startY) / drag.scale) / GRID) * GRID;
        group.setAttribute("transform", "translate(" + point.x + "," + point.y + ")");
        drawLinks();
        status.textContent = node.id + ": x=" + point.x + ", y=" + point.y;
      });
      function end(event) {
        if (!state.drag) return;
        try { state.drag.group.releasePointerCapture(event.pointerId); } catch (error) { /* noop */ }
        state.drag = null;
      }
      group.addEventListener("pointerup", end);
      group.addEventListener("pointercancel", end);
      group.addEventListener("click", function (event) { event.stopPropagation(); select(node.id); });
      group.addEventListener("keydown", function (event) {
        if (event.key === "Enter" || event.key === " ") {
          event.preventDefault();
          select(node.id);
        } else if (event.key.indexOf("Arrow") === 0) {
          event.preventDefault();
          const point = state.positions[node.id];
          if (event.key === "ArrowLeft") point.x -= GRID;
          if (event.key === "ArrowRight") point.x += GRID;
          if (event.key === "ArrowUp") point.y -= GRID;
          if (event.key === "ArrowDown") point.y += GRID;
          group.setAttribute("transform", "translate(" + point.x + "," + point.y + ")");
          drawLinks();
        }
      });
    });
  }

  function add(parent, tag, text) {
    const element = document.createElement(tag);
    element.textContent = text === undefined || text === null ? "n/a" : String(text);
    parent.appendChild(element);
    return element;
  }

  function starterIos(node) {
    const pt = node.pt_mapping || {};
    const type = pt.device_type || "unknown";
    const lines = ["! Starter IOS: verify before applying", "enable", "configure terminal", "!"];
    const iface = pt.interface_hint || "FastEthernet0";
    const address = (node.addresses || [])[0] || "";
    lines.push("interface " + iface);
    if (type === "switch") {
      lines.push(" switchport mode access", " no shutdown");
    } else if (address) {
      const parts = address.split("/");
      if (parts.length === 2) {
        const prefix = Math.max(0, Math.min(32, Number(parts[1]) || 24));
        const mask = prefix === 0 ? 0 : (0xffffffff << (32 - prefix)) >>> 0;
        const dotted = [(mask >>> 24) & 255, (mask >>> 16) & 255, (mask >>> 8) & 255, mask & 255].join(".");
        lines.push(" ip address " + parts[0] + " " + dotted);
      } else {
        lines.push(" ip address " + address + " 255.255.255.0", " ! ASSUMPTION: /24 assumed");
      }
      lines.push(" no shutdown");
    } else {
      lines.push(" ip address dhcp");
    }
    lines.push("end", "write memory", "");
    return lines.join("\n");
  }

  function select(id) {
    state.selected = id;
    drawNodes();
    const node = state.nodes.find(function (item) { return item.id === id; });
    if (!node) return;
    detail.innerHTML = "";
    add(detail, "h3", node.label || node.id);
    add(detail, "p", "Confidence: " + (node.confidence || {}).level + " (" + (node.confidence || {}).score + ")");
    const list = document.createElement("dl");
    [
      ["Role", node.role],
      ["Addresses", (node.addresses || []).join(", ")],
      ["MAC", node.mac],
      ["OUI", (node.vendor_hint || {}).vendor],
      ["PT model", (node.pt_mapping || {}).pt_model]
    ].forEach(function (pair) {
      add(list, "dt", pair[0]);
      add(list, "dd", pair[1]);
    });
    detail.appendChild(list);
    add(detail, "p", "Evidence: " + (node.evidence || []).join(", "));
    add(detail, "p", "Reasons: " + ((node.confidence || {}).reasons || []).join("; "));
    add(detail, "p", "Starter IOS");
    const pre = document.createElement("pre");
    pre.textContent = starterIos(node);
    detail.appendChild(pre);
    const copy = document.createElement("button");
    copy.type = "button";
    copy.className = "copy";
    copy.textContent = "Copy IOS";
    copy.addEventListener("click", function () { copyText(pre.textContent, copy); });
    detail.appendChild(copy);
  }

  function copyText(text, button) {
    function done(ok) {
      button.textContent = ok ? "Copied" : "Select text";
      window.setTimeout(function () { button.textContent = button.dataset.original || "Copy"; }, 1400);
    }
    button.dataset.original = button.textContent;
    if (navigator.clipboard && navigator.clipboard.writeText) {
      navigator.clipboard.writeText(text).then(function () { done(true); }, function () { done(false); });
    } else {
      const area = document.createElement("textarea");
      area.value = text;
      area.style.position = "fixed";
      area.style.opacity = "0";
      document.body.appendChild(area);
      area.select();
      let ok = false;
      try { ok = document.execCommand("copy"); } catch (error) { ok = false; }
      area.remove();
      done(ok);
    }
  }

  document.querySelectorAll(".copy[data-copy]").forEach(function (button) {
    button.addEventListener("click", function () {
      const block = document.getElementById(button.dataset.copy);
      if (block) copyText(block.innerText, button);
    });
  });

  document.getElementById("viewer-reset").addEventListener("click", function () {
    state.positions = initialPositions();
    state.selected = null;
    fitView();
    drawLinks();
    drawNodes();
    detail.innerHTML = '<p class="muted">Select a node to see what was observed.</p>';
    status.textContent = "Layout reset";
  });

  document.getElementById("viewer-download").addEventListener("click", function () {
    if (!state.graph) return;
    const updated = JSON.parse(JSON.stringify(state.graph));
    updated.nodes.forEach(function (node) {
      const point = state.positions[node.id];
      node.canvas_position = { x: point.x, y: point.y };
    });
    const blob = new Blob([JSON.stringify(updated, null, 2) + "\n"], { type: "application/json" });
    const url = URL.createObjectURL(blob);
    const link = document.createElement("a");
    link.href = url;
    link.download = "topology.json";
    document.body.appendChild(link);
    link.click();
    link.remove();
    window.setTimeout(function () { URL.revokeObjectURL(url); }, 0);
    status.textContent = "Exported topology.json with the current layout";
  });

  document.getElementById("viewer-file").addEventListener("change", function (event) {
    const file = event.target.files && event.target.files[0];
    if (!file) return;
    const reader = new FileReader();
    reader.onload = function () {
      try {
        load(JSON.parse(reader.result));
        status.textContent = "Loaded " + file.name;
      } catch (error) {
        status.textContent = "Could not parse " + file.name;
      }
    };
    reader.readAsText(file);
  });

  svg.addEventListener("click", function () {
    state.selected = null;
    drawNodes();
    detail.innerHTML = '<p class="muted">Select a node to see what was observed.</p>';
  });

  function load(graph) {
    if (!graph || !Array.isArray(graph.nodes)) {
      status.textContent = "Invalid topology: missing nodes array";
      return;
    }
    const seen = new Set();
    for (let index = 0; index < graph.nodes.length; index += 1) {
      const id = graph.nodes[index] && graph.nodes[index].id;
      if (typeof id !== "string" || !id.trim()) {
        status.textContent = "Invalid topology: nodes[" + index + "] has no string id";
        return;
      }
      if (seen.has(id)) {
        status.textContent = "Invalid topology: duplicate node id '" + id + "'";
        return;
      }
      seen.add(id);
    }
    state.graph = graph;
    state.nodes = graph.nodes.slice();
    const allLinks = Array.isArray(graph.links) ? graph.links : [];
    state.links = allLinks.filter(function (link) {
      return link && seen.has(link.source) && seen.has(link.target);
    });
    const skipped = allLinks.length - state.links.length;
    state.positions = initialPositions();
    state.selected = null;
    fitView();
    drawLinks();
    drawNodes();
    status.textContent = "Loaded " + state.nodes.length + " nodes · " + state.links.length + " links" +
      (skipped ? " · " + skipped + " link(s) skipped: unknown endpoint" : "");
  }

  const config = window.TraceToPTSite || {};
  const localPath = config.samplePath || "sample_topology.json";
  fetch(localPath)
    .then(function (response) {
      if (!response.ok) throw new Error("local sample unavailable");
      return response.json();
    })
    .then(load)
    .catch(function () {
      if (!config.rawSampleUrl) {
        status.textContent = "Serve this folder over HTTP to load the sample";
        return null;
      }
      return fetch(config.rawSampleUrl).then(function (response) { return response.json(); }).then(load);
    })
    .catch(function () {
      status.textContent = "Sample unavailable; check site/sample_topology.json";
    });

  window.traceToPTPreview = { load: load, state: state };
})();
