"use strict";

const $ = (id) => document.getElementById(id);
const data = JSON.parse($("atlas-data").textContent);
const { areas, rooms, elevators, comparisons, runs } = data;
const canvas = $("viewport");
const overlay = canvas.getContext("2d");
const terrain = $("terrain");
const scenery = terrain.getContext("2d");
const range = $("frame");
const screenSize = 256;
const terrainAreas = [
  ...Object.values(areas).filter((area) => area !== areas.crateria),
  areas.crateria,
];
const home = {
  x: 0, y: 0,
  width: Math.max(...Object.values(areas).map((a) => a.x + a.width)),
  height: Math.max(...Object.values(areas).map((a) => a.y + a.height)),
};
const css = getComputedStyle(document.documentElement);
const view = { x: 0, y: 0, scale: 1, width: 0, height: 0, dpr: 1 };
const imageCache = new Map();
const pointers = new Map();
let nativeIndex = 0;
let movie = 0;
let frame = runs[0].start;
let selected = 0;
let hovered = null;
let dragging = false;
let playing = false;
let playToken = 0;
let cameraDirty = true;
let paintPending = false;
let currentRegion = "all";

for (const [slug, area] of Object.entries(areas)) {
  $("region").add(new Option(area.name, slug));
}

function makePath(run) {
  const path = new Path2D();
  for (const visit of run.visits) {
    const room = rooms[visit.room];
    let last = null;
    for (const point of visit.samples) {
      if (!point) {
        last = null;
        continue;
      }
      const x = room.x + point[0];
      const y = room.y + point[1];
      if (last && Math.hypot(point[0] - last[0], point[1] - last[1]) <= 48) path.lineTo(x, y);
      else path.moveTo(x, y);
      last = point;
    }
  }
  return path;
}

runs.forEach((run, index) => {
  if (run.source.kind === "tas") {
    const alternate = nativeIndex++ > 0;
    run.color = css.getPropertyValue(alternate ? "--baseline" : "--primary").trim();
    run.dashes = alternate ? [2, 5] : [6, 5];
    run.weight = alternate ? 3.8 : 2.8;
  } else {
    run.color = css.getPropertyValue("--recording").trim();
    run.dashes = [];
    run.weight = 1.8;
  }
  run.path = makePath(run);
  run.visible = true;
  const label = document.createElement("label");
  label.className = "layer";
  label.title = run.source.backend;
  label.style.setProperty("--color", run.color);
  const check = document.createElement("input");
  check.type = "checkbox";
  check.checked = true;
  check.addEventListener("change", () => {
    run.visible = check.checked;
    updateComparison(currentSample());
    paint();
  });
  const swatch = document.createElement("i");
  swatch.setAttribute("aria-hidden", "true");
  if (run.dashes.length) swatch.style.borderTopStyle = run.dashes[0] === 2 ? "dotted" : "dashed";
  label.append(check, swatch, run.label);
  $("layer-options").append(label);
  $("movie").add(new Option(run.label, index));
});
$("movie").hidden = runs.length === 1;
$("timing-gaps").hidden = runs.length < 2;

function fitScale(rect, inset = 20) {
  return Math.min(Math.max(1, view.width - 2 * inset) / rect.width,
    Math.max(1, view.height - 2 * inset) / rect.height);
}

function centerOn(x, y) {
  view.x = view.width / 2 - x * view.scale;
  view.y = view.height / 2 - y * view.scale;
  paint(true);
}

function fit(rect, region = "", inset = 20) {
  view.scale = Math.min(fitScale(rect, inset), 5);
  currentRegion = region;
  centerOn(rect.x + rect.width / 2, rect.y + rect.height / 2);
}

function zoom(factor, x = view.width / 2, y = view.height / 2) {
  const next = Math.max(fitScale(home) * .7, Math.min(5, view.scale * factor));
  const ratio = next / view.scale;
  view.x = x - (x - view.x) * ratio;
  view.y = y - (y - view.y) * ratio;
  view.scale = next;
  currentRegion = "";
  paint(true);
}

function image(url) {
  if (!imageCache.has(url)) {
    const img = new Image();
    img.onload = () => paint(true);
    img.src = url;
    imageCache.set(url, img);
  }
  const img = imageCache.get(url);
  return img.complete && img.naturalWidth ? img : null;
}

function startLayer(ctx) {
  ctx.setTransform(view.dpr, 0, 0, view.dpr, 0, 0);
  ctx.clearRect(0, 0, view.width, view.height);
  ctx.translate(view.x, view.y);
  ctx.scale(view.scale, view.scale);
}

function drawTerrain() {
  startLayer(scenery);
  scenery.imageSmoothingEnabled = view.scale < .5;
  const left = -view.x / view.scale;
  const top = -view.y / view.scale;
  const right = left + view.width / view.scale;
  const bottom = top + view.height / view.scale;
  // Crateria's Statues Room occupies the shared top screen of Tourian's elevator.
  for (const area of terrainAreas) {
    const img = image(area.overview);
    if (img) scenery.drawImage(img, area.x, area.y, area.width, area.height);
    if (view.scale < .13) continue;
    for (const [x, y, width, height, url] of area.tiles) {
      if (x > right || y > bottom || x + width < left || y + height < top) continue;
      const tile = image(url);
      if (tile) scenery.drawImage(tile, x, y, width, height);
    }
  }
  // The elevator links come from the room graph. They are scenery rather
  // than interpolated Samus positions between samples.
  scenery.strokeStyle = "#627993";
  scenery.lineWidth = Math.max(1 / view.scale, 7);
  scenery.beginPath();
  for (const [x, y0, y1] of elevators) {
    scenery.moveTo(x, y0);
    scenery.lineTo(x, y1);
  }
  scenery.stroke();
  scenery.fillStyle = "#a7b8d0";
  for (const [x, y0, y1] of elevators) {
    for (const y of [y0, y1]) {
      scenery.beginPath();
      scenery.arc(x, y, 1.8 / view.scale, 0, Math.PI * 2);
      scenery.fill();
    }
  }
}

function drawMarker(visit, at, color, size) {
  const point = visit?.samples[at];
  if (!point) return;
  const room = rooms[visit.room];
  overlay.beginPath();
  overlay.arc(room.x + point[0], room.y + point[1], size / view.scale, 0, Math.PI * 2);
  overlay.lineWidth = 1.5 / view.scale;
  overlay.strokeStyle = "#0b1119";
  overlay.fillStyle = color;
  overlay.fill();
  overlay.stroke();
}

function outlineRoom(room) {
  if (!room.mask) {
    overlay.strokeRect(room.x, room.y, room.width, room.height);
    return;
  }
  overlay.beginPath();
  for (const [row, cells] of room.mask.entries()) {
    for (let col = 0; col < cells.length; col++) {
      if (cells[col] !== "1") continue;
      const x = room.x + col * screenSize;
      const y = room.y + row * screenSize;
      const borders = [
        [room.mask[row - 1]?.[col], x, y, x + screenSize, y],
        [room.mask[row + 1]?.[col], x, y + screenSize, x + screenSize, y + screenSize],
        [cells[col - 1], x, y, x, y + screenSize],
        [cells[col + 1], x + screenSize, y, x + screenSize, y + screenSize],
      ];
      for (const [neighbor, x1, y1, x2, y2] of borders) {
        if (neighbor === "1") continue;
        overlay.moveTo(x1, y1);
        overlay.lineTo(x2, y2);
      }
    }
  }
  overlay.stroke();
}

function drawOverlay() {
  startLayer(overlay);
  const current = currentSample();
  for (let i = runs.length - 1; i >= 0; i--) {
    const run = runs[i];
    if (!run.visible) continue;
    overlay.strokeStyle = run.color;
    overlay.lineWidth = run.weight / view.scale;
    overlay.globalAlpha = i === movie ? .96 : .82;
    overlay.lineCap = "round";
    overlay.lineJoin = "round";
    overlay.setLineDash(run.dashes.map((n) => n / view.scale));
    overlay.stroke(run.path);
  }
  overlay.globalAlpha = 1;
  overlay.setLineDash([]);
  if (hovered) {
    overlay.strokeStyle = "#ffffff7d";
    overlay.lineWidth = 1 / view.scale;
    outlineRoom(hovered);
  }
  for (const match of matchingVisits(current)) {
    drawMarker(match.visit, match.offset, match.run.color, 7);
  }
  if (runs[movie].visible) drawMarker(current.visit, current.offset, runs[movie].color, 5);
}

function paint(move = false) {
  cameraDirty ||= move;
  if (paintPending) return;
  paintPending = true;
  requestAnimationFrame(() => {
    paintPending = false;
    if (!view.width) return;
    if (cameraDirty) {
      drawTerrain();
      cameraDirty = false;
      $("magnification").value = `${(view.scale / fitScale(home)).toFixed(1)}×`;
      $("overview").setAttribute("aria-current", String(currentRegion === "all"));
      if (currentRegion) $("region").value = currentRegion === "all" ? "" : currentRegion;
    }
    drawOverlay();
  });
}

function currentSample() {
  const visit = runs[movie].visits[selected];
  return { visit, offset: frame - visit.start };
}

function matchingVisits(current) {
  if (!current.visit.samples[current.offset]) return [];
  const matches = [];
  for (const [index, run] of runs.entries()) {
    const match = comparisons[movie][index][selected];
    if (!run.visible || !match) continue;
    const offset = Math.round(current.offset * run.fps / runs[movie].fps);
    const visit = run.visits[match.visit];
    if (visit.samples[offset]) matches.push({ run, visit, offset, delta: match.delta });
  }
  return matches;
}

function updateComparison(current) {
  const point = current.visit.samples[current.offset];
  const readouts = matchingVisits(current).map((match) => {
    const other = match.visit.samples[match.offset];
    const distance = Math.hypot(point[0] - other[0], point[1] - other[1]);
    const frames = Math.round(match.delta * runs[movie].fps);
    const change = frames ? `${Math.abs(frames)}f ${frames < 0 ? "faster" : "slower"}` : "same room time";
    return `vs ${match.run.label} ${change} · ${distance.toFixed(1)} px`;
  });
  $("comparison").hidden = !readouts.length;
  $("comparison").textContent = readouts.join(" / ");
}

function timestamp(seconds) {
  const centis = Math.round(seconds * 100);
  const min = Math.floor(centis / 6000);
  return `${min}:${((centis % 6000) / 100).toFixed(2).padStart(5, "0")}`;
}

function roomAddress(visit) {
  return visit ? `0x${visit.room.toString(16).toUpperCase().padStart(4, "0")}` : null;
}

function updateGaps() {
  const run = runs[movie];
  const reference = runs[Number($("gap-reference").value)];
  if (!reference || reference === run) return;
  const matches = comparisons[movie][runs.indexOf(reference)]
    .flatMap((match, index) => match ? [{ ...match, index }] : []);
  const slower = matches.filter((match) => match.delta >= .005)
    .sort((a, b) => b.delta - a.delta);
  const list = $("gap-list");
  list.replaceChildren();
  $("gap-coverage").textContent = `${matches.length}/${run.visits.length} visits match by entry and exit rooms. `
    + (slower.length ? `Showing the ${Math.min(12, slower.length)} largest slower visits.` : "No slower matched visits.");
  for (const match of slower.slice(0, 12)) {
    const visit = run.visits[match.index];
    const button = document.createElement("button");
    button.type = "button";
    button.title = `${run.label} f${visit.start} · ${reference.label} f${reference.visits[match.visit].start}`;
    const name = document.createElement("span");
    name.textContent = rooms[visit.room].name;
    const delta = document.createElement("span");
    delta.textContent = `+${match.delta.toFixed(2)}s`;
    button.append(name, delta);
    button.onclick = () => {
      $("timing-gaps").open = false;
      pickVisit(match.index);
      $("rooms").focus();
    };
    const item = document.createElement("li");
    item.append(button);
    list.append(item);
  }
}

function setFrame(requested) {
  const run = runs[movie];
  frame = Math.max(run.start, Math.min(run.end - 1, requested));
  selected = Math.max(0, run.visits.findLastIndex((visit) => visit.start <= frame));
  const current = currentSample();
  const room = rooms[current.visit.room];
  const point = current.visit.samples[current.offset];
  range.value = frame - run.start;
  range.setAttribute("aria-valuetext", `Movie frame ${frame}`);
  $("rooms").value = selected;
  $("prev").disabled = frame === run.start;
  $("next").disabled = frame === run.end - 1;
  $("time").value = `${timestamp((frame - run.start) / run.fps)} / ${timestamp((run.end - run.start) / run.fps)}`;
  const xy = point ? `(${point[0].toFixed(1)}, ${point[1].toFixed(1)}) px` : "center unavailable";
  $("position").textContent = `${room.name} · f${frame.toLocaleString()} · ${xy}`;
  const edge = run.visits.slice(Math.max(0, selected - 1), selected + 2).map(roomAddress).join(" → ");
  $("passage").textContent = `${edge} · frames [${current.visit.start}, ${current.visit.start + current.visit.samples.length})`;
  updateComparison(current);
  if ($("follow").checked && point) {
    currentRegion = "";
    centerOn(room.x + point[0], room.y + point[1]);
  }
  paint();
}

function stop() {
  playToken++;
  playing = false;
  $("play").textContent = "Play";
}

function play() {
  if (playing) return stop();
  const run = runs[movie];
  if (frame === run.end - 1) setFrame(run.start);
  playing = true;
  $("play").textContent = "Pause";
  let previous = performance.now();
  let playhead = frame;
  const token = ++playToken;
  const tick = (now) => {
    if (token !== playToken) return;
    playhead += Math.min(now - previous, 100) * run.fps * Number($("speed").value) / 1000;
    previous = now;
    if (Math.floor(playhead) !== frame) setFrame(Math.floor(playhead));
    if (frame === run.end - 1) stop();
    else requestAnimationFrame(tick);
  };
  requestAnimationFrame(tick);
}

function pickVisit(index, move = true) {
  stop();
  const visit = runs[movie].visits[index];
  setFrame(visit.start + Math.max(0, visit.samples.findIndex(Boolean)));
  if (move) fit(rooms[visit.room], "", 68);
}

function chooseMovie(index) {
  stop();
  const previousMovie = movie;
  const match = comparisons[previousMovie][index][selected];
  movie = index;
  const run = runs[index];
  const reference = $("gap-reference");
  const previousReference = reference.value;
  reference.replaceChildren();
  for (const [i, other] of runs.entries()) {
    if (i !== index) reference.add(new Option(other.label, i));
  }
  if (previousReference && Number(previousReference) !== index) reference.value = previousReference;
  else if (previousMovie !== index) reference.value = String(previousMovie);
  updateGaps();
  const repeats = new Map();
  $("rooms").replaceChildren();
  run.visits.forEach((visit, i) => {
    const name = rooms[visit.room].name;
    const n = (repeats.get(visit.room) || 0) + 1;
    repeats.set(visit.room, n);
    $("rooms").add(new Option(`${name}${n > 1 ? ` (visit ${n})` : ""}`, i));
  });
  range.max = run.end - run.start - 1;
  pickVisit(match?.visit ?? 0, Boolean(match));
}

function pointerPos(event) {
  const rect = canvas.getBoundingClientRect();
  return { x: event.clientX - rect.left, y: event.clientY - rect.top };
}

function roomAt(point) {
  const x = (point.x - view.x) / view.scale;
  const y = (point.y - view.y) / view.scale;
  const candidates = Object.values(rooms).filter((room) => {
    const dx = x - room.x;
    const dy = y - room.y;
    if (dx < 0 || dy < 0 || dx >= room.width || dy >= room.height) return false;
    return !room.mask || room.mask[Math.floor(dy / screenSize)]?.[Math.floor(dx / screenSize)] === "1";
  });
  return candidates.reduce((best, room) => (
    !best || room.width * room.height < best.width * best.height ? room : best
  ), null);
}

function showHover(point) {
  hovered = point ? roomAt(point) : null;
  const label = $("hover");
  const elevator = point && elevators.find(([x, y0, y1]) =>
    Math.abs(point.x - (view.x + x * view.scale)) <= 5 &&
    point.y >= view.y + y0 * view.scale - 5 && point.y <= view.y + y1 * view.scale + 5);
  const name = hovered?.name || elevator?.[3];
  label.hidden = !name;
  if (name) {
    label.textContent = name;
    label.style.left = `${Math.min(point.x + 13, view.width - label.offsetWidth - 5)}px`;
    label.style.top = `${Math.min(point.y + 13, view.height - label.offsetHeight - 5)}px`;
  }
  paint();
}

canvas.addEventListener("wheel", (event) => {
  event.preventDefault();
  const point = pointerPos(event);
  const delta = event.deltaY * (event.deltaMode ? 18 : 1);
  zoom(Math.exp(-Math.max(-180, Math.min(180, delta)) * .004), point.x, point.y);
  showHover(null);
}, { passive: false });

canvas.addEventListener("pointerdown", (event) => {
  if (event.button !== 0) return;
  if (!pointers.size) dragging = false;
  if (pointers.size >= 2) return;
  canvas.setPointerCapture(event.pointerId);
  const point = pointerPos(event);
  pointers.set(event.pointerId, { ...point, start: point });
});

canvas.addEventListener("pointermove", (event) => {
  const next = pointerPos(event);
  const old = pointers.get(event.pointerId);
  if (!old) {
    if (!pointers.size && event.pointerType === "mouse") showHover(next);
    return;
  }
  pointers.set(event.pointerId, { ...next, start: old.start });
  if (pointers.size === 2) {
    const other = [...pointers.entries()].find(([id]) => id !== event.pointerId)[1];
    const before = Math.hypot(old.x - other.x, old.y - other.y);
    const after = Math.hypot(next.x - other.x, next.y - other.y);
    view.x += (next.x - old.x) / 2;
    view.y += (next.y - old.y) / 2;
    if (before > 1) zoom(after / before, (next.x + other.x) / 2, (next.y + other.y) / 2);
    dragging = true;
  } else {
    if (!dragging && Math.hypot(next.x - old.start.x, next.y - old.start.y) < 4) return;
    dragging = true;
    view.x += next.x - old.x;
    view.y += next.y - old.y;
  }
  currentRegion = "";
  showHover(null);
  paint(true);
});

canvas.addEventListener("pointerup", (event) => {
  if (!pointers.delete(event.pointerId) || dragging) return;
  const room = roomAt(pointerPos(event));
  if (!room) return;
  const visits = runs[movie].visits;
  const index = visits.findIndex((visit, i) => i >= selected && rooms[visit.room] === room);
  const earlier = index === -1 ? visits.findIndex((visit) => rooms[visit.room] === room) : index;
  if (earlier !== -1) pickVisit(earlier);
  else fit(room, "", 68);
});
canvas.addEventListener("pointercancel", (event) => pointers.delete(event.pointerId));
canvas.addEventListener("pointerleave", () => showHover(null));
canvas.addEventListener("keydown", (event) => {
  const shifts = { ArrowLeft: [60, 0], ArrowRight: [-60, 0], ArrowUp: [0, 60], ArrowDown: [0, -60] };
  if (event.key === "+" || event.key === "=") zoom(1.5);
  else if (event.key === "-") zoom(1 / 1.5);
  else if (shifts[event.key]) {
    view.x += shifts[event.key][0];
    view.y += shifts[event.key][1];
    currentRegion = "";
    paint(true);
  } else return;
  event.preventDefault();
});

$("overview").onclick = () => {
  $("follow").checked = false;
  fit(home, "all");
};
$("region").onchange = () => {
  const region = $("region").value;
  $("follow").checked = false;
  fit(region ? areas[region] : home, region || "all");
};
$("zoom-in").onclick = () => zoom(1.5);
$("zoom-out").onclick = () => zoom(1 / 1.5);
$("play").onclick = play;
$("prev").onclick = () => { stop(); setFrame(frame - 1); };
$("next").onclick = () => { stop(); setFrame(frame + 1); };
$("follow").onchange = () => setFrame(frame);
$("movie").onchange = () => chooseMovie(Number($("movie").value));
$("gap-reference").onchange = updateGaps;
$("rooms").onchange = () => pickVisit(Number($("rooms").value));
range.oninput = () => { stop(); setFrame(runs[movie].start + Number(range.value)); };
new ResizeObserver(() => {
  const w = canvas.clientWidth;
  const h = canvas.clientHeight;
  if (!w || !h) return;
  const previousWidth = view.width;
  const previousHeight = view.height;
  view.width = w;
  view.height = h;
  view.dpr = window.devicePixelRatio || 1;
  for (const layer of [canvas, terrain]) {
    layer.width = Math.round(w * view.dpr);
    layer.height = Math.round(h * view.dpr);
  }
  if (currentRegion) fit(currentRegion === "all" ? home : areas[currentRegion], currentRegion);
  else {
    view.x += (w - previousWidth) / 2;
    view.y += (h - previousHeight) / 2;
    paint(true);
  }
}).observe($("map"));
chooseMovie(0);
