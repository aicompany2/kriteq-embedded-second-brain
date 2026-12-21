import {marked} from "./vendor/marked.esm.js";
import DOMPurify from "./vendor/purify.es.mjs";
import yaml from "./vendor/js-yaml.mjs";
import {check, clockGate, baudGate, verdict} from "./gates.js";

const $ = s => document.querySelector(s);
const esc = s => String(s ?? "").replace(/[&<>"]/g, c => ({"&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;"}[c]));
let KRW = 1450;
const usd = v => "$" + (v < 0.1 ? v.toFixed(3) : v.toFixed(2));
const money = v => `${usd(v)} <span class="krw">(약 ₩${Math.round(v * KRW).toLocaleString("ko-KR")})</span>`;
const TOKEN = document.querySelector('meta[name="study-token"]').content;
const FOLDERS = ["sources", "devices", "peripherals", "registers", "constraints", "procedures", "errata", "synthesis"];
const TYPE_KO = {devices: "장치", peripherals: "주변장치", registers: "레지스터", constraints: "제약", procedures: "절차", errata: "에라타", synthesis: "종합", sources: "원문 발췌"};
const CITE_RE = /\b([A-Z]{1,6}\d{2,6}[A-Z0-9-]*)\s+p\.\s?(\d{1,4})\b/g;
const RAWLINK_RE = /^([A-Z]{1,6}\d{2,6}[A-Z0-9-]*) p(\d{4})$/;

async function api(path, opts = {}) {
  const r = await fetch(path, {...opts, headers: {"X-Study-Token": TOKEN, ...(opts.headers || {})}});
  const j = await r.json().catch(() => ({error: "응답을 읽지 못했습니다"}));
  if (!r.ok) throw new Error(j.error || r.statusText);
  return j;
}
const post = (path, body) => api(path, {method: "POST", headers: {"Content-Type": "application/json"}, body: JSON.stringify(body)});

function toast(msg, ms = 3500) {
  const t = $("#toast");
  t.textContent = msg; t.hidden = false;
  clearTimeout(toast.t); toast.t = setTimeout(() => (t.hidden = true), ms);
}

// ------------------------------------------------------------ markdown
function splitFront(text) {
  const m = text.match(/^---\n([\s\S]*?)\n---\n?/);
  if (!m) return {front: {}, body: text};
  let front = {};
  try { front = yaml.load(m[1]) || {}; } catch { front = {}; }
  return {front, body: text.slice(m[0].length)};
}
let PAGE_NAMES = new Set();
function md(text) {
  // [[RM0090 p0228|RM0090 p.228]] (Obsidian citation link) -> raw page link
  text = text.replace(/\[\[([^\]|#\\]+)(?:#[^\]|]*)?(?:\\?\|([^\]]+))?\]\]/g, (_, n, a) => {
    const name = n.trim().split("/").pop().replace(/\.md$/, "");
    const raw = name.match(RAWLINK_RE);
    if (raw) return `[${a || name}](#raw:${raw[1]}:${+raw[2]})`;
    return `[${a || name}](#wl:${encodeURIComponent(name)})`;
  });
  text = text.replace(CITE_RE, (m, d, p, off, s) => (s[off - 1] === "[" ? m : `[${m}](#raw:${d}:${+p})`));
  // "1~2 MHz" is a range, not strikethrough: only Obsidian-style ~~double~~ strikes text
  text = text.replace(/(^|[^~\\])~(?!~)/g, "$1\\~");
  const div = document.createElement("div");
  div.innerHTML = DOMPurify.sanitize(marked.parse(text));
  div.querySelectorAll("a[href^='#wl:']").forEach(a => {
    a.classList.add("wl");
    if (!PAGE_NAMES.has(decodeURIComponent(a.getAttribute("href").slice(4)))) a.classList.add("missing");
  });
  div.querySelectorAll("a[href^='#raw:']").forEach(a => a.classList.add("cite"));
  return div.innerHTML;
}

// ------------------------------------------------------------ routing
let lastTab = "home";
function show(tab) {
  document.querySelectorAll(".tab").forEach(t => t.classList.toggle("on", t.id === "tab-" + tab));
  document.querySelectorAll(".nav a").forEach(a => a.classList.toggle("on", a.dataset.tab === tab));
  const loaders = {home: loadHome, key: loadSettings, docs: loadDocs, learn: () => loadLearn(LEARN_DOC), wiki: loadTree, study: () => { fillQuizDocs(); if (!$("#quiz").children.length) newQuiz(false); }, gate: loadGates, obsidian: loadObsidian};
  (loaders[tab] || (() => {}))();
}
function route() {
  const rawHash = location.hash.slice(1);
  if (rawHash.startsWith("page=")) {
    const [pp, hh] = rawHash.slice(5).split("&h=");
    lastTab = "wiki"; show("wiki"); openPage(decodeURIComponent(pp), hh ? decodeURIComponent(hh) : ""); return;
  }
  if (rawHash.startsWith("learn=")) { LEARN_DOC = decodeURIComponent(rawHash.slice(6)); lastTab = "learn"; show("learn"); return; }
  const h = decodeURIComponent(rawHash) || "home";
  if (h.startsWith("wl:")) { openWikilink(h.slice(3)); return; }
  if (h.startsWith("raw:")) { const [, d, p] = h.split(":"); openRaw(d, +p); history.replaceState(null, "", "#" + (lastTab === "wiki" && CURRENT_PAGE ? "page=" + encodeURIComponent(CURRENT_PAGE) : lastTab)); return; }
  lastTab = h; show(h);
}
window.addEventListener("hashchange", route);

let PAGES = [];
async function refreshPages() {
  PAGES = await api("/api/pages");
  PAGE_NAMES = new Set(PAGES.map(p => p.name));
}
async function openWikilink(name) {
  if (!PAGES.length) await refreshPages();
  const hit = PAGES.find(p => p.name === name) || PAGES.find(p => p.name.toLowerCase() === name.toLowerCase());
  if (hit) location.hash = "page=" + encodeURIComponent(hit.path);
  else { toast(`"${name}" 쪽은 아직 없습니다. 그 내용이 있는 장을 넣으면 생깁니다.`); history.back(); }
}

// ------------------------------------------------------------ home
let STATUS = null;
async function status() {
  STATUS = await api("/api/status");
  KRW = STATUS.prefs.usd_krw || 1450;
  $("#keyDot").classList.toggle("ok", STATUS.key_ok);
  const sp = STATUS.spending, m = STATUS.models[STATUS.prefs.model];
  $("#costbar").innerHTML = `<div class="${STATUS.key_ok ? "on" : "off"}">${STATUS.key_ok ? "Claude 연결됨" : "Claude 연결 안 됨"} · ${esc(m.label.split(" ·")[0])}</div>
    <div>오늘 ${money(sp.today)}</div><div>이번 달 ${money(sp.month)}${sp.budget ? ` / 예산 ${usd(sp.budget)}` : ""}</div>
    ${sp.over_budget ? `<div class="bad">이번 달 예산을 넘었습니다</div>` : ""}`;
  return STATUS;
}
async function loadHome() {
  const s = await status();
  $("#stats").innerHTML = [
    [s.pages, "위키 쪽"], [s.counts.registers, "레지스터"], [s.counts.constraints, "제약"],
    [`${s.quiz_right}/${s.quiz_seen}`, "퀴즈 맞힘 / 푼 문제"], [money(s.spending.month), "이번 달 API 비용"],
  ].map(([b, t]) => `<div class="stat"><b>${b}</b><span>${t}</span></div>`).join("") +
    (s.key_ok ? "" : `<div class="warnbox" style="grid-column:1/-1">API 키가 아직 확인되지 않았습니다 (${esc(s.key_msg)}). <a href="#key">설정</a>에서 키 넣는 법을 보세요. 위키 둘러보기·퀴즈·계산 검사는 키 없이도 됩니다.</div>`);
  const gl = await api("/api/guides");
  $("#homeGuides").innerHTML = gl.length ? `<h3>공부하기</h3><div class="gcards">${gl.map(g => `<a class="gcard" href="#learn=${encodeURIComponent(g.doc)}">
      <b>${esc(g.doc)}</b><span>${esc(g.one_line || (g.has_guide ? "" : "공부 안내가 아직 없습니다. 눌러서 만드세요."))}</span>
      ${g.steps ? `<i class="bar"><i style="width:${Math.round(100 * g.done / g.steps)}%"></i></i><small>공부 순서 ${g.done}/${g.steps}단계</small>` : ""}</a>`).join("")}</div>` : "";
  $("#recent").innerHTML = s.log.filter(l => l.startsWith("- ")).length
    ? `<ul class="log">${s.log.filter(l => l.startsWith("- ")).reverse().map(l => `<li>${esc(l.slice(2))}</li>`).join("")}</ul>`
    : `<p class="sub">아직 없습니다.</p>`;
}

// ------------------------------------------------------------ settings
async function loadSettings() {
  const s = await status();
  $("#keyBox").innerHTML = `<p>${s.key_ok ? `<span class="okc">사용 중</span>` : `<span class="bad">확인 안 됨</span>`} · 읽은 곳: <b>${esc(s.key_source)}</b><br><span class="muted">${esc(s.key_msg)}</span></p>`;
  $("#keyFilePath").textContent = s.key_file;
  $("#modelSelect").innerHTML = Object.entries(s.models).map(([id, m]) => `<option value="${id}" ${id === s.prefs.model ? "selected" : ""}>${m.label}</option>`).join("");
  $("#effortSelect").value = s.prefs.effort;
  $("#krwInput").value = s.prefs.usd_krw;
  $("#budgetInput").value = s.prefs.monthly_budget_usd || "";
  const sp = s.spending;
  $("#spendBox").innerHTML = `<table class="mini"><tr><th>오늘</th><td>${money(sp.today)}</td><th>이번 달</th><td>${money(sp.month)}</td></tr><tr><th>정리·공부 안내에 쓴 돈</th><td>${money((sp.ingest || 0) + (sp.guide || 0))}</td><th>질문에 쓴 돈</th><td>${money(sp.ask || 0)}</td></tr><tr><th>전체</th><td>${money(sp.total)}</td><th>호출 수</th><td>${sp.calls}번</td></tr></table><p class="muted small">비용은 호출마다 API가 돌려준 토큰 수에 가격을 곱한 값입니다. 정확한 청구액은 console.anthropic.com의 Billing에서 확인하세요.</p>`;
  const rows = await Promise.all(Object.entries(s.models).map(async ([id, m]) => {
    const p = m.input * 100 * 3200 / 3.2 / 1e6 + m.output * 100 * 1400 * 1.4 / 1e6;
    return `<tr><td>${m.label}</td><td>$${m.input.toFixed(2)}</td><td>$${m.output.toFixed(2)}</td><td>${money(p)}</td></tr>`;
  }));
  $("#priceTable").innerHTML = `<table class="mini"><tr><th>모델</th><th>입력 100만 토큰</th><th>출력 100만 토큰</th><th>100쪽 정리 대략</th></tr>${rows.join("")}</table>
    <p class="muted small">가격은 2026-12-21 기준 Anthropic 공개 가격입니다. 실제 비용은 작업마다 응답에 찍힌 토큰 수로 계산해 보여 드립니다.</p>`;
}
$("#keyRecheck").addEventListener("click", async () => {
  $("#keyStatus").textContent = "확인 중…";
  const r = await post("/api/recheck-key", {});
  $("#keyStatus").innerHTML = r.key_ok ? `<span class="okc">${esc(r.key_msg)}</span>` : `<span class="bad">${esc(r.key_msg)}</span>`;
  loadSettings();
});
["#modelSelect", "#effortSelect", "#krwInput", "#budgetInput"].forEach(id => $(id).addEventListener("change", async () => {
  await post("/api/prefs", {model: $("#modelSelect").value, effort: $("#effortSelect").value, usd_krw: $("#krwInput").value || 1450, monthly_budget_usd: $("#budgetInput").value || 0});
  toast("저장했습니다.");
  loadSettings();
}));
// paid actions: when the month's budget is used up, ask before going on
async function paidPost(path, body) {
  try { return await post(path, body); }
  catch (e) {
    if (/예산/.test(e.message) && confirm(e.message + "\n\n이번만 계속할까요?")) return post(path, {...body, over_budget_ok: true});
    throw e;
  }
}

// ------------------------------------------------------------ documents
let DOC = null, JOB = null;
async function loadDocs() {
  const s = await status();
  $("#pdfList").innerHTML = s.pdfs.length
    ? `<div class="pdfs">넣어 둔 PDF: ${s.pdfs.map(f => `<button class="ghost" data-f="${esc(f)}">${esc(f)}</button>`).join(" ")}</div>` : "";
  $("#pdfList").querySelectorAll("button").forEach(b => b.onclick = () => openDoc(b.dataset.f));
}
const drop = $("#drop");
drop.addEventListener("dragover", e => { e.preventDefault(); drop.classList.add("hover"); });
drop.addEventListener("dragleave", () => drop.classList.remove("hover"));
drop.addEventListener("drop", e => { e.preventDefault(); drop.classList.remove("hover"); if (e.dataTransfer.files[0]) upload(e.dataTransfer.files[0]); });
$("#pdfInput").addEventListener("change", e => e.target.files[0] && upload(e.target.files[0]));

async function upload(file) {
  $("#docinfo").innerHTML = `<p class="docinfo">보관함 폴더로 복사하는 중… ${esc(file.name)} (${(file.size / 1e6).toFixed(1)} MB)</p>`;
  try {
    const r = await api("/api/upload", {method: "POST", headers: {"X-Filename": file.name}, body: file});
    await openDoc(r.file);
    loadDocs();
  } catch (e) { $("#docinfo").innerHTML = `<div class="warnbox">${esc(e.message)}</div>`; }
}
async function openDoc(fileName) {
  $("#docinfo").innerHTML = `<p class="docinfo">목차 읽는 중… ${esc(fileName)}</p>`;
  try {
    const o = await api("/api/outline?file=" + encodeURIComponent(fileName));
    DOC = o;
    $("#docinfo").innerHTML = `<div class="docinfo"><b>${esc(o.title || o.file)}</b> · ${o.pages}쪽 · 인용 이름 <input id="docid" value="${esc(o.doc_id)}" size="10"> <span class="muted">(위키에 "${esc(o.doc_id)} p.228"처럼 적힙니다)</span>
      <div class="range">쪽 번호로 직접: <input id="rangeFrom" type="number" min="1" max="${o.pages}" placeholder="시작"> ~ <input id="rangeTo" type="number" min="1" max="${o.pages}" placeholder="끝"></div></div>`;
    $("#outline").innerHTML = `<div class="outline">` + o.items.map((it, i) => {
      const covered = o.done.some(r => r[0] <= it.start && r[1] >= it.end);
      return `<label class="d${it.depth}"><input type="checkbox" data-i="${i}"> ${esc(it.title)}${covered ? ` <span class="badge done">정리됨</span>` : ""}<span class="pg">p.${it.start}–${it.end} · ${it.pages}쪽</span></label>`;
    }).join("") + `</div>`;
    $("#ingestbar").hidden = false;
    $("#outline").querySelectorAll("input").forEach(cb => cb.addEventListener("change", updateEstimate));
    ["#rangeFrom", "#rangeTo"].forEach(id => $(id).addEventListener("input", updateEstimate));
    updateEstimate();
  } catch (e) { $("#docinfo").innerHTML = `<div class="warnbox">PDF를 읽지 못했습니다: ${esc(e.message)}</div>`; }
}
function selectedRanges() {
  const picked = [...$("#outline").querySelectorAll("input:checked")].map(cb => DOC.items[+cb.dataset.i]);
  const secs = picked.filter(s => !picked.some(p => p !== s && p.start <= s.start && p.end >= s.end && p.depth < s.depth))
    .map(s => ({title: s.title, start: s.start, end: s.end}));
  const a = +$("#rangeFrom")?.value, b = +$("#rangeTo")?.value;
  if (a && b && b >= a) secs.push({title: `p.${a}–${b}`, start: a, end: Math.min(b, DOC.pages)});
  return secs;
}
let EST = null;
async function updateEstimate() {
  const secs = selectedRanges();
  const pages = secs.reduce((n, s) => n + s.end - s.start + 1, 0);
  $("#selcount").textContent = `${secs.length}개 구간 · ${pages}쪽 선택`;
  EST = await api("/api/estimate?pages=" + pages);
  $("#estimate").innerHTML = pages ? `${money(EST.mid)} · 범위 ${usd(EST.lo)}~${usd(EST.hi)}` : "$0";
  $("#estModel").textContent = `· ${EST.label}, 꼼꼼함 ${({low: "낮음", medium: "보통", high: "높음"})[EST.effort]}`;
  $("#ingestBtn").disabled = !pages || !!JOB;
}
$("#ingestStop").addEventListener("click", () => JOB && post("/api/stop", {id: JOB}));
$("#ingestBtn").addEventListener("click", async () => {
  const ranges = selectedRanges();
  const pages = ranges.reduce((n, s) => n + s.end - s.start + 1, 0);
  if (EST && !confirm(`${pages}쪽을 정리합니다.\n예상 비용 ${usd(EST.mid)} (약 ₩${Math.round(EST.mid * KRW).toLocaleString("ko-KR")}), 범위 ${usd(EST.lo)}~${usd(EST.hi)}\n내 API 키의 계정에 청구됩니다. 계속할까요?`)) return;
  try {
    const r = await paidPost("/api/ingest", {file: DOC.file, doc_id: $("#docid").value.trim(), title: DOC.title || DOC.file, ranges});
    JOB = r.job;
    $("#ingestBtn").disabled = true; $("#ingestStop").hidden = false;
    watchIngest();
  } catch (e) { $("#jobview").innerHTML = `<div class="warnbox">${esc(e.message)}</div>`; }
});
async function watchIngest() {
  const j = await api("/api/job?id=" + JOB);
  const done = j.lines.filter(l => l.done).length;
  const badge = {running: ["running", "진행 중"], done: ["done", "완료"], error: ["error", "오류"], stopped: ["error", "멈춤"]}[j.status];
  $("#jobview").innerHTML = `<div class="job"><span class="badge ${badge[0]}">${badge[1]}</span> ${j.meta.chunks || "?"}단계 중 ${done}개 끝 · 지금까지 ${j.status === "running" ? "약 " : ""}${money(j.status === "running" ? Math.max(j.live_cost, j.cost) : j.cost)} · 새 쪽 ${j.meta.new || 0} · 보탠 쪽 ${j.meta.merged || 0} · 문제 ${j.meta.quiz || 0}
    <div class="events">${j.lines.map(l => esc(l.text)).join("\n")}</div>
    ${j.status === "done" ? `<p>실제 비용 <b>${money(j.cost)}</b>${EST ? ` (예상 ${usd(EST.mid)})` : ""}. 보관함 폴더에 바로 써졌습니다. <a class="btnlink" href="#learn=${encodeURIComponent(j.meta.doc)}">공부 시작하기 →</a> · <a href="#wiki">위키에서 보기</a> · <a href="#study">문제 풀기</a></p>` : ""}
    ${j.error ? `<div class="warnbox">${esc(j.error)} 지금까지 비용 ${money(j.cost)}.</div>` : ""}</div>`;
  if (j.status !== "running") status();
  const box = $("#jobview .events"); if (box) box.scrollTop = box.scrollHeight;
  if (j.status === "running") setTimeout(watchIngest, 1200);
  else { JOB = null; $("#ingestStop").hidden = true; updateEstimate(); if (DOC) openDoc(DOC.file); }
}

// ------------------------------------------------------------ learn (study course)
let LEARN_DOC = "";
const where = x => x.page ? `${x.page}${x.heading ? " › " + x.heading : ""}` : "";
function goLinks(x) {
  if (!x.path) return "";
  return `<span class="go"><a href="#page=${encodeURIComponent(x.path)}${x.heading ? "&h=" + encodeURIComponent(x.heading) : ""}">위키 › ${esc(where(x))}</a><button class="obs small" data-obs="${esc(x.path)}" data-h="${esc(x.heading || "")}">옵시디언 ↗</button></span>`;
}
async function loadLearn(doc) {
  const list = await api("/api/guides");
  await refreshPages();
  if (!list.length) {
    $("#learnDocs").innerHTML = "";
    $("#learn").innerHTML = `<h1>공부하기</h1><p class="sub">아직 넣은 문서가 없습니다. <a href="#docs">문서 넣기</a>에서 데이터시트 PDF를 넣고 쓰는 장을 고르면, 정리가 끝나는 대로 여기에 공부 안내가 생깁니다.</p>`;
    return;
  }
  if (!doc || !list.some(g => g.doc === doc)) doc = (list.find(g => g.has_guide) || list[0]).doc;
  LEARN_DOC = doc;
  $("#learnDocs").innerHTML = list.length > 1 ? `<div class="doctabs">${list.map(g => `<a href="#learn=${encodeURIComponent(g.doc)}" class="${g.doc === doc ? "on" : ""}">${esc(g.doc)}</a>`).join("")}</div>` : "";
  const meta = list.find(g => g.doc === doc);
  const g = await api("/api/guide?doc=" + encodeURIComponent(doc));
  if (g.error) {
    const e = await api("/api/guide-estimate?doc=" + encodeURIComponent(doc));
    $("#learn").innerHTML = `<h1>${esc(doc)} 공부하기</h1><p class="sub">${esc(meta.title)}</p>
      <div class="tool"><h3>공부 안내가 아직 없습니다</h3><p>정리된 위키 쪽을 읽고 한 줄 요약, 꼭 알 것, 공부 순서, 자주 틀리는 것을 만듭니다.</p>
      ${e.error ? `<div class="warnbox">${esc(e.error)}</div>` : `<p>예상 비용 <b>${money(e.mid)}</b> · 범위 ${usd(e.lo)}~${usd(e.hi)} · ${esc(e.label)}</p><button class="primary" id="guideMake">공부 안내 만들기</button>`}
      <div id="guideJob"></div></div>`;
    if ($("#guideMake")) $("#guideMake").onclick = () => makeGuide(doc, e);
    return;
  }
  const done = new Set(g.done || []);
  const pct = g.steps.length ? Math.round(100 * done.size / g.steps.length) : 0;
  $("#learn").innerHTML = `
    <div class="lhead">
      <div><div class="k">${esc(doc)} · ${esc(g.title)}</div>
      <h1>${md(g.one_line).replace(/^<p>|<\/p>\s*$/g, "")}</h1></div>
      <div class="lbtns"><button class="obs" id="guideObs">옵시디언에서 이 안내 열기 ↗</button><button class="ghost small" id="guideRemake">다시 만들기</button></div>
    </div>
    <div class="overview">${md(g.overview)}</div>
    <div class="lprog">
      <div><b>${done.size}/${g.steps.length}</b> 공부 순서<i class="bar"><i style="width:${pct}%"></i></i></div>
      <div><b>${g.quiz_right}/${g.quiz_total}</b> 확인 문제 맞힘<a class="btnlink" href="#study" id="learnQuiz">이 문서 문제 풀기 →</a></div>
      <div class="muted small">읽은 위키 ${g.pages}쪽으로 만듦 · ${esc((STATUS?.models?.[g.model]?.label || g.model).split(" ·")[0])} · ${usd(g.cost)}</div>
    </div>
    <h2>꼭 알 것 ${g.must_know.length}가지</h2>
    <div class="must">${g.must_know.map((m, i) => `<div class="mcard"><b class="n">${i + 1}</b><div>${md(m.text)}${goLinks(m)}</div></div>`).join("")}</div>
    <h2>공부 순서</h2>
    <ol class="steps2">${g.steps.map((st, i) => `<li class="${done.has(i) ? "done" : ""}">
      <div class="sh"><span class="num">${i + 1}</span><b>${esc(st.title)}</b><label class="chk"><input type="checkbox" data-step="${i}" ${done.has(i) ? "checked" : ""}> 다 봤어요</label></div>
      <div class="sx">${md(st.explain)}</div><div class="sl">${st.links.map(goLinks).join("")}</div></li>`).join("")}</ol>
    ${g.pitfalls.length ? `<h2>자주 틀리는 것</h2><div class="pits">${g.pitfalls.map(m => `<div class="pit">${md(m.text)}${goLinks(m)}</div>`).join("")}</div>` : ""}
    ${g.glossary.length ? `<h2>용어</h2><div class="gloss">${g.glossary.map(x => `<div><code>${esc(x.term)}</code><span>${esc(x.meaning)}</span></div>`).join("")}</div>` : ""}`;
  $("#learn").querySelectorAll("button[data-obs]").forEach(b => b.onclick = () => openObsidian("wiki/" + b.dataset.obs, b.dataset.h));
  $("#guideObs").onclick = () => openObsidian(`wiki/study/${doc} 공부 안내.md`);
  $("#learnQuiz").onclick = () => { setTimeout(() => { fillQuizDocs().then(() => { $("#quizDoc").value = doc; newQuiz(false); }); }, 50); };
  $("#guideRemake").onclick = async () => {
    const e = await api("/api/guide-estimate?doc=" + encodeURIComponent(doc));
    if (e.error) return toast(e.error);
    makeGuide(doc, e);
  };
  $("#learn").querySelectorAll("input[data-step]").forEach(cb => cb.onchange = async () => {
    await post("/api/guide/check", {doc, step: +cb.dataset.step, done: cb.checked});
    loadLearn(doc);
  });
}
async function makeGuide(doc, e) {
  if (!confirm(`${doc} 공부 안내를 만듭니다.\n예상 비용 ${usd(e.mid)} (약 ₩${Math.round(e.mid * KRW).toLocaleString("ko-KR")}), 범위 ${usd(e.lo)}~${usd(e.hi)}\n내 API 키의 계정에 청구됩니다. 계속할까요?`)) return;
  let id;
  try { id = (await paidPost("/api/guide", {doc})).job; } catch (err) { toast(err.message, 6000); return; }
  let box = $("#guideJob");
  if (!box) { $("#learn").insertAdjacentHTML("afterbegin", `<div id="guideJob"></div>`); box = $("#guideJob"); }
  const tick = async () => {
    const j = await api("/api/job?id=" + id);
    box.innerHTML = `<div class="job"><span class="badge ${j.status === "running" ? "running" : j.status === "done" ? "done" : "error"}">${j.status === "running" ? "만드는 중" : j.status === "done" ? "완료" : "오류"}</span> ${esc(j.lines.map(l => l.text).join(" · "))} · ${j.status === "running" ? "약 " : "실제 "}${money(j.status === "running" ? j.live_cost : j.cost)}${j.error ? `<div class="warnbox">${esc(j.error)}</div>` : ""}</div>`;
    if (j.status === "running") return setTimeout(tick, 800);
    status();
    if (j.status === "done") loadLearn(doc);
  };
  tick();
}

// ------------------------------------------------------------ wiki
let CURRENT_PAGE = null;
async function loadTree() { await refreshPages(); renderTree(PAGES); }
function renderTree(list, label) {
  if (!list.length) { $("#tree").innerHTML = `<p class="sub">${label ? "찾은 쪽이 없습니다." : `아직 비어 있습니다. <a href="#docs">문서 넣기</a>에서 시작하세요.`}</p>`; return; }
  const by = {};
  for (const p of list) (by[p.path.split("/")[0]] ||= []).push(p);
  $("#tree").innerHTML = `<div class="tree">${label ? `<h4>${esc(label)}</h4>` : ""}` + FOLDERS.filter(f => by[f]).map(f =>
    `<h4>${TYPE_KO[f]} · ${by[f].length}</h4>` + by[f].map(p =>
      `<a href="#page=${encodeURIComponent(p.path)}" data-path="${esc(p.path)}" title="${esc(p.title)}">${esc(p.name)}<small>${esc(p.title !== p.name ? p.title : "")}</small></a>`).join("")).join("") + `</div>`;
}
let searchT;
$("#search").addEventListener("input", e => {
  clearTimeout(searchT);
  const v = e.target.value.trim();
  searchT = setTimeout(async () => v ? renderTree(await api("/api/search?q=" + encodeURIComponent(v)), `검색 "${v}"`) : renderTree(PAGES), 200);
});
const normH = t => String(t).replace(/[`*_\[\]]/g, "").replace(/\s+/g, " ").trim().toLowerCase();
async function openPage(path, heading = "") {
  if (!PAGES.length) await refreshPages();
  if (!$("#tree").children.length) renderTree(PAGES);
  CURRENT_PAGE = path;
  let p;
  try { p = await api("/api/page?path=" + encodeURIComponent(path)); } catch { $("#page").innerHTML = `<p class="sub">쪽을 찾지 못했습니다.</p>`; return; }
  document.querySelectorAll(".tree a").forEach(a => a.classList.toggle("on", a.dataset.path === path));
  const {front, body} = splitFront(p.text);
  const name = path.split("/").pop().replace(/\.md$/, "");
  const chips = [front.type && `종류 ${front.type}`, ...(Array.isArray(front.devices) ? front.devices : []), ...(Array.isArray(front.tags) ? front.tags.map(t => "#" + t) : [])].filter(Boolean);
  const limits = Array.isArray(front.limits) ? front.limits : [];
  $("#page").innerHTML = `<div class="pagehead"><h1>${esc(front.title || name)}</h1><button class="obs" id="pageObs">옵시디언 ↗</button></div>
    <div class="front">${chips.map(c => `<span>${esc(c)}</span>`).join("")}</div>
    ${limits.length ? `<div class="limits">${limits.map(l => esc(`${l.name}: ${l.allowed ? "allowed [" + l.allowed.join(", ") + "]" : `${l.min ?? "-"} .. ${l.max ?? "-"}`}${l.formula ? "  " + l.formula : ""}  [${l.cite || "출처 없음"}]`)).join("<br>")}</div>` : ""}
    ${md(body.replace(/^#\s+.*\n+/, ""))}
    ${p.backlinks.length ? `<div class="backl"><b>이 쪽을 가리키는 쪽</b><br>${p.backlinks.map(b => `<a href="#page=${encodeURIComponent(b)}">${esc(b.split("/").pop().replace(/\.md$/, ""))}</a>`).join("")}</div>` : ""}`;
  $("#pageObs").onclick = () => openObsidian("wiki/" + path);
  if (heading) {
    const want = normH(heading);
    const el = [...$("#page").querySelectorAll("h2,h3,h4,h5,h6")].find(h => normH(h.textContent) === want);
    if (el) {
      el.scrollIntoView({block: "start"}); el.classList.add("flash");
      const ob = document.createElement("button"); ob.className = "obs small"; ob.textContent = "이 제목을 옵시디언에서 ↗";
      ob.onclick = () => openObsidian("wiki/" + path, heading); el.append(" ", ob);
    }
  } else window.scrollTo(0, 0);
}
async function openRaw(docId, page) {
  if (!$("#tab-wiki").classList.contains("on")) { lastTab = "wiki"; show("wiki"); }
  const r = await api(`/api/raw?doc=${encodeURIComponent(docId)}&page=${page}`);
  const pane = $("#rawpane");
  pane.hidden = false; $("#wikigrid").classList.add("withraw");
  pane.innerHTML = `<div class="hd"><b>${esc(docId)} p.${page} · 원문</b><span><button data-p="${page - 1}">◀</button><button data-p="${page + 1}">▶</button><button id="rawClose">닫기</button></span></div>
    ${r.text != null ? `<pre>${esc(r.text)}</pre>` : `<p class="sub">이 쪽은 아직 넣지 않았습니다. 문서 넣기에서 이 쪽이 든 장을 정리하면 원문이 저장됩니다.</p>`}`;
  pane.querySelectorAll("button[data-p]").forEach(b => b.onclick = () => openRaw(docId, +b.dataset.p));
  $("#rawClose").onclick = () => { pane.hidden = true; $("#wikigrid").classList.remove("withraw"); };
}

// ------------------------------------------------------------ quiz
let QUIZ = [];
async function fillQuizDocs() {
  const s = STATUS || await status();
  const cur = $("#quizDoc").value;
  $("#quizDoc").innerHTML = `<option value="">모든 문서</option>` + Object.entries(s.docs).map(([id, d]) => `<option value="${esc(id)}">${esc(id)} · ${esc(d.title)}</option>`).join("");
  $("#quizDoc").value = cur;
}
async function newQuiz(onlyWrong) {
  QUIZ = await api(`/api/quiz?doc=${encodeURIComponent($("#quizDoc").value)}&wrong=${onlyWrong ? 1 : 0}`);
  await refreshPages();
  if (!QUIZ.length) { $("#quiz").innerHTML = `<p class="sub">${onlyWrong ? "다시 풀 문제가 없습니다." : "아직 문제가 없습니다. 문서를 정리하면 문제가 생깁니다."}</p>`; updateScore(); return; }
  $("#quiz").innerHTML = QUIZ.map((q, i) => `<div class="qcard" data-i="${i}">
      <div class="k">${q.kind === "limit" ? "한계값" : "개념·값"} · ${esc(q.cite || "")}${q.progress ? (q.progress.last ? " · 지난번 맞힘" : " · 지난번 틀림") : ""}</div>
      <div class="q">${md(q.question)}</div>
      <div class="opts">${q.choices.map((c, j) => `<button class="opt" data-j="${j}">${String.fromCharCode(9312 + j)} ${esc(c)}</button>`).join("")}</div>
      <div class="res" hidden></div></div>`).join("");
  $("#quiz").querySelectorAll(".opt").forEach(b => b.addEventListener("click", () => answer(b)));
  updateScore();
}
async function answer(btn) {
  const card = btn.closest(".qcard");
  if (card.dataset.done) return;
  card.dataset.done = "1";
  const q = QUIZ[+card.dataset.i];
  const j = +btn.dataset.j, ok = j === q.answer_index;
  card.querySelectorAll(".opt").forEach(b => { b.disabled = true; if (+b.dataset.j === q.answer_index) b.classList.add("right"); });
  if (!ok) btn.classList.add("wrong");
  const res = card.querySelector(".res");
  res.hidden = false; res.className = "res " + (ok ? "ok" : "no");
  res.innerHTML = `<b>${ok ? "맞았습니다" : "틀렸습니다"}</b> ${md(q.explanation || "")} ${q.cite ? md("출처: " + q.cite) : ""} ${q.page_link ? md(`관련 쪽: [[${q.page_link}]]`) : ""}`;
  await post("/api/quiz/answer", {id: q.id, ok});
  updateScore();
}
async function updateScore() {
  const s = await status();
  $("#score").textContent = `푼 문제 ${s.quiz_seen} · 지금 맞힌 상태 ${s.quiz_right} · 다시 풀 문제 ${s.quiz_seen - s.quiz_right} · 전체 ${s.quiz_total}문제`;
}
$("#quizNew").addEventListener("click", () => newQuiz(false));
$("#quizWrong").addEventListener("click", () => newQuiz(true));
$("#quizDoc").addEventListener("change", () => newQuiz(false));

// ------------------------------------------------------------ ask
$("#askInput").addEventListener("keydown", e => { if (e.key === "Enter") $("#askBtn").click(); });
let askT;
$("#askInput").addEventListener("input", () => {
  clearTimeout(askT);
  const q = $("#askInput").value.trim();
  if (!q) { $("#askEst").textContent = ""; return; }
  askT = setTimeout(async () => {
    const e = await api("/api/ask-estimate?q=" + encodeURIComponent(q));
    $("#askEst").innerHTML = e.error ? esc(e.error) : `예상 비용 ${money(e.mid)} · 범위 ${usd(e.lo)}~${usd(e.hi)} · 근거 쪽 ${e.pages}개, 입력 약 ${e.input_tokens.toLocaleString()}토큰 · ${esc(e.label)}`;
  }, 350);
});
$("#askBtn").addEventListener("click", async () => {
  const q = $("#askInput").value.trim();
  if (!q) return;
  const box = document.createElement("div");
  box.className = "answer";
  box.innerHTML = `<div class="k">질문: ${esc(q)}</div><div class="body"><span class="muted">생각하는 중…</span></div>`;
  $("#answer").prepend(box);
  let id;
  try { id = (await paidPost("/api/ask", {q})).job; } catch (e) { box.querySelector(".body").innerHTML = `<div class="warnbox">${esc(e.message)}</div>`; return; }
  await refreshPages();
  const tick = async () => {
    const j = await api("/api/job?id=" + id);
    if (j.text) box.querySelector(".body").innerHTML = md(j.text) + (j.status === "running" ? `<div class="muted small">지금까지 약 ${money(j.live_cost)}</div>` : "");
    if (j.status === "running") return setTimeout(tick, 500);
    status();
    if (j.error) { box.querySelector(".body").innerHTML = `<div class="warnbox">${esc(j.error)}</div>`; return; }
    box.insertAdjacentHTML("beforeend", `<div class="muted small">근거로 쓴 쪽: ${(j.meta.used || []).map(p => `<a href="#page=${encodeURIComponent(p)}">${esc(p.split("/").pop().replace(/\.md$/, ""))}</a>`).join(", ")} · 실제 비용 ${money(j.cost)}</div>`);
  };
  tick();
});

// ------------------------------------------------------------ gates
let LIMITS = {};
const line = r => `<span class="${r.status === "PASS" ? "p" : r.status === "FAIL" ? "f" : "m"}">${r.status.padEnd(7)}</span> ${esc(r.msg)}`;
async function loadGates() {
  LIMITS = await api("/api/limits");
  const names = Object.keys(LIMITS).sort();
  $("#limName").innerHTML = names.length ? names.map(n => `<option>${esc(n)}</option>`).join("") : `<option value="">(제약 쪽이 아직 없음)</option>`;
  runGates();
}
function runGates() {
  const n = $("#limName").value, v = parseFloat($("#limValue").value);
  $("#limOut").innerHTML = !n ? "문서를 정리하면 제약 쪽의 한계값이 여기 나옵니다."
    : Number.isNaN(v) ? esc(JSON.stringify(Object.fromEntries(Object.entries(LIMITS[n]).filter(([k]) => !k.startsWith("_"))), null, 1)) : line(check(n, v, LIMITS));
  const num = id => parseFloat($(id).value);
  const c = clockGate({hse: num("#hse"), m: num("#m"), n: num("#n"), p: num("#p"), q: num("#q"), ahb: num("#ahb"), apb1: num("#apb1"), apb2: num("#apb2"), usb: $("#usb").checked}, LIMITS);
  const d = c.derived, f = x => Math.round(x * 1000) / 1000;
  $("#clockOut").innerHTML = `derived MHz: vco_in=${f(d.vco_in)}, vco_out=${f(d.vco_out)}, sysclk=${f(d.sysclk)}, pll48ck=${f(d.pll48ck)}, hclk=${f(d.hclk)}, pclk1=${f(d.pclk1)}, pclk2=${f(d.pclk2)}\n\n` +
    c.results.map(line).join("\n") + `\n\nVERDICT: ${verdict(c.results)}`;
  const brrS = $("#brr").value.trim();
  const b = baudGate({pclk: num("#pclk"), baud: num("#baud"), over8: +$("#over8").value, brr: brrS ? parseInt(brrS, brrS.toLowerCase().startsWith("0x") ? 16 : 10) : null}, LIMITS);
  const bd = b.derived;
  $("#baudOut").innerHTML = (bd ? `fraction bits=${bd.fraction_bits} [${esc(bd.cite || "")}]\nUSARTDIV ideal=${bd.div.toFixed(4)}  mantissa=${bd.mant}  fraction=${bd.frac}  BRR=0x${bd.brr.toString(16).toUpperCase()}\nactual baud=${bd.actual.toFixed(1)}\n\n` : "") +
    b.results.map(line).join("\n") + `\n\nVERDICT: ${verdict(b.results)}`;
}
document.querySelectorAll("#tab-gate input, #tab-gate select").forEach(e => e.addEventListener("input", runGates));

// ------------------------------------------------------------ obsidian
async function openObsidian(rel, heading = "") {
  const r = await post("/api/obsidian", {path: rel, heading});
  if (r.needs_restart) toast("옵시디언이 이미 켜져 있어 이 보관함을 아직 모릅니다. 옵시디언을 한 번 껐다 켠 뒤 다시 눌러 주세요.", 7000);
  else if (!r.launched) location.href = r.uri;
  else toast("옵시디언에서 여는 중…");
}
async function loadObsidian() {
  const s = await status();
  $("#obsBox").innerHTML = `<h3>보관함 폴더</h3><p class="mono">${esc(s.vault)}</p>
    <p class="sub">${s.obsidian_registered ? "옵시디언에 보관함으로 등록되어 있습니다." : "아직 옵시디언에 등록되지 않았습니다. 아래 버튼을 누르면 등록하고 엽니다. (옵시디언에서 직접 '폴더를 보관함으로 열기'로 이 폴더를 골라도 됩니다.)"}</p>
    <button class="primary" id="obsOpen">옵시디언에서 wiki/index 열기 ↗</button>`;
  $("#obsOpen").onclick = () => openObsidian("wiki/index.md");
}

status().catch(() => {});
route();
