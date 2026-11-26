// 外側のタブ（Vivaldi のタブとタイル表示）。各タブの中身は、今までの画面（/ide）をそのまま iframe で開く。
// ・タブは「組」に入る。組が1つのタブだけなら普通のタブ、2つ以上なら並べて（タイルで）出す
// ・組の並べ方は木で持つ：葉 { t: タブ } か、分割 { d: "row"（左右）| "col"（上下）, k: [子], s: [幅の割合] }
// ・iframe は DOM の中で動かすと読み直されるので、#frames に置いたまま、#layer に描いた枠の位置へ重ねる
// ・開いていたタブと並べ方は localStorage に覚え、次に開いたときに戻す（中身は、そのタブを出すまで読み込まない）
const $ = (id) => document.getElementById(id);
const KEY = "oc.shell";
const COLORS = ["#5865f2", "#23a55a", "#f0b232", "#eb459e", "#00a8fc", "#f47b67"];
const stage = $("stage"), layer = $("layer"), framesEl = $("frames"), bar = $("tabs"), hint = $("hint"), ctx = $("ctx");

const tabs = new Map();   // id → { id, src, frame, loaded }
let order = [];           // タブの帯の並び
let views = [];           // 組。{ lay: 並べ方の木, focus: 選んでいるタブ }
let cur = 0;              // 出している組
let seq = 0;
const sel = new Set();    // Ctrl・Shift を押しながら選んだタブ（並べる対象）
let anchor = null, dragId = null;

// ---------- 木の小道具 ----------
const leaves = (n) => n.t ? [n.t] : n.k.flatMap(leaves);
const eq = (n) => Array(n).fill(1 / n);
function removeLeaf(n, id) {
  if (n.t) return n.t === id ? null : n;
  const k = [], s = [];
  n.k.forEach((c, i) => { const r = removeLeaf(c, id); if (r) { k.push(r); s.push(n.s[i]); } });
  if (!k.length) return null;
  if (k.length === 1) return k[0];
  const sum = s.reduce((a, b) => a + b, 0);
  return { d: n.d, k, s: s.map((x) => x / sum) };
}
// target の葉の side（left・right・top・bottom）に id を入れる。同じ向きの分割の中なら、兄弟として並べる
function placeLeaf(n, target, id, side) {
  const d = side === "left" || side === "right" ? "row" : "col", before = side === "left" || side === "top";
  if (n.t) return n.t === target ? { d, k: before ? [{ t: id }, n] : [n, { t: id }], s: [0.5, 0.5] } : n;
  const i = n.k.findIndex((c) => c.t === target);
  if (i >= 0 && n.d === d) {
    const k = [...n.k], s = [...n.s], half = s[i] / 2, j = before ? i : i + 1;
    s[i] = half; k.splice(j, 0, { t: id }); s.splice(j, 0, half);
    return { d, k, s };
  }
  return { d: n.d, k: n.k.map((c) => placeLeaf(c, target, id, side)), s: n.s };
}
function swapLeaf(n, a, b) {
  if (n.t) return n.t === a ? { t: b } : n.t === b ? { t: a } : n;
  return { d: n.d, k: n.k.map((c) => swapLeaf(c, a, b)), s: n.s };
}
const viewOf = (id) => views.findIndex((v) => leaves(v.lay).includes(id));
const focused = () => views[cur]?.focus;

// ---------- タブの名前（URL の ?p= ?dir= ?view= から） ----------
function info(src) {
  const q = new URL(src, location.origin).searchParams, p = q.get("p");
  if (p) {
    const parts = p.split("/"), name = parts.length > 1 ? parts[parts.length - 2] : parts[0];
    return { ic: q.get("view") === "history" ? "🕘" : "📄", name, title: `data/${p}`, p };
  }
  const dir = q.get("dir");
  return { ic: "📁", name: dir ? dir.split("/").pop() : "一覧", title: `data${dir ? "/" + dir : ""}`, p: null };
}

// ---------- 覚える・戻す ----------
function save() {
  try {
    localStorage.setItem(KEY, JSON.stringify({ tabs: order.map((id) => ({ id, src: tabs.get(id).src })),
      views: views.map((v) => ({ lay: v.lay, focus: v.focus })), cur }));
  } catch {}
}
function restore() {
  let s;
  try { s = JSON.parse(localStorage.getItem(KEY) || "null"); } catch {}
  if (!s || !Array.isArray(s.tabs) || !Array.isArray(s.views)) return;
  for (const t of s.tabs) if (t && typeof t.id === "string" && typeof t.src === "string" && t.src.startsWith("/ide")) addTab(t.id, t.src);
  for (const v of s.views) {
    const ids = leaves(v.lay).filter((id) => tabs.has(id));
    if (!ids.length) continue;
    let lay = v.lay;
    for (const id of leaves(v.lay)) if (!tabs.has(id)) lay = removeLeaf(lay, id);
    views.push({ lay, focus: ids.includes(v.focus) ? v.focus : ids[0] });
  }
  // どの組にも入っていないタブは、1つずつの組にする
  for (const id of order) if (viewOf(id) < 0) views.push({ lay: { t: id }, focus: id });
  cur = Math.min(Math.max(0, s.cur | 0), views.length - 1);
}

// ---------- タブを作る・閉じる ----------
function addTab(id, src) {
  const f = document.createElement("iframe");
  f.className = "off";
  f.setAttribute("allow", "clipboard-read; clipboard-write; fullscreen");
  const t = { id, src, frame: f, loaded: false };
  f.addEventListener("load", () => hook(t));
  framesEl.appendChild(f);
  tabs.set(id, t);
  order.push(id);
  seq = Math.max(seq, (parseInt(id.slice(1), 10) || 0) + 1);
  return t;
}
function load(t) { if (!t.loaded) { t.loaded = true; t.frame.src = t.src; } }
// 新しいタブを1つの組として作り、出す
function newTab(src = "/ide", after = focused()) {
  const t = addTab(`t${seq}`, src);
  const at = after ? order.indexOf(after) : -1;
  if (at >= 0) { order.pop(); order.splice(at + 1, 0, t.id); }
  const vi = after ? viewOf(after) : -1;
  views.splice(vi >= 0 ? vi + 1 : views.length, 0, { lay: { t: t.id }, focus: t.id });
  activate(t.id);
  return t;
}
function detach(id) {
  const vi = viewOf(id);
  if (vi < 0) return;
  const v = views[vi], lay = removeLeaf(v.lay, id);
  if (lay) { v.lay = lay; if (v.focus === id) v.focus = leaves(lay)[0]; return; }
  views.splice(vi, 1);
  if (cur > vi || cur >= views.length) cur = Math.max(0, cur - 1);
}
function closeTab(id, ask = true) {
  const t = tabs.get(id);
  if (!t) return;
  try {
    if (ask && t.frame.contentWindow?.ocDirty?.() &&
        !confirm(`「${info(t.src).name}」に保存していない変更がある。閉じる？`)) return;
  } catch {}
  const i = order.indexOf(id);
  detach(id);
  order.splice(i, 1);
  sel.delete(id);
  t.frame.remove();
  tabs.delete(id);
  if (!tabs.size) { newTab("/ide"); return; }
  render(); save();
}
function activate(id, focusFrame = true) {
  const vi = viewOf(id);
  if (vi < 0) return;
  cur = vi; views[vi].focus = id;
  render(); save();
  if (focusFrame) try { tabs.get(id).frame.contentWindow?.focus(); } catch {}
}
// 組の中で選んでいる画面だけを変える（帯は描き直すが、並べ方は変えない）
function setFocus(id) {
  const vi = viewOf(id);
  if (vi !== cur || views[vi].focus === id) return;
  views[vi].focus = id;
  renderBar(); markFocus(); save();
}

// ---------- 並べる・やめる ----------
function tile(ids, mode) {
  ids = order.filter((id) => ids.includes(id));
  if (ids.length < 2) return;
  const first = order.indexOf(ids[0]);
  const at = Math.min(...ids.map(viewOf).filter((x) => x >= 0));
  ids.forEach(detach);
  // 並べたタブは帯の上でも隣どうしにする
  order = order.filter((id) => !ids.includes(id));
  order.splice(Math.min(first, order.length), 0, ...ids);
  let lay;
  if (mode === "grid") {
    const cols = Math.ceil(Math.sqrt(ids.length)), rows = [];
    for (let i = 0; i < ids.length; i += cols) rows.push(ids.slice(i, i + cols));
    lay = { d: "col", k: rows.map((r) => r.length === 1 ? { t: r[0] } : { d: "row", k: r.map((t) => ({ t })), s: eq(r.length) }), s: eq(rows.length) };
  } else lay = { d: mode, k: ids.map((t) => ({ t })), s: eq(ids.length) };
  const vi = Math.min(at, views.length);
  views.splice(vi, 0, { lay, focus: ids[0] });
  cur = vi; sel.clear();
  render(); save();
}
function untile(vi = cur) {
  const v = views[vi];
  if (!v || v.lay.t) return;
  const ids = leaves(v.lay), keep = v.focus;
  views.splice(vi, 1, ...ids.map((t) => ({ lay: { t }, focus: t })));
  cur = vi + ids.indexOf(keep);
  render(); save();
}
// 並べている組から1つだけ外し、別のタブにする（↗）
function popOut(id) {
  const vi = viewOf(id);
  if (vi < 0 || views[vi].lay.t) return;
  detach(id);
  views.splice(vi + 1, 0, { lay: { t: id }, focus: id });
  render(); save();
}

// ---------- 描く ----------
function render() { renderBar(); renderStage(); }
function groupColor(vi) {
  let n = 0;
  for (let i = 0; i < vi; i++) if (!views[i].lay.t) n++;
  return COLORS[n % COLORS.length];
}
function renderBar() {
  bar.innerHTML = "";
  const inCur = new Set(views[cur] ? leaves(views[cur].lay) : []);
  for (const id of order) {
    const t = tabs.get(id), i = info(t.src), vi = viewOf(id), tiled = vi >= 0 && !views[vi].lay.t;
    const el = document.createElement("div");
    el.className = "tab" + (inCur.has(id) ? " inview" : "") + (focused() === id ? " active" : "") + (sel.has(id) ? " sel" : "");
    el.dataset.id = id;
    el.title = i.title + "\n（Ctrl・Shift＋クリックで選んで並べる。ドラッグで画面の端へ運ぶと並べる）";
    if (tiled) { el.dataset.g = vi; el.style.setProperty("--gc", groupColor(vi)); }
    el.draggable = true;
    el.innerHTML = `<span class="ic"></span><span class="n"></span><button class="x" title="閉じる（Ctrl+Alt+W）">✕</button>`;
    el.querySelector(".ic").textContent = i.ic;
    el.querySelector(".n").textContent = i.name;
    el.addEventListener("mousedown", (e) => { if (e.button === 1) e.preventDefault(); });
    el.addEventListener("auxclick", (e) => { if (e.button === 1) closeTab(id); });
    el.addEventListener("click", (e) => {
      if (e.target.closest(".x")) return closeTab(id);
      if (e.ctrlKey || e.metaKey) {
        if (!sel.size && focused() && focused() !== id) sel.add(focused());
        sel.has(id) ? sel.delete(id) : sel.add(id); anchor = id; return renderBar();
      }
      if (e.shiftKey && (anchor || focused())) {
        const a = order.indexOf(anchor || focused()), b = order.indexOf(id);
        sel.clear(); order.slice(Math.min(a, b), Math.max(a, b) + 1).forEach((x) => sel.add(x)); return renderBar();
      }
      sel.clear(); anchor = id; activate(id);
    });
    el.addEventListener("contextmenu", (e) => { e.preventDefault(); openCtx(id, e.clientX, e.clientY); });
    el.addEventListener("dragstart", (e) => {
      dragId = id; e.dataTransfer.effectAllowed = "move"; e.dataTransfer.setData("text/plain", id);
      document.body.classList.add("dragging");
    });
    el.addEventListener("dragend", endDrag);
    el.addEventListener("dragover", (e) => {
      if (!dragId || dragId === id) return;
      e.preventDefault();
      const r = el.getBoundingClientRect(), left = e.clientX < r.left + r.width / 2;
      clearMarks(); el.classList.add(left ? "drop-l" : "drop-r");
    });
    el.addEventListener("dragleave", () => el.classList.remove("drop-l", "drop-r"));
    el.addEventListener("drop", (e) => {
      e.preventDefault();
      if (!dragId || dragId === id) return;
      const r = el.getBoundingClientRect(), left = e.clientX < r.left + r.width / 2, d = dragId;
      order.splice(order.indexOf(d), 1);
      order.splice(order.indexOf(id) + (left ? 0 : 1), 0, d);
      endDrag(); renderBar(); save();
    });
    bar.appendChild(el);
  }
  const a = bar.querySelector(".tab.active");
  if (a) a.scrollIntoView({ block: "nearest", inline: "nearest" });
  renderTools();
  const f = focused();
  document.title = f && tabs.get(f) ? `${info(tabs.get(f).src).name} — overleaf-compiler` : "overleaf-compiler";
}
function renderTools() {
  const box = $("tools");
  box.innerHTML = "";
  const btn = (label, title, fn) => { const b = document.createElement("button"); b.textContent = label; b.title = title; b.onclick = fn; box.appendChild(b); };
  if (sel.size >= 2) {
    const ids = [...sel];
    const n = document.createElement("span"); n.className = "note"; n.textContent = `${ids.length} 個を選択`; box.appendChild(n);
    btn("▥ 左右に並べる", "選んだタブを左右に並べる", () => tile(ids, "row"));
    btn("▤ 上下に並べる", "選んだタブを上下に並べる", () => tile(ids, "col"));
    btn("▦ 格子に並べる", "選んだタブを格子に並べる", () => tile(ids, "grid"));
  } else if (views[cur] && !views[cur].lay.t) {
    btn("▢ 並べるのをやめる", "並べている画面を、ふつうのタブに戻す", () => untile());
  }
}
function renderStage() {
  layer.innerHTML = "";
  const v = views[cur];
  if (!v) return;
  const multi = !v.lay.t;
  layer.appendChild(build(v.lay, multi));
  for (const id of leaves(v.lay)) load(tabs.get(id));
  markFocus();
  positionFrames();
}
function build(n, multi) {
  if (n.t) {
    const t = tabs.get(n.t), i = info(t.src);
    const pane = document.createElement("div");
    pane.className = "pane"; pane.dataset.t = n.t;
    if (multi) {
      const pb = document.createElement("div");
      pb.className = "pbar"; pb.title = i.title;
      pb.innerHTML = `<span class="n"></span><button data-a="pop" title="並べるのをやめて、別のタブにする">↗</button><button data-a="close" title="閉じる">✕</button>`;
      pb.querySelector(".n").textContent = `${i.ic} ${i.name}`;
      pb.onclick = (e) => {
        const a = e.target.closest("button")?.dataset.a;
        if (a === "pop") return popOut(n.t);
        if (a === "close") return closeTab(n.t);
        setFocus(n.t); try { t.frame.contentWindow?.focus(); } catch {}
      };
      pb.draggable = true;
      pb.addEventListener("dragstart", (e) => { dragId = n.t; e.dataTransfer.setData("text/plain", n.t); document.body.classList.add("dragging"); });
      pb.addEventListener("dragend", endDrag);
      pane.appendChild(pb);
    }
    const slot = document.createElement("div");
    slot.className = "slot"; slot.dataset.t = n.t;
    pane.appendChild(slot);
    return pane;
  }
  const el = document.createElement("div");
  el.className = `split ${n.d}`;
  const kids = n.k.map((c) => build(c, multi));
  kids.forEach((k, i) => {
    k.style.flex = `${n.s[i]} 1 0px`;
    if (i) {
      const g = document.createElement("div");
      g.className = "gut"; g.title = "ドラッグで幅を変える（ダブルクリックで同じ幅に戻す）";
      g.addEventListener("pointerdown", (e) => startResize(e, n, i - 1, kids, el, g));
      g.addEventListener("dblclick", () => { const s = (n.s[i - 1] + n.s[i]) / 2; n.s[i - 1] = n.s[i] = s;
        kids[i - 1].style.flexGrow = s; kids[i].style.flexGrow = s; positionFrames(); save(); });
      el.appendChild(g);
    }
    el.appendChild(k);
  });
  return el;
}
function markFocus() {
  const f = focused();
  layer.querySelectorAll(".pane").forEach((p) => p.classList.toggle("focus", p.dataset.t === f));
}
// iframe を、#layer に描いた枠（.slot）の上へ重ねる。今の組に入っていないタブは隠す（大きさはそのまま）
function positionFrames() {
  const sr = stage.getBoundingClientRect();
  for (const t of tabs.values()) {
    const slot = layer.querySelector(`.slot[data-t="${t.id}"]`), st = t.frame.style;
    if (slot) {
      const r = slot.getBoundingClientRect();
      st.left = `${r.left - sr.left}px`; st.top = `${r.top - sr.top}px`; st.width = `${r.width}px`; st.height = `${r.height}px`;
      t.frame.classList.remove("off");
    } else {
      if (!t.frame.classList.contains("off")) { st.left = "0px"; st.top = "0px"; st.width = `${sr.width}px`; st.height = `${sr.height}px`; }
      t.frame.classList.add("off");
    }
  }
}
new ResizeObserver(() => positionFrames()).observe(stage);

// ---------- 境目をドラッグして幅を変える ----------
function startResize(e, n, i, kids, el, g) {
  e.preventDefault();
  const horiz = n.d === "row", gutters = (n.k.length - 1) * 6;
  const total = (horiz ? el.clientWidth : el.clientHeight) - gutters, start = horiz ? e.clientX : e.clientY;
  const a = n.s[i], b = n.s[i + 1], min = Math.min(0.05, (a + b) / 3);
  document.body.classList.add("resizing", horiz ? "rcol" : "rrow"); g.classList.add("on");
  const move = (ev) => {
    let dx = ((horiz ? ev.clientX : ev.clientY) - start) / total;
    dx = Math.max(min - a, Math.min(b - min, dx));
    n.s[i] = a + dx; n.s[i + 1] = b - dx;
    kids[i].style.flexGrow = n.s[i]; kids[i + 1].style.flexGrow = n.s[i + 1];
    positionFrames();
  };
  const up = () => {
    removeEventListener("pointermove", move); removeEventListener("pointerup", up);
    document.body.classList.remove("resizing", "rcol", "rrow"); g.classList.remove("on"); save();
  };
  addEventListener("pointermove", move); addEventListener("pointerup", up);
}

// ---------- タブを画面へ運んで並べる ----------
function clearMarks() { bar.querySelectorAll(".drop-l, .drop-r").forEach((x) => x.classList.remove("drop-l", "drop-r")); }
function endDrag() { dragId = null; document.body.classList.remove("dragging"); hint.hidden = true; clearMarks(); }
const SIDES = { left: "左に並べる", right: "右に並べる", top: "上に並べる", bottom: "下に並べる", center: "入れ替える" };
function zoneAt(e) {
  const pane = e.target.closest?.(".pane");
  if (!pane || !dragId) return null;
  const target = pane.dataset.t, r = pane.getBoundingClientRect();
  const x = (e.clientX - r.left) / r.width, y = (e.clientY - r.top) / r.height;
  const m = Math.min(x, 1 - x, y, 1 - y);
  let side = "center";
  if (m < 0.28) side = m === x ? "left" : m === 1 - x ? "right" : m === y ? "top" : "bottom";
  if (target === dragId) return null;
  if (side === "center" && viewOf(dragId) < 0) return null;
  return { target, side, r };
}
stage.addEventListener("dragover", (e) => {
  const z = zoneAt(e);
  if (!z) { hint.hidden = true; return; }
  e.preventDefault();
  const sr = stage.getBoundingClientRect(), r = z.r;
  let { left, top, width, height } = { left: r.left - sr.left, top: r.top - sr.top, width: r.width, height: r.height };
  if (z.side === "left" || z.side === "right") { width /= 2; if (z.side === "right") left += width; }
  if (z.side === "top" || z.side === "bottom") { height /= 2; if (z.side === "bottom") top += height; }
  Object.assign(hint.style, { left: `${left + 4}px`, top: `${top + 4}px`, width: `${width - 8}px`, height: `${height - 8}px` });
  hint.innerHTML = `<span class="lab">${SIDES[z.side]}</span>`;
  hint.hidden = false;
});
stage.addEventListener("dragleave", (e) => { if (!stage.contains(e.relatedTarget)) hint.hidden = true; });
stage.addEventListener("drop", (e) => {
  const z = zoneAt(e), d = dragId;
  endDrag();
  if (!z) return;
  e.preventDefault();
  if (z.side === "center") {
    views.forEach((v) => { v.lay = swapLeaf(v.lay, d, z.target); if (v.focus === d) v.focus = z.target; else if (v.focus === z.target) v.focus = d; });
  } else {
    detach(d);
    const vi = viewOf(z.target);
    views[vi].lay = placeLeaf(views[vi].lay, z.target, d, z.side);
    views[vi].focus = d; cur = vi;
    // 帯の上でも、並べた相手の隣へ
    order.splice(order.indexOf(d), 1);
    order.splice(order.indexOf(z.target) + 1, 0, d);
  }
  render(); save();
});

// ---------- 右クリックのメニュー ----------
function openCtx(id, x, y) {
  const vi = viewOf(id), tiled = vi >= 0 && !views[vi].lay.t, next = order[order.indexOf(id) + 1];
  const ids = sel.size >= 2 ? [...new Set([...sel, id])] : null;
  const items = [
    ["新しいタブ", "Ctrl+Alt+N", () => newTab("/ide", id)],
    ["タブを複製", "", () => newTab(tabs.get(id).src, id)],
    ["読み直す", "", () => { const t = tabs.get(id); if (t.loaded) t.frame.contentWindow?.location.reload(); }],
    null,
    ...(ids ? [[`選んだ ${ids.length} 個を左右に並べる`, "", () => tile(ids, "row")],
               [`選んだ ${ids.length} 個を上下に並べる`, "", () => tile(ids, "col")],
               [`選んだ ${ids.length} 個を格子に並べる`, "", () => tile(ids, "grid")]]
          : next ? [["右のタブと左右に並べる", "", () => tile([id, next], "row")],
                    ["右のタブと上下に並べる", "", () => tile([id, next], "col")]] : []),
    ...(tiled ? [["並べるのをやめる", "", () => untile(vi)], ["このタブだけ外す", "", () => popOut(id)]] : []),
    null,
    ["タブを閉じる", "Ctrl+Alt+W", () => closeTab(id)],
    ["ほかのタブを閉じる", "", () => order.filter((x) => x !== id).forEach((x) => closeTab(x))],
  ];
  ctx.innerHTML = "";
  for (const it of items) {
    if (!it) { if (ctx.lastChild && ctx.lastChild.tagName !== "HR") ctx.appendChild(document.createElement("hr")); continue; }
    const d = document.createElement("div");
    d.className = "mi"; d.textContent = it[0];
    if (it[1]) { const k = document.createElement("span"); k.className = "k"; k.textContent = it[1]; d.appendChild(k); }
    d.onclick = () => { closeCtx(); it[2](); };
    ctx.appendChild(d);
  }
  ctx.classList.add("open");
  const w = ctx.offsetWidth, h = ctx.offsetHeight;
  ctx.style.left = `${Math.min(x, innerWidth - w - 6)}px`; ctx.style.top = `${Math.min(y, innerHeight - h - 6)}px`;
}
function closeCtx() { ctx.classList.remove("open"); }
addEventListener("mousedown", (e) => { if (!ctx.contains(e.target)) closeCtx(); });
addEventListener("blur", closeCtx);

// ---------- キー（iframe の中で押されたものも拾う） ----------
function onKey(e) {
  if (e.key === "Escape") { closeCtx(); if (sel.size) { sel.clear(); renderBar(); } return; }
  if (!(e.ctrlKey && e.altKey) || e.shiftKey) return;
  const k = e.key.toLowerCase(), i = order.indexOf(focused());
  let done = true;
  if (k === "n") newTab("/ide");
  else if (k === "w") { if (focused()) closeTab(focused()); }
  else if (k === "pagedown") activate(order[(i + 1) % order.length]);
  else if (k === "pageup") activate(order[(i - 1 + order.length) % order.length]);
  else if (/^[1-9]$/.test(k)) { const id = order[Math.min(+k, order.length) - 1]; if (id) activate(id); }
  else done = false;
  if (done) { e.preventDefault(); e.stopPropagation(); }
}
addEventListener("keydown", onKey, true);
// iframe の中身を読み込んだら：クリックした画面を選ぶ・キーを拾う・ほかの画面へ移る URL の変化を追う
function hook(t) {
  try {
    const w = t.frame.contentWindow;
    w.addEventListener("pointerdown", () => { closeCtx(); setFocus(t.id); }, true);
    w.addEventListener("keydown", onKey, true);
    w.addEventListener("focus", () => setFocus(t.id));
  } catch {}
  syncUrls();
}
// 中の画面は、原稿や一覧のフォルダを移るたびに URL（history.pushState）を変える。それをタブの名前と保存に反映する
function syncUrls() {
  let changed = false;
  for (const t of tabs.values()) {
    if (!t.loaded) continue;
    try {
      const l = t.frame.contentWindow.location;
      if (l.pathname !== "/ide") continue;
      const s = l.pathname + l.search;
      if (s !== t.src) { t.src = s; changed = true; }
    } catch {}
  }
  if (changed) { renderBar(); layer.querySelectorAll(".pane").forEach((p) => {
    const n = p.querySelector(".pbar .n"), t = tabs.get(p.dataset.t);
    if (n && t) { const i = info(t.src); n.textContent = `${i.ic} ${i.name}`; n.parentElement.title = i.title; }
  }); save(); }
}
setInterval(syncUrls, 700);
// 中の画面でテーマを変えたら、外側の帯も合わせる
addEventListener("storage", (e) => {
  if (e.key !== "oc.theme") return;
  const t = e.newValue || "system";
  document.documentElement.dataset.theme = t === "system" ? (matchMedia("(prefers-color-scheme: light)").matches ? "light" : "dark") : t;
});

// ---------- 中の画面から使う窓口 ----------
window.ocShell = {
  // 新しいタブで開く（一覧の「新しいタブで開く」・Ctrl＋クリック・中クリック）
  open(src) { const same = findProject(info(src).p); if (same) activate(same.id); else newTab(src); },
  // 同じ原稿がほかのタブで開いていれば、そのタブへ移って true を返す（同じファイルを2か所で書き換えないため）
  focusProject(p, win) {
    const t = findProject(p, win);
    if (!t) return false;
    activate(t.id);
    return true;
  },
};
function findProject(p, win) {
  if (!p) return null;
  for (const t of tabs.values()) {
    try { if (win && t.frame.contentWindow === win) continue; } catch {}
    if (info(t.src).p === p) return t;
  }
  return null;
}

// ---------- 始める ----------
$("plus").onclick = () => newTab("/ide");
bar.addEventListener("dblclick", (e) => { if (e.target === bar) newTab("/ide"); });
const q = new URLSearchParams(location.search);
if (q.get("app") === "1") { try { sessionStorage.setItem("oc.app", "1"); } catch {} }
q.delete("app");
restore();
// 「Web で開く」・「アプリで開く」・ブックマークなどで /?p=… が来たら、その原稿のタブを開く
const deep = q.toString();
if (deep) {
  const src = `/ide?${deep}`, same = findProject(info(src).p);
  if (same) activate(same.id); else newTab(src, order[order.length - 1]);
} else if (!tabs.size) newTab("/ide");
else render();
history.replaceState(null, "", "/");
