"use strict";

const $ = (id) => document.getElementById(id);
const { run, baseline, comparison, rooms, areas } = JSON.parse($("route-data").textContent);
const visits = run.visits;
const video = $("replay");
const scrub = $("scrub");
const canvas = $("map");
const ctx = canvas.getContext("2d");
const css = getComputedStyle(document.documentElement);
const colors = { current: css.getPropertyValue("--current"), baseline: css.getPropertyValue("--base") };
const images = new Map();
const visitButtons = new Map();
let selection = 0;
let offset = 0;
let mode = "room";
let projection;
let playing = false;
let playbackId = 0;
let hasVideo = Boolean(run.video);

function clock(seconds) {
  const centis = Math.floor(Math.max(0, seconds) * 100 + 1e-8);
  const rest = String(Math.floor(centis / 100) % 60).padStart(2, "0");
  return `${Math.floor(centis / 6000)}:${rest}.${String(centis % 100).padStart(2, "0")}`;
}

function signed(seconds) {
  if (Math.abs(seconds) < 0.0005) return "0.00 s";
  return `${seconds < 0 ? "−" : "+"}${Math.abs(seconds).toFixed(2)} s`;
}

function roomHex(id) {
  return `$${id.toString(16).toUpperCase().padStart(4, "0")}`;
}

function renderVisits() {
  const root = $("visits");
  root.replaceChildren();
  visitButtons.clear();
  let lastArea;
  visits.forEach((visit, i) => {
    const match = comparison[i];
    const changed = !match || Math.abs(match.delta) > .001 || match.peak?.px >= 8;
    if ($("changed").checked && !changed) return;
    const room = rooms[visit.room];
    if (lastArea !== room.area) {
      const chapter = document.createElement("h3");
      chapter.className = "chapter eyebrow";
      chapter.textContent = areas[room.area].name;
      root.append(chapter);
      lastArea = room.area;
    }
    const button = document.createElement("button");
    button.type = "button";
    button.className = "visit";
    button.setAttribute("aria-current", String(i === selection));
    const num = document.createElement("small");
    const name = document.createElement("span");
    const time = document.createElement("small");
    num.textContent = String(i + 1).padStart(2, "0");
    name.textContent = room.name;
    time.textContent = match ? signed(match.delta) : clock(visit.samples.length / run.fps);
    if (match) time.className = match.delta < -.001 ? "gain" : match.delta > .001 ? "loss" : "";
    button.append(num, name, time);
    button.addEventListener("click", () => { pause(); selectVisit(i); });
    root.append(button);
    visitButtons.set(i, button);
  });
  $("route-count").textContent = `${visitButtons.size} of ${visits.length} visits`;
}

function tracePath(visit, color, dashed) {
  const room = rooms[visit.room];
  const { x, y, scale } = projection;
  ctx.beginPath();
  let previous = null;
  for (const point of visit.samples) {
    if (!point) {
      previous = null;
      continue;
    }
    const px = x + (room.x + point[0]) * scale;
    const py = y + (room.y + point[1]) * scale;
    if (previous && Math.hypot(point[0] - previous[0], point[1] - previous[1]) <= 48) {
      ctx.lineTo(px, py);
    } else {
      ctx.moveTo(px, py);
    }
    previous = point;
  }
  ctx.strokeStyle = color;
  ctx.lineWidth = dashed ? 3.2 : 2.1;
  ctx.lineCap = "round";
  ctx.lineJoin = "round";
  ctx.setLineDash(dashed ? [3, 4] : []);
  ctx.stroke();
  ctx.setLineDash([]);
}

function drawMap() {
  const visit = visits[selection];
  const room = rooms[visit.room];
  const area = areas[room.area];
  const image = images.get(room.area);
  const w = canvas.clientWidth;
  const h = canvas.clientHeight;
  if (!w || !h) return;
  const dpr = window.devicePixelRatio || 1;
  canvas.width = Math.round(w * dpr);
  canvas.height = Math.round(h * dpr);
  ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
  ctx.imageSmoothingEnabled = false;
  const box = mode === "room" ? room : { ...area, x: 0, y: 0 };
  const scale = Math.min((w - 32) / box.width, (h - 32) / box.height);
  const left = (w - box.width * scale) / 2;
  const top = (h - box.height * scale) / 2;
  projection = { x: left - box.x * scale, y: top - box.y * scale, scale };
  const imageReady = image?.complete && image.naturalWidth === area.width && image.naturalHeight === area.height;
  if (imageReady) {
    ctx.globalAlpha = .64;
    ctx.drawImage(image, box.x, box.y, box.width, box.height, left, top, box.width * scale, box.height * scale);
    ctx.globalAlpha = 1;
  }
  $("map-source").textContent = imageReady ? "Editor basemap" : "Room geometry";
  ctx.strokeStyle = "#45555d";
  ctx.lineWidth = 1;
  ctx.strokeRect(left, top, box.width * scale, box.height * scale);
  const { x, y } = projection;
  if (mode === "area") {
    ctx.globalAlpha = .44;
    for (const item of visits) {
      if (rooms[item.room].area === room.area && item !== visit) tracePath(item, colors.current, false);
    }
    ctx.globalAlpha = 1;
    ctx.strokeStyle = colors.current;
    ctx.strokeRect(x + room.x * scale, y + room.y * scale, room.width * scale, room.height * scale);
  }
  const match = comparison[selection];
  if (match) tracePath(baseline.visits[match.visit], colors.baseline, true);
  tracePath(visit, colors.current, false);
  updateMarkers();
}

function placeMarker(el, room, point) {
  el.hidden = !point || !projection;
  if (el.hidden) return;
  el.style.left = `${projection.x + (room.x + point[0]) * projection.scale}px`;
  el.style.top = `${projection.y + (room.y + point[1]) * projection.scale}px`;
}

function updateMarkers() {
  const visit = visits[selection];
  const room = rooms[visit.room];
  const match = comparison[selection];
  const baseOffset = baseline ? Math.round(offset * baseline.fps / run.fps) : 0;
  placeMarker($("marker"), room, visit.samples[offset]);
  placeMarker($("base-marker"), room, match && baseline.visits[match.visit].samples[baseOffset]);
}

function showFrame(nextOffset, sync = true) {
  const visit = visits[selection];
  offset = Math.max(0, Math.min(visit.samples.length - 1, nextOffset));
  const frame = visit.start + offset;
  const secs = (frame - run.start) / run.fps;
  const point = visit.samples[offset];
  scrub.value = offset;
  scrub.setAttribute("aria-valuetext", `Frame ${offset + 1} of ${visit.samples.length}`);
  $("frame").textContent = `Tape frame ${frame.toLocaleString()} · room frame ${offset + 1}/${visit.samples.length}`;
  $("time").textContent = `${clock(secs)} / ${clock((run.end - run.start) / run.fps)}`;
  $("coords").textContent = point ? `Center (${point[0].toFixed(2)}, ${point[1].toFixed(2)}) px` : "Center unavailable · room transition or cutscene";
  $("prev").disabled = frame === run.start;
  $("next").disabled = frame === run.end - 1;
  updateMarkers();
  if (sync && hasVideo) video.currentTime = secs + .5 / run.fps;
}

function selectVisit(index, initialOffset, sync = true) {
  visitButtons.get(selection)?.setAttribute("aria-current", "false");
  selection = index;
  const button = visitButtons.get(index);
  button?.setAttribute("aria-current", "true");
  if (button) {
    const pane = $("visits").getBoundingClientRect();
    const row = button.getBoundingClientRect();
    if (row.bottom > pane.bottom || row.top < pane.top + 25) {
      $("visits").scrollTop += row.top - pane.top - 40;
    }
  }
  const visit = visits[index];
  const room = rooms[visit.room];
  $("room-name").textContent = room.name;
  $("room-area").textContent = `${areas[room.area].name}  /  ${roomHex(visit.room)}`;
  scrub.max = visit.samples.length - 1;
  const match = comparison[index];
  $("delta").textContent = match ? signed(match.delta) : "Unmatched";
  $("delta").className = match?.delta < -.001 ? "gain" : match?.delta > .001 ? "loss" : "";
  $("peak").textContent = match?.peak ? `${match.peak.px.toFixed(1)} px` : "Unavailable";
  $("jump").disabled = !match?.peak || match.peak.px === 0;
  offset = initialOffset ?? Math.max(0, visit.samples.findIndex(Boolean));
  drawMap();
  showFrame(offset, sync);
}

function showAbsolute(frame, sync) {
  const i = Math.max(0, visits.findLastIndex((visit) => visit.start <= frame));
  const at = frame - visits[i].start;
  if (i === selection) showFrame(at, sync);
  else selectVisit(i, at, sync);
}

function pause() {
  playing = false;
  playbackId++;
  video.pause();
  $("play").textContent = "Play";
}

async function play() {
  if (playing) {
    pause();
    return;
  }
  if (visits[selection].start + offset === run.end - 1) selectVisit(0);
  const id = ++playbackId;
  playing = true;
  $("play").textContent = "Pause";
  if (hasVideo) {
    video.playbackRate = Number($("speed").value);
    try {
      await video.play();
    } catch (error) {
      if (id === playbackId) pause();
      return;
    }
    const update = (_, meta) => {
      if (id !== playbackId) return;
      showAbsolute(run.start + Math.round(meta.mediaTime * run.fps), false);
      video.requestVideoFrameCallback(update);
    };
    video.requestVideoFrameCallback(update);
    return;
  }
  let frame = visits[selection].start + offset;
  let previous = performance.now();
  const step = (now) => {
    if (id !== playbackId) return;
    frame += (now - previous) * run.fps * Number($("speed").value) / 1000;
    previous = now;
    showAbsolute(Math.min(run.end - 1, Math.floor(frame)), false);
    if (frame >= run.end) pause();
    else requestAnimationFrame(step);
  };
  requestAnimationFrame(step);
}

function step(n) {
  pause();
  const frame = visits[selection].start + offset + n;
  showAbsolute(Math.max(run.start, Math.min(run.end - 1, frame)), true);
}

function setMode(next) {
  mode = next;
  canvas.classList.toggle("pick-room", mode === "area");
  $("room-mode").setAttribute("aria-pressed", String(mode === "room"));
  $("area-mode").setAttribute("aria-pressed", String(mode === "area"));
  drawMap();
}

for (const [slug, area] of Object.entries(areas)) {
  if (!area.image) continue;
  const image = new Image();
  image.addEventListener("load", () => {
    if (rooms[visits[selection].room].area === slug) drawMap();
  });
  images.set(slug, image);
  image.src = area.image;
}

for (const [index, source] of [run, baseline].entries()) {
  if (!source) continue;
  const el = document.createElement("span");
  el.className = index ? "source baseline" : "source";
  el.textContent = source.label;
  $("sources").append(el);
}

const firstRoom = rooms[visits[0].room];
const lastRoom = rooms[visits.at(-1).room];
$("scope").textContent = `${areas[firstRoom.area].name} → ${lastRoom.name} exit · ${clock((run.end - run.start) / run.fps)}`;
$("filter").hidden = !baseline;
$("compare").hidden = !baseline;
$("screen").hidden = !hasVideo;
$("replay-label").textContent = `${run.label} · emulator replay`;
if (hasVideo) video.src = run.video;
video.addEventListener("ended", () => { pause(); showAbsolute(run.end - 1, false); });
video.addEventListener("error", () => {
  hasVideo = false;
  pause();
  $("replay-label").textContent = "Replay unavailable";
  $("sound").hidden = true;
});
$("sound").onclick = () => {
  video.muted = !video.muted;
  $("sound").textContent = video.muted ? "Sound off" : "Sound on";
  $("sound").setAttribute("aria-pressed", String(!video.muted));
};
$("changed").onchange = renderVisits;
$("prev").onclick = () => step(-1);
$("next").onclick = () => step(1);
$("play").onclick = play;
$("speed").onchange = () => { video.playbackRate = Number($("speed").value); };
$("room-mode").onclick = () => setMode("room");
$("area-mode").onclick = () => setMode("area");
canvas.addEventListener("click", (event) => {
  if (mode !== "area" || !projection) return;
  const bounds = canvas.getBoundingClientRect();
  const x = (event.clientX - bounds.left - projection.x) / projection.scale;
  const y = (event.clientY - bounds.top - projection.y) / projection.scale;
  const currentArea = rooms[visits[selection].room].area;
  const i = visits.findIndex(({ room }) => {
    const r = rooms[room];
    return r.area === currentArea && x >= r.x && x < r.x + r.width && y >= r.y && y < r.y + r.height;
  });
  if (i >= 0) {
    pause();
    selectVisit(i);
    setMode("room");
  }
});
$("jump").onclick = () => { pause(); showFrame(comparison[selection].peak.offset); };
scrub.oninput = () => { pause(); showFrame(Number(scrub.value)); };
new ResizeObserver(drawMap).observe($("map-wrap"));
document.addEventListener("keydown", (event) => {
  if (event.target.matches("input, select, button, a")) return;
  if (event.key === "ArrowLeft" || event.key === "ArrowRight") {
    event.preventDefault();
    step(event.key === "ArrowLeft" ? -1 : 1);
  }
});
renderVisits();
selectVisit(0);
