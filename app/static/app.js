const $ = s => document.querySelector(s);
const esc = s => String(s ?? "").replace(/[&<>"]/g, c => ({"&":"&amp;","<":"&lt;",">":"&gt;",'"':"&quot;"}[c]));
const api = async (path, opts = {}) => {
  const r = await fetch(path, opts);
  const j = await r.json().catch(() => ({error: "bad response"}));
  if (!r.ok) throw new Error(j.error || r.statusText);
  return j;
};
const post = (path, body) => api(path, {method: "POST", headers: {"Content-Type": "application/json"}, body: JSON.stringify(body)});
const TYPE_KO = {devices:"장치", peripherals:"주변장치", registers:"레지스터", constraints:"제약", procedures:"절차", errata:"에라타", synthesis:"종합", sources:"원문 발췌"};

function md(text) {
  // wikilinks and citations become links before markdown rendering
  text = text.replace(/\[\[([^\]|#]+)(?:#[^\]|]*)?(?:\|([^\]]+))?\]\]/g, (_, n, a) => `[${a || n}](#wl:${encodeURIComponent(n.trim())})`);
  text = text.replace(/\b([A-Z]{1,6}\d{2,6}[A-Z0-9-]*)\s+p\.\s?(\d{1,4})/g, (m, d, p) => `[${m}](#raw:${d}:${p})`);
  if (window.marked) {
    const html = marked.parse(text);
    return window.DOMPurify ? DOMPurify.sanitize(html) : html;
  }
  return `<pre>${esc(text)}</pre>`;
}

// ---------------------------------------------------------------- tabs
function show(tab) {
  document.querySelectorAll(".tab").forEach(t => t.classList.toggle("on", t.id === "tab-" + tab));
  document.querySelectorAll(".nav a").forEach(a => a.classList.toggle("on", a.dataset.tab === tab));
  ({home: loadHome, wiki: loadTree, errata: loadErrata, study: () => { if (!$("#quiz").children.length) newQuiz(); }}[tab] || (() => {}))();
}
window.addEventListener("hashchange", () => routeHash());
function routeHash() {
  const h = location.hash.slice(1) || "home";
  if (h.startsWith("page=")) { show("wiki"); openPage(decodeURIComponent(h.slice(5))); return; }
  show(h);
}

// ---------------------------------------------------------------- home
async function loadHome() {
  const s = await api("/api/stats");
  const c = s.counts;
  $("#stats").innerHTML = [
    [c.registers, "레지스터 쪽"], [c.constraints, "제약 쪽"], [c.errata, "에라타 쪽"],
    [`${s.quiz_right}/${s.quiz_seen}`, "퀴즈 맞힘 / 푼 문제"],
  ].map(([b, t]) => `<div class="stat"><b>${b}</b><span>${t}</span></div>`).join("") +
    (s.claude ? "" : `<div class="warnbox" style="grid-column:1/-1">claude CLI가 보이지 않습니다. 문서 정리와 질문하기는 Claude Code가 설치·로그인되어 있어야 합니다. 둘러보기·퀴즈·게이트는 그대로 쓸 수 있습니다.</div>`);
  $("#obsBox").innerHTML = `<div class="obsbox"><div><b>옵시디언 보관함</b><br><span class="mono">${esc(s.obsidian.vault)}</span><br>
    <span class="sub" style="margin:0">이 사이트와 옵시디언은 같은 폴더를 씁니다. 사이트가 정리한 쪽은 옵시디언에 바로 나타나고, 옵시디언에서 고친 내용은 사이트에 바로 반영됩니다.</span></div>
    <button class="primary" id="obsOpen">옵시디언에서 열기</button></div>`;
  $("#obsOpen").onclick = () => openObsidian("wiki/index.md");
  const jobs = await api("/api/jobs");
  $("#jobs").innerHTML = jobs.length ? jobs.map(j => `<div class="job"><span class="badge ${j.status}">${j.status}</span> ${j.kind === "ingest" ? "정리" : "질문"} · ${j.model} · ${esc(j.kind === "ingest" ? (j.meta.files || []).join(", ") : j.meta.q)} ${j.cost != null ? "· $" + j.cost.toFixed(2) : ""}</div>`).join("") : `<p class="sub">아직 없습니다.</p>`;
}

// ---------------------------------------------------------------- docs
let OUTLINE = null, DOC = null;
const drop = $("#drop");
drop.addEventListener("dragover", e => { e.preventDefault(); drop.classList.add("hover"); });
drop.addEventListener("dragleave", () => drop.classList.remove("hover"));
drop.addEventListener("drop", e => { e.preventDefault(); drop.classList.remove("hover"); if (e.dataTransfer.files[0]) upload(e.dataTransfer.files[0]); });
$("#pdf").addEventListener("change", e => e.target.files[0] && upload(e.target.files[0]));

async function upload(file) {
  $("#docinfo").innerHTML = `<p class="docinfo">올리는 중… ${esc(file.name)} (${(file.size / 1e6).toFixed(1)} MB)</p>`;
  try {
    const r = await api("/api/upload", {method: "POST", headers: {"X-Filename": file.name}, body: file});
    DOC = r; OUTLINE = r;
    $("#docinfo").innerHTML = `<div class="docinfo"><b>${esc(r.title || r.file)}</b> · ${r.pages}쪽 · 인용 이름 <input id="docid" value="${esc(r.doc_id)}" size="10"> <span class="sub">(위키에 "${esc(r.doc_id)} p.228"처럼 적힙니다)</span></div>`;
    renderOutline(r.items);
  } catch (e) { $("#docinfo").innerHTML = `<div class="warnbox">${esc(e.message)}</div>`; }
}

function renderOutline(items) {
  $("#outline").innerHTML = `<div class="outline">` + items.map((it, i) =>
    `<label class="d${it.depth}"><input type="checkbox" data-i="${i}"> ${esc(it.title)}<span class="pg">p.${it.start}–${it.end} · ${it.pages}쪽</span></label>`).join("") + `</div>`;
  $("#ingestbar").hidden = false;
  $("#outline").querySelectorAll("input").forEach(cb => cb.addEventListener("change", updateEstimate));
  updateEstimate();
}

function selectedSections() {
  const picked = [...$("#outline").querySelectorAll("input:checked")].map(cb => OUTLINE.items[+cb.dataset.i]);
  // drop a section if a picked parent already covers it
  return picked.filter(s => !picked.some(p => p !== s && p.start <= s.start && p.end >= s.end && p.depth < s.depth));
}
function updateEstimate() {
  const secs = selectedSections();
  const pages = secs.reduce((a, s) => a + s.pages, 0);
  const rate = OUTLINE.cost_per_page[$("#model").value];
  $("#selcount").textContent = `${secs.length}개 장 · ${pages}쪽 선택`;
  $("#estimate").textContent = "$" + (pages * rate).toFixed(2);
  $("#ingestBtn").disabled = !pages;
}
$("#model").addEventListener("change", () => OUTLINE && updateEstimate());
$("#ingestBtn").addEventListener("click", async () => {
  const secs = selectedSections();
  const pages = secs.reduce((a, s) => a + s.pages, 0);
  if (pages > 150 && !confirm(`${pages}쪽은 오래 걸리고 비용도 큽니다. 계속할까요?`)) return;
  $("#ingestBtn").disabled = true;
  try {
    const r = await post("/api/ingest", {file: DOC.file, doc_id: $("#docid").value.trim(), title: DOC.title, model: $("#model").value, sections: secs});
    watchJob(r.job, $("#jobview"));
  } catch (e) { $("#jobview").innerHTML = `<div class="warnbox">${esc(e.message)}</div>`; $("#ingestBtn").disabled = false; }
});

async function watchJob(id, el, onDone) {
  const tick = async () => {
    const j = await api("/api/job?id=" + id);
    const ev = (j.events || []).map(e => `${String(e.t).padStart(4)}s  ${e.tool.padEnd(5)} ${e.target}`).join("\n");
    const writes = (j.events || []).filter(e => e.tool === "Write").length;
    el.innerHTML = `<div class="job"><span class="badge ${j.status}">${j.status === "running" ? "진행 중" : j.status === "done" ? "완료" : "오류"}</span>
      ${j.kind === "ingest" ? `정리 · ${j.meta.pages}쪽 · 예상 $${j.meta.estimate} · 쪽 ${writes}개 작성` : "질문"} ${j.cost != null ? "· 실제 $" + j.cost.toFixed(2) : ""}
      ${ev ? `<div class="events">${esc(ev)}</div>` : ""}
      ${j.result && j.kind === "ingest" ? `<div class="answer">${md(j.result)}</div>` : ""}</div>`;
    const box = el.querySelector(".events"); if (box) box.scrollTop = box.scrollHeight;
    if (j.status === "running") setTimeout(tick, 2000);
    else { $("#ingestBtn").disabled = false; onDone && onDone(j); }
  };
  tick();
}

// ---------------------------------------------------------------- wiki
let TREE = null;
async function loadTree() {
  TREE = await api("/api/wiki");
  renderTree(TREE);
}
function renderTree(tree) {
  $("#tree").innerHTML = `<div class="tree">` + Object.entries(tree).filter(([, v]) => v.length).map(([t, items]) =>
    `<h4>${TYPE_KO[t] || t} · ${items.length}</h4>` + items.map(i => `<a href="#page=${encodeURIComponent(i.path)}" title="${esc(i.title)}">${esc(i.title)}</a>`).join("")).join("") + `</div>` ||
    `<p class="sub">아직 위키가 비어 있습니다. 문서 넣기에서 시작하세요.</p>`;
}
let searchT;
$("#search").addEventListener("input", e => {
  clearTimeout(searchT);
  const v = e.target.value.trim();
  if (!v) return renderTree(TREE);
  searchT = setTimeout(async () => {
    const hits = await api("/api/search?q=" + encodeURIComponent(v));
    $("#tree").innerHTML = `<div class="tree"><h4>검색 ${hits.length}</h4>` + hits.map(h => `<a href="#page=${encodeURIComponent(h.path)}" title="${esc(h.snippet)}">${esc(h.name)}</a>`).join("") + `</div>`;
  }, 200);
});

async function openPage(path) {
  const p = await api("/api/page?path=" + encodeURIComponent(path));
  document.querySelectorAll(".tree a").forEach(a => a.classList.toggle("on", decodeURIComponent(a.getAttribute("href").slice(6)) === path));
  const f = p.front || {};
  const chips = ["type", "devices", "updated"].filter(k => f[k]).map(k => `<span>${k}: ${esc(Array.isArray(f[k]) ? f[k].join(", ") : f[k])}</span>`).join("");
  const limits = (f.limits || []).map(l => `${l.name}: ${"allowed" in l ? "[" + l.allowed.join(", ") + "]" : (l.min ?? "−∞") + " … " + (l.max ?? "∞")}${l.over8_0 != null ? ` (OVER8=0: ${l.over8_0}, OVER8=1: ${l.over8_1})` : ""}  ← ${l.cite || "인용 없음"}`).join("\n");
  $("#page").innerHTML = `<div class="front">${chips}<button class="obs" data-path="${esc(path)}">옵시디언에서 열기</button></div>${limits ? `<div class="limits">게이트가 읽는 한도\n${esc(limits)}</div>` : ""}${f.formula ? `<div class="limits">${esc(f.formula)}</div>` : ""}
    <h1>${esc(f.title || path)}</h1>${md(p.body.replace(/^\s*#\s+[^\n]*\n/, ""))}
    <div class="backl"><b>이 쪽을 가리키는 쪽</b><br>${p.backlinks.map(b => `<a href="#page=${encodeURIComponent(b)}">${esc(b.split("/").pop().replace(/\.md$/, ""))}</a>`).join("") || "없음"}</div>`;
  $("#page").querySelector(".obs").onclick = e => openObsidian(e.target.dataset.path);
  for (const a of $("#page").querySelectorAll("a")) {
    const h = a.getAttribute("href") || "";
    if (h.startsWith("#wl:")) {
      a.classList.add("wl");
      const name = decodeURIComponent(h.slice(4));
      a.addEventListener("click", async e => {
        e.preventDefault();
        const r = await api("/api/resolve?name=" + encodeURIComponent(name));
        if (r.path) location.hash = "page=" + encodeURIComponent(r.path); else a.classList.add("missing");
      });
    } else if (h.startsWith("#raw:")) {
      a.classList.add("cite");
      const [, doc, page] = h.split(":");
      a.addEventListener("click", e => { e.preventDefault(); openRaw(doc, +page); });
    }
  }
  window.scrollTo(0, 0);
}

async function openRaw(doc, page) {
  const pane = $("#raw");
  pane.hidden = false;
  document.querySelector(".wikigrid").classList.add("withraw");
  pane.innerHTML = `<div class="hd"><b>${esc(doc)} p.${page} 원문</b><span><button id="rp">◀</button> <button id="rn">▶</button> <button id="rc">닫기</button></span></div><div id="rawbody">불러오는 중…</div>`;
  $("#rp").onclick = () => openRaw(doc, page - 1);
  $("#rn").onclick = () => openRaw(doc, page + 1);
  $("#rc").onclick = () => { pane.hidden = true; document.querySelector(".wikigrid").classList.remove("withraw"); };
  try {
    const r = await api(`/api/raw?doc=${encodeURIComponent(doc)}&page=${page}`);
    $("#rawbody").innerHTML = `<div class="sub" style="margin:0 0 6px;font-size:12px">${esc(r.file)}</div><pre>${esc(r.text)}</pre>`;
  } catch (e) { $("#rawbody").innerHTML = `<p class="sub">이 쪽은 raw/에 넣은 범위 밖입니다.</p>`; }
}

async function openObsidian(path) {
  const r = await post("/api/obsidian", {path: path || ""});
  if (r.needs_restart) {
    toast("옵시디언 보관함 목록에 이 폴더를 넣었습니다. 옵시디언을 한 번 껐다 켠 뒤 다시 누르세요. (또는 옵시디언에서 '폴더를 보관함으로 열기'로 " + r.vault + " 선택)", 9000);
    return;
  }
  if (!r.launched) location.href = r.uri;
  toast(r.registered_now ? "옵시디언 보관함 목록에 이 폴더를 추가하고 여는 중입니다" : "옵시디언에서 여는 중입니다");
}
function toast(msg, ms = 3500) {
  const t = document.createElement("div"); t.className = "toast"; t.textContent = msg;
  document.body.appendChild(t); setTimeout(() => t.remove(), ms);
}

// ---------------------------------------------------------------- study
async function newQuiz(mode) {
  const qs = await api("/api/quiz?n=10" + (mode ? "&mode=" + mode : "") + "&seed=" + Date.now());
  const kind = {recall: "한도 암기", clock: "클럭 판정", baud: "BRR 계산"};
  $("#quiz").innerHTML = qs.length ? qs.map((q, i) => `<div class="qcard" data-id="${esc(q.id)}" data-fmt="${q.format}">
      <div class="k">${i + 1} · ${kind[q.kind] || q.kind}${q.cite ? " · " + esc(q.cite) : ""}</div>
      <div class="q">${esc(q.q)}</div>
      ${q.format === "multi" ? `<div class="opts">${q.options.map(o => `<label><input type="checkbox" value="${esc(o)}"> ${esc(o)}</label>`).join("")}</div>` : `<input class="ans" placeholder="${q.format === "hex" ? "0x..." : q.format === "list" ? "예: 2, 4" : "숫자"}"> `}
      <button class="check">채점</button><div class="resbox"></div></div>`).join("")
    : `<p class="sub">${mode ? "틀린 문제가 없습니다." : "문제를 만들 제약 쪽이 아직 없습니다. 문서를 먼저 정리하세요."}</p>`;
  $("#quiz").querySelectorAll(".qcard").forEach(card => {
    const go = async () => {
      const fmt = card.dataset.fmt;
      const answer = fmt === "multi" ? [...card.querySelectorAll("input:checked")].map(x => x.value) : card.querySelector(".ans").value;
      const r = await post("/api/quiz/answer", {id: card.dataset.id, answer});
      const ans = Array.isArray(r.answer) ? r.answer.join(", ") : r.answer;
      card.querySelector(".resbox").innerHTML = `<div class="res ${r.correct ? "ok" : "no"}">${r.correct ? "맞았습니다." : "틀렸습니다. 정답: <b>" + esc(ans) + "</b>"}
        ${r.page ? ` · 근거 <a href="#page=${encodeURIComponent("wiki/constraints/" + r.page)}">${esc(r.page.replace(/\.md$/, ""))}</a>` : ""}
        ${r.explain && r.explain.length ? `<pre>${esc(r.explain.join("\n"))}</pre>` : ""}</div>`;
      updateScore();
    };
    card.querySelector(".check").addEventListener("click", go);
    const inp = card.querySelector(".ans"); if (inp) inp.addEventListener("keydown", e => e.key === "Enter" && go());
  });
  updateScore();
}
async function updateScore() {
  const s = await api("/api/stats");
  $("#score").textContent = `누적 ${s.quiz_right} / ${s.quiz_seen} 문제 맞힘`;
}
$("#newQuiz").onclick = () => newQuiz();
$("#wrongQuiz").onclick = () => newQuiz("wrong");
$("#resetProg").onclick = async () => { if (confirm("퀴즈 기록을 지울까요?")) { await post("/api/progress/reset", {}); updateScore(); } };

// ---------------------------------------------------------------- errata
async function loadErrata() {
  const list = await api("/api/errata");
  $("#errataList").innerHTML = list.length ? list.map(e => `<div class="wikipage" style="margin-bottom:16px"><h3 style="margin-top:0"><a href="#page=${encodeURIComponent(e.path)}">${esc(e.title)}</a></h3>${md(e.body)}</div>`).join("")
    : `<p class="sub">아직 발견한 오기가 없습니다.</p>`;
  $("#errataList").querySelectorAll('a[href^="#raw:"]').forEach(a => a.addEventListener("click", ev => {
    ev.preventDefault(); const [, d, p] = a.getAttribute("href").split(":"); show("wiki"); openRaw(d, +p);
  }));
  $("#errataList").querySelectorAll('a[href^="#wl:"]').forEach(a => a.addEventListener("click", async ev => {
    ev.preventDefault(); const r = await api("/api/resolve?name=" + a.getAttribute("href").slice(4));
    if (r.path) location.hash = "page=" + encodeURIComponent(r.path);
  }));
}

// ---------------------------------------------------------------- gates
const fields = sel => Object.fromEntries([...document.querySelectorAll(sel + " input")].map(i => [i.name, i.type === "checkbox" ? i.checked : i.value]));
const color = s => esc(s).replace(/^(PASS)/, '<span class="p">$1</span>').replace(/^(FAIL)/, '<span class="f">$1</span>').replace(/^(MISSING)/, '<span class="m">$1</span>');
$("#runClock").onclick = async () => {
  try {
    const r = await post("/api/gate/clock", fields("#clockFields"));
    const d = Object.entries(r.derived).map(([k, v]) => `${k}=${+v.toFixed(4)}`).join(", ");
    $("#clockOut").innerHTML = `derived MHz: ${d}\n\n` + r.results.map(([s, m]) => color(`${s.padEnd(8)}${m}`)).join("\n") + `\n\nVERDICT: ${r.verdict}`;
  } catch (e) { $("#clockOut").textContent = e.message; }
};
$("#runBaud").onclick = async () => {
  try {
    const r = await post("/api/gate/baud", fields("#baudFields"));
    $("#baudOut").innerHTML = r.lines.map(color).join("\n") + `\n\nVERDICT: ${r.verdict}`;
  } catch (e) { $("#baudOut").textContent = e.message; }
};

// ---------------------------------------------------------------- ask
$("#askBtn").onclick = async () => {
  const q = $("#askq").value.trim(); if (!q) return;
  $("#askBtn").disabled = true;
  const box = document.createElement("div"); $("#askOut").prepend(box);
  box.innerHTML = `<div class="answer"><b>${esc(q)}</b><p class="sub">위키를 찾아보는 중…</p></div>`;
  try {
    const r = await post("/api/ask", {q, model: $("#askModel").value});
    const poll = async () => {
      const j = await api("/api/job?id=" + r.job);
      if (j.status === "running") { box.querySelector(".sub").textContent = `위키를 찾아보는 중… (${(j.events || []).length}단계)`; return setTimeout(poll, 2000); }
      box.innerHTML = `<div class="answer"><b>${esc(q)}</b> <span class="badge">${j.model}${j.cost != null ? " · $" + j.cost.toFixed(3) : ""}</span>${md(j.result || "(답이 비었습니다)")}</div>`;
      box.querySelectorAll('a[href^="#wl:"]').forEach(a => a.addEventListener("click", async ev => {
        ev.preventDefault(); const rr = await api("/api/resolve?name=" + a.getAttribute("href").slice(4));
        if (rr.path) location.hash = "page=" + encodeURIComponent(rr.path);
      }));
      $("#askBtn").disabled = false;
    };
    poll();
  } catch (e) { box.innerHTML = `<div class="warnbox">${esc(e.message)}</div>`; $("#askBtn").disabled = false; }
};

document.getElementById("navObs").onclick = e => { e.preventDefault(); openObsidian("wiki/index.md"); };
routeHash();
