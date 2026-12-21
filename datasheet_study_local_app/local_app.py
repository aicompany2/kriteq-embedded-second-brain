"""Kriteq datasheet study: a local app that turns datasheet PDFs into an
Obsidian vault you can study from.

  python3 local_app.py --set-key                       # once: save your API key on this computer
  python3 local_app.py --vault ~/Documents/datasheet-study
  # then open http://127.0.0.1:8420

Runs only on this computer (binds 127.0.0.1). The API key is read here and
never reaches the browser. PDFs, page text and the wiki are written straight
into the vault folder, so Obsidian sees every page as it is written.
"""
import argparse
import hashlib
import json
import os
import pathlib
import re
import secrets
import shutil
import subprocess
import sys
import threading
import time
import uuid
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, quote, urlparse

import yaml

APP = pathlib.Path(__file__).resolve().parent
sys.path.insert(0, str(APP))
import claude_client as cc  # noqa: E402
import pdf_tools  # noqa: E402
from prompts import (ASK_SYSTEM, GUIDE_SCHEMA, GUIDE_SYSTEM, INGEST_SCHEMA, SYSTEM_PROMPT,  # noqa: E402
                     guide_user_message, ingest_user_message)

FOLDERS = ["sources", "devices", "peripherals", "registers", "constraints", "procedures", "errata", "synthesis"]
TYPE_KO = {"devices": "장치", "peripherals": "주변장치", "registers": "레지스터", "constraints": "제약",
           "procedures": "절차", "errata": "에라타", "synthesis": "종합", "sources": "원문 발췌"}
CHUNK_PAGES = 10
GUIDE_INPUT_CAP = 160000    # characters of wiki text sent to the study guide call
CHARS_PER_PAGE = 3200      # RM0090 average
CITE_RE = re.compile(r"\b([A-Z]{1,6}\d{2,6}[A-Z0-9-]*)\s+p\.\s?(\d{1,4})\b")
LOCK = threading.Lock()
TOKEN = secrets.token_urlsafe(24)   # blocks other web pages from driving this app

VAULT: pathlib.Path = None  # set in main()
CLIENT = None
KEY_SOURCE = "없음"
KEY_OK = (False, "확인 전")
JOBS = {}


# ---------------------------------------------------------------- files
def study_dir():
    d = VAULT / ".study"     # dot folder: Obsidian does not index it
    d.mkdir(parents=True, exist_ok=True)
    return d


def load_json(p, default):
    try:
        return json.loads(p.read_text(encoding="utf-8"))
    except (FileNotFoundError, json.JSONDecodeError):
        return default


def save_json(p, data):
    tmp = p.with_suffix(p.suffix + ".tmp")
    tmp.write_text(json.dumps(data, ensure_ascii=False, indent=1), encoding="utf-8")
    tmp.replace(p)


def append_jsonl(p, row):
    with open(p, "a", encoding="utf-8") as f:
        f.write(json.dumps(row, ensure_ascii=False) + "\n")


def read_jsonl(p):
    try:
        return [json.loads(l) for l in p.read_text(encoding="utf-8").splitlines() if l.strip()]
    except FileNotFoundError:
        return []


def prefs():
    return {"model": "claude-sonnet-5-5", "effort": "medium", "usd_krw": 1450, "monthly_budget_usd": 0,
            **load_json(study_dir() / "prefs.json", {})}


def spending():
    """Totals from .study/usage.jsonl (cost of every call, from the token counts the API returned)."""
    rows = read_jsonl(study_dir() / "usage.jsonl")
    now = time.localtime()
    today = time.strftime("%Y-%m-%d", now)
    month = time.strftime("%Y-%m", now)
    day = lambda r: time.strftime("%Y-%m-%d", time.localtime(r.get("at", 0)))  # noqa: E731
    out = {"total": 0.0, "today": 0.0, "month": 0.0, "ingest": 0.0, "ask": 0.0, "calls": len(rows)}
    for r in rows:
        c = r.get("cost", 0)
        out["total"] += c
        out[r.get("kind", "ingest")] = out.get(r.get("kind", "ingest"), 0) + c
        if day(r) == today:
            out["today"] += c
        if day(r).startswith(month):
            out["month"] += c
    pr = prefs()
    out["budget"] = pr["monthly_budget_usd"]
    out["over_budget"] = bool(pr["monthly_budget_usd"]) and out["month"] >= pr["monthly_budget_usd"]
    return out


def safe_child(base, rel):
    p = (base / rel).resolve()
    if base.resolve() not in p.parents:
        raise ValueError("path outside vault")
    return p


def split_front(text):
    m = re.match(r"^---\n(.*?)\n---\n?", text, re.S)
    if not m:
        return {}, text
    try:
        return yaml.safe_load(m.group(1)) or {}, text[m.end():]
    except yaml.YAMLError:
        return {}, text[m.end():]


def title_of(text, fallback=""):
    front, body = split_front(text)
    if front.get("title"):
        return str(front["title"])
    m = re.search(r"^#\s+(.+)$", body, re.M)
    return m.group(1).strip() if m else fallback


def raw_name(doc_id, page):
    return f"{doc_id} p{page:04d}"


def raw_path(doc_id, page):
    return VAULT / "raw" / doc_id / f"{raw_name(doc_id, page)}.md"


def log(line):
    p = VAULT / "wiki" / "log.md"
    p.parent.mkdir(parents=True, exist_ok=True)
    if not p.exists():
        p.write_text("# 작업 기록\n\n", encoding="utf-8")
    with open(p, "a", encoding="utf-8") as f:
        f.write(f"- {time.strftime('%Y-%m-%d %H:%M')} {line}\n")


def wiki_pages():
    out = []
    base = VAULT / "wiki"
    for f in FOLDERS:
        for p in sorted((base / f).glob("*.md")) if (base / f).exists() else []:
            text = p.read_text(encoding="utf-8")
            out.append({"path": f"{f}/{p.name}", "name": p.stem, "title": title_of(text, p.stem), "text": text,
                        "mtime": p.stat().st_mtime})
    return out


def write_index():
    pages = wiki_pages()
    docs = load_json(study_dir() / "docs.json", {})
    s = "# 위키 목차\n\n"
    if docs:
        s += "넣은 문서: " + ", ".join(f"{d['title']} ({k})" for k, d in docs.items()) + "\n\n"
    guides = sorted((VAULT / "wiki" / "study").glob("*.md")) if (VAULT / "wiki" / "study").exists() else []
    if guides:
        s += "## 공부 안내 (여기서 시작)\n\n" + "\n".join(f"- [[{g.stem}]]" for g in guides) + "\n\n"
    for f in FOLDERS:
        lst = [p for p in pages if p["path"].startswith(f + "/")]
        if lst:
            s += f"## {TYPE_KO[f]} ({f})\n\n" + "\n".join(f"- [[{p['name']}]] — {p['title']}" for p in lst) + "\n\n"
    (VAULT / "wiki" / "index.md").write_text(s, encoding="utf-8")


def ensure_vault():
    (VAULT / "wiki").mkdir(parents=True, exist_ok=True)
    (VAULT / "raw").mkdir(parents=True, exist_ok=True)
    study_dir()
    ob = VAULT / ".obsidian"
    if not ob.exists():
        ob.mkdir()
        (ob / "app.json").write_text(json.dumps({"showFrontmatter": True, "alwaysUpdateLinks": True}, indent=2))
        (ob / "graph.json").write_text(json.dumps({"colorGroups": [
            {"query": "path:wiki/registers", "color": {"a": 1, "rgb": 47035}},
            {"query": "path:wiki/constraints", "color": {"a": 1, "rgb": 15753984}},
            {"query": "path:wiki/procedures", "color": {"a": 1, "rgb": 3381555}},
            {"query": "path:wiki/errata", "color": {"a": 1, "rgb": 13121325}},
            {"query": "path:raw", "color": {"a": 1, "rgb": 11184810}}]}, indent=2))
    readme = VAULT / "README.md"
    if not readme.exists():
        readme.write_text("# 데이터시트 학습 보관함\n\n- wiki/ : Claude가 정리한 쪽 (설명은 한국어, 레지스터·필드·숫자는 원문)\n"
                          "- raw/  : 원문 쪽 텍스트. 위키의 출처 링크를 누르면 이 쪽이 열립니다.\n- wiki/index.md 에서 시작하세요.\n\n"
                          "원문 PDF와 거기서 나온 텍스트는 벤더 저작물입니다. 이 보관함을 공개 저장소에 올리지 마세요.\n", encoding="utf-8")
    if not (VAULT / "wiki" / "index.md").exists():
        write_index()


def link_citations(text):
    """'(RM0090 p.228)' -> '([[RM0090 p0228|RM0090 p.228]])' when that raw page exists, so Obsidian
    can open the source page. Only the body is touched (not frontmatter); inside a table row the pipe
    is written as \\| so the table keeps its columns in Obsidian."""
    m = re.match(r"^---\n.*?\n---\n?", text, re.S)
    head, body = (text[:m.end()], text[m.end():]) if m else ("", text)
    out = []
    for line in body.split("\n"):
        sep = "\\|" if line.lstrip().startswith("|") else "|"

        def rep(mm, line=line, sep=sep):
            d, p = mm.group(1), int(mm.group(2))
            before = line[max(0, mm.start() - 2):mm.start()]
            if before.endswith("[[") or before.endswith("|"):
                return mm.group(0)
            return f"[[{raw_name(d, p)}{sep}{d} p.{p}]]" if raw_path(d, p).exists() else mm.group(0)
        out.append(CITE_RE.sub(rep, line))
    return head + "\n".join(out)


def clean_path(p):
    path = str(p or "").replace("\\", "/").lstrip("/")
    path = re.sub(r"^wiki/", "", path).replace("..", ".")
    if not path.endswith(".md"):
        path += ".md"
    parts = path.split("/")
    if parts[0] not in FOLDERS or len(parts) < 2:
        return None
    name = re.sub(r'[<>:"|?*]', "_", "_".join(parts[1:]))
    return f"{parts[0]}/{name}"


def merge_page(path, content, rng):
    target = safe_child(VAULT / "wiki", path)
    target.parent.mkdir(parents=True, exist_ok=True)
    content = link_citations(content)
    if not target.exists():
        target.write_text(content, encoding="utf-8")
        return "new"
    old = target.read_text(encoding="utf-8")
    add = re.sub(r"^#\s+.*\n+", "", split_front(content)[1]).strip()
    if not add or add[:200] in old:
        return "same"
    target.write_text(f"{old.rstrip()}\n\n## 추가 내용 (p.{rng[0]}–{rng[1]})\n\n{add}\n", encoding="utf-8")
    return "merged"


# ---------------------------------------------------------------- jobs
def new_job(kind, meta):
    jid = uuid.uuid4().hex[:10]
    JOBS[jid] = {"id": jid, "kind": kind, "status": "running", "lines": [], "text": "", "cost": 0.0, "live_cost": 0.0, "meta": meta,
                 "started": time.time(), "stop": False}
    return JOBS[jid]


def estimate(model, pages, effort):
    p = cc.MODELS[model]
    chunks = max(1, -(-pages // CHUNK_PAGES))
    inp = pages * CHARS_PER_PAGE / 3.2 + chunks * 4500
    out = pages * 1400 * (1 + {"low": 0.15, "medium": 0.4, "high": 0.9}.get(effort, 0.4))   # calibrated 12-21 on a real run
    inp += min(pages * 1400, GUIDE_INPUT_CAP / 3.2) + 1500     # the study guide call at the end
    out += 3500
    mid = (inp * p["input"] + out * p["output"]) / 1e6
    return {"mid": mid, "lo": mid * 0.5, "hi": mid * 2}


def run_ingest(job, pdf, doc_id, title, ranges):
    pr = prefs()
    model, effort = pr["model"], pr["effort"]
    chunks = []
    for r in ranges:
        for a in range(r["start"], r["end"] + 1, CHUNK_PAGES):
            chunks.append({"title": r["title"], "start": a, "end": min(r["end"], a + CHUNK_PAGES - 1)})
    job["meta"]["chunks"] = len(chunks) + 1   # + the study guide at the end
    docs_p = study_dir() / "docs.json"
    try:
        for ch in chunks:
            written = set()
            line = {"text": f"p.{ch['start']}–{ch['end']}  {ch['title'][:50]}  원문 읽는 중", "done": False}
            job["lines"].append(line)
            pages = pdf_tools.extract_pages(str(pdf), ch["start"], ch["end"])
            raw_text = ""
            for p, t in pages:
                rp = raw_path(doc_id, p)
                rp.parent.mkdir(parents=True, exist_ok=True)
                rp.write_text(f"---\ndoc: {doc_id}\npage: {p}\n---\n# {doc_id} p.{p} (원문)\n\n```text\n{t}\n```\n", encoding="utf-8")
                raw_text += f"<!-- page {p} -->\n{t}\n\n"
            existing = [{"path": x["path"], "title": x["title"]} for x in wiki_pages()]
            line["text"] = f"p.{ch['start']}–{ch['end']}  {ch['title'][:50]}  Claude가 정리하는 중"
            count = {"n": 0}

            p_in = cc.MODELS[model]["input"]
            p_out = cc.MODELS[model]["output"]
            in_tok = (len(SYSTEM_PROMPT) + len(raw_text)) / 3.2
            base_cost = job["cost"]

            def on_text(t, line=line, ch=ch, count=count):
                count["n"] += len(t)
                live = (in_tok * p_in + count["n"] / 2.5 * p_out) / 1e6
                job["live_cost"] = base_cost + live
                line["text"] = f"p.{ch['start']}–{ch['end']}  {ch['title'][:50]}  쓰는 중 {count['n']:,}자 · 이 묶음 약 ${live:.3f}"

            text, msg, cost = cc.run(CLIENT, model, SYSTEM_PROMPT,
                                     ingest_user_message(doc_id, title, ch["title"], ch["start"], ch["end"], raw_text, existing,
                                                         max(3, round((ch["end"] - ch["start"] + 1) * 0.8))),
                                     schema=INGEST_SCHEMA, effort=effort, on_text=on_text, should_stop=lambda: job["stop"])
            job["cost"] += cost
            job["live_cost"] = job["cost"]
            append_jsonl(study_dir() / "usage.jsonl", {"at": time.time(), "kind": "ingest", "model": model, "cost": cost,
                                                       "usage": cc.usage_dict(msg.usage), "doc": doc_id, "range": [ch["start"], ch["end"]]})
            try:
                out = json.loads(text)
            except json.JSONDecodeError:
                raise RuntimeError(f"p.{ch['start']}–{ch['end']} 결과를 읽지 못했습니다" + (" (응답이 너무 길어 잘림)" if msg.stop_reason == "max_tokens" else ""))
            n_new = n_merge = 0
            with LOCK:
                for pg in out.get("pages", []):
                    path = clean_path(pg.get("path"))
                    if not path or not pg.get("content"):
                        continue
                    r = merge_page(path, pg["content"], [ch["start"], ch["end"]])
                    written.add(path)
                    n_new += r == "new"
                    n_merge += r == "merged"
                quiz_p = study_dir() / "quiz.json"
                quiz = load_json(quiz_p, {})
                n_q = 0
                for q in out.get("quiz", []):
                    ch_ = q.get("choices") or []
                    if len(ch_) < 2 or not (0 <= q.get("answer_index", -1) < len(ch_)):
                        continue
                    qid = hashlib.sha1((q["question"] + "|" + "|".join(ch_)).encode()).hexdigest()[:16]
                    if qid not in quiz:
                        quiz[qid] = {**q, "id": qid, "doc": doc_id, "range": [ch["start"], ch["end"]], "created": time.time()}
                        n_q += 1
                save_json(quiz_p, quiz)
                docs = load_json(docs_p, {})
                d = docs.setdefault(doc_id, {"title": title, "file": pdf.name, "ingested": []})
                d["ingested"].append([ch["start"], ch["end"]])
                d["pages"] = sorted(set(d.get("pages", [])) | written)
                save_json(docs_p, docs)
                write_index()
                log(f"정리 {doc_id} p.{ch['start']}–{ch['end']} → 새 쪽 {n_new}, 보탬 {n_merge}, 문제 {n_q}, ${cost:.3f} ({cc.MODELS[model]['label']})")
            job["meta"]["new"] = job["meta"].get("new", 0) + n_new
            job["meta"]["merged"] = job["meta"].get("merged", 0) + n_merge
            job["meta"]["quiz"] = job["meta"].get("quiz", 0) + n_q
            line["text"] = (f"p.{ch['start']}–{ch['end']}  완료 · 새 쪽 {n_new} · 보탬 {n_merge} · 문제 {n_q} · ${cost:.3f}"
                            + (f"  — {out.get('summary_ko', '')[:90]}" if out.get("summary_ko") else ""))
            line["done"] = True
        line = {"text": "공부 안내 만드는 중 (꼭 알 것 · 공부 순서 · 자주 틀리는 것)", "done": False}
        job["lines"].append(line)
        g, cost = build_guide(doc_id, job=job, line=line)
        job["meta"]["guide"] = doc_id
        line["text"] = f"공부 안내 완료 · 꼭 알 것 {len(g['must_know'])} · 공부 순서 {len(g['steps'])}단계 · ${cost:.3f}"
        line["done"] = True
        job["status"] = "done"
    except InterruptedError:
        job["status"] = "stopped"
        job["error"] = "멈췄습니다. 끝난 묶음까지는 보관함에 저장되었습니다."
    except Exception as e:  # noqa: BLE001
        job["status"] = "error"
        job["error"] = cc.describe_error(e)


# ---------------------------------------------------------------- study guide
HEAD_RE = re.compile(r"^(#{2,6})\s+(.+?)\s*#*\s*$", re.M)


def headings(text):
    body = split_front(text)[1]
    body = re.sub(r"```.*?```", "", body, flags=re.S)
    return [m.group(2).strip() for m in HEAD_RE.finditer(body)]


def doc_pages(doc_id):
    d = load_json(study_dir() / "docs.json", {}).get(doc_id, {})
    known = set(d.get("pages", []))
    return [p for p in wiki_pages() if p["path"] in known or (not known and doc_id in p["text"])]


def guide_input(doc_id):
    pages = doc_pages(doc_id)
    if not pages:
        raise RuntimeError("이 문서로 정리된 쪽이 아직 없습니다.")
    order = {f: i for i, f in enumerate(["peripherals", "devices", "procedures", "constraints", "registers", "errata", "synthesis", "sources"])}
    pages.sort(key=lambda p: order.get(p["path"].split("/")[0], 9))
    per = max(1500, GUIDE_INPUT_CAP // max(1, len(pages)))
    return [{"name": p["name"], "title": p["title"], "headings": headings(p["text"]),
             "body": re.sub(r"\n{3,}", "\n\n", split_front(p["text"])[1])[:per]} for p in pages]


def guide_estimate(doc_id):
    pr = prefs()
    p = cc.MODELS[pr["model"]]
    docs = load_json(study_dir() / "docs.json", {})
    msg = guide_user_message(doc_id, docs.get(doc_id, {}).get("title", doc_id), guide_input(doc_id))
    inp = (len(GUIDE_SYSTEM) + len(msg)) / 3.2
    mid = (inp * p["input"] + 3500 * p["output"]) / 1e6
    return {"mid": mid, "lo": mid * 0.6, "hi": mid * 2, "label": p["label"]}


def obs_link(page, heading, label=None):
    target = page + (f"#{heading}" if heading else "")
    return f"[[{target}|{label or (page + (' › ' + heading if heading else ''))}]]"


def guide_markdown(doc_id, title, g):
    L = [f"---\ntitle: {doc_id} 공부 안내\ntype: study\ndoc: {doc_id}\n---", f"# {doc_id} 공부 안내", "",
         f"> {g['one_line']}", "", g["overview"], "", "## 꼭 알 것", ""]
    for i, m in enumerate(g["must_know"], 1):
        L.append(f"{i}. {m['text']} → {obs_link(m['page'], m['heading'])}" if m["page"] else f"{i}. {m['text']}")
    L += ["", "## 공부 순서", ""]
    for i, st in enumerate(g["steps"], 1):
        L += [f"### {i}단계. {st['title']}", "", st["explain"], ""]
        if st["links"]:
            L += ["보러 가기: " + " · ".join(obs_link(l["page"], l["heading"]) for l in st["links"]), ""]
    L += ["## 자주 틀리는 것", ""]
    for m in g["pitfalls"]:
        L.append(f"- {m['text']}" + (f" → {obs_link(m['page'], m['heading'])}" if m["page"] else ""))
    if g["glossary"]:
        L += ["", "## 용어", "", "| 용어 | 뜻 |", "|---|---|"] + [f"| {x['term']} | {x['meaning']} |" for x in g["glossary"]]
    L += ["", f"원문 문서: {title}", ""]
    return link_citations("\n".join(L))


def build_guide(doc_id, job=None, line=None):
    pr = prefs()
    model = pr["model"]
    docs = load_json(study_dir() / "docs.json", {})
    title = docs.get(doc_id, {}).get("title", doc_id)
    pages = guide_input(doc_id)
    msg = guide_user_message(doc_id, title, pages)
    p_in, p_out = cc.MODELS[model]["input"], cc.MODELS[model]["output"]
    in_tok = (len(GUIDE_SYSTEM) + len(msg)) / 3.2
    base = job["cost"] if job else 0.0
    n = {"c": 0}

    def on_text(t):
        n["c"] += len(t)
        if job:
            job["live_cost"] = base + (in_tok * p_in + n["c"] / 2.5 * p_out) / 1e6
        if line:
            line["text"] = f"공부 안내 쓰는 중 {n['c']:,}자"

    text, m, cost = cc.run(CLIENT, model, GUIDE_SYSTEM, msg, schema=GUIDE_SCHEMA, effort="low", on_text=on_text,
                           should_stop=(lambda: job["stop"]) if job else None)
    append_jsonl(study_dir() / "usage.jsonl", {"at": time.time(), "kind": "guide", "model": model, "cost": cost,
                                               "usage": cc.usage_dict(m.usage), "doc": doc_id})
    if job:
        job["cost"] += cost
        job["live_cost"] = job["cost"]
    g = json.loads(text)
    # keep only links that really exist: page names from the input, headings exactly as written
    heads = {p["name"]: p["headings"] for p in pages}
    paths = {p["name"]: p["path"] for p in wiki_pages()}

    def fix(x):
        if x.get("page") not in heads:
            x["page"], x["heading"] = "", ""
        elif x.get("heading") not in heads[x["page"]]:
            x["heading"] = ""
        x["path"] = paths.get(x["page"], "")
        return x
    g["must_know"] = [fix(x) for x in g.get("must_know", [])]
    g["pitfalls"] = [fix(x) for x in g.get("pitfalls", [])]
    for st in g.get("steps", []):
        st["links"] = [fix(l) for l in st.get("links", []) if l.get("page") in heads]
    g.update({"doc": doc_id, "title": title, "made": time.time(), "model": model, "cost": cost,
              "pages": len(pages), "done": load_json(study_dir() / "guides" / f"{doc_id}.json", {}).get("done", [])})
    with LOCK:
        gd = study_dir() / "guides"
        gd.mkdir(exist_ok=True)
        save_json(gd / f"{doc_id}.json", g)
        md_p = VAULT / "wiki" / "study" / f"{doc_id} 공부 안내.md"
        md_p.parent.mkdir(parents=True, exist_ok=True)
        md_p.write_text(guide_markdown(doc_id, title, g), encoding="utf-8")
        write_index()
        log(f"공부 안내 {doc_id} → 꼭 알 것 {len(g['must_know'])}, {len(g['steps'])}단계, ${cost:.3f}")
    return g, cost


def run_guide(job, doc_id):
    try:
        line = {"text": "공부 안내 만드는 중", "done": False}
        job["lines"].append(line)
        g, cost = build_guide(doc_id, job=job, line=line)
        line["text"] = f"공부 안내 완료 · ${cost:.3f}"
        line["done"] = True
        job["status"] = "done"
    except InterruptedError:
        job["status"] = "stopped"
        job["error"] = "멈췄습니다."
    except Exception as e:  # noqa: BLE001
        job["status"] = "error"
        job["error"] = cc.describe_error(e)


def score_text(text, terms):
    t = text.lower()
    return sum((3 if len(w) > 3 else 1) for w in terms if w in t)


def ask_context(q):
    pages = wiki_pages()
    if not pages:
        raise RuntimeError("아직 위키가 비어 있습니다. 문서를 먼저 넣어 주세요.")
    terms = list({w for w in re.split(r"[^a-z0-9_가-힣.]+", q.lower()) if len(w) >= 2})
    top = sorted(pages, key=lambda p: -score_text(p["path"] + " " + p["text"], terms))[:6]
    raws = []
    for f in (VAULT / "raw").glob("*/*.md"):
        t = f.read_text(encoding="utf-8")
        s = score_text(t, [w for w in terms if re.search(r"[a-z0-9]", w)])
        if s:
            raws.append((s, f.stem, t))
    raws = sorted(raws, key=lambda x: -x[0])[:4]
    ctx = "\n\n".join(f'<wiki_page path="{p["path"]}">\n{p["text"][:7000]}\n</wiki_page>' for p in top)
    ctx += "\n\n" + "\n\n".join(f'<source_page name="{n}">\n{t[:5000]}\n</source_page>' for _, n, t in raws)
    return ctx, [p["path"] for p in top]


def ask_estimate(q):
    pr = prefs()
    p = cc.MODELS[pr["model"]]
    ctx, used = ask_context(q)
    inp = (len(ASK_SYSTEM) + len(ctx) + len(q)) / 3.2
    out = 1200   # a typical answer at low effort, calibrated 12-21 on a real run
    mid = (inp * p["input"] + out * p["output"]) / 1e6
    return {"mid": mid, "lo": mid * 0.6, "hi": mid * 2.5, "input_tokens": round(inp), "label": p["label"], "pages": len(used)}


def run_ask(job, q):
    pr = prefs()
    try:
        ctx, used = ask_context(q)
        job["meta"]["used"] = used
        p_in, p_out = cc.MODELS[pr["model"]]["input"], cc.MODELS[pr["model"]]["output"]
        in_tok = (len(ASK_SYSTEM) + len(ctx)) / 3.2

        def on_text(t):
            job["text"] += t
            job["live_cost"] = (in_tok * p_in + len(job["text"]) / 2.5 * p_out) / 1e6

        text, msg, cost = cc.run(CLIENT, pr["model"], ASK_SYSTEM, f"{ctx}\n\n<question>{q}</question>", effort="low", on_text=on_text)
        job["text"] = text
        job["cost"] = cost
        job["live_cost"] = cost
        append_jsonl(study_dir() / "usage.jsonl", {"at": time.time(), "kind": "ask", "model": pr["model"], "cost": cost, "usage": cc.usage_dict(msg.usage)})
        with LOCK:
            log(f'질문 "{q[:40]}" ${cost:.3f}')
        job["status"] = "done"
    except Exception as e:  # noqa: BLE001
        job["status"] = "error"
        job["error"] = cc.describe_error(e)


# ---------------------------------------------------------------- limits and quiz
def all_limits():
    limits = {}
    for p in wiki_pages():
        if not p["path"].startswith("constraints/"):
            continue
        front, _ = split_front(p["text"])
        for l in front.get("limits") or []:
            if isinstance(l, dict) and l.get("name") and l["name"] not in limits:
                limits[l["name"]] = {**l, "_page": p["path"]}
    return limits


# ---------------------------------------------------------------- obsidian
def obsidian_config_path():
    for p in (pathlib.Path.home() / ".config" / "obsidian" / "obsidian.json",
              pathlib.Path.home() / "Library" / "Application Support" / "obsidian" / "obsidian.json",
              pathlib.Path(os.environ.get("APPDATA", "/nonexistent")) / "obsidian" / "obsidian.json"):
        if p.exists():
            return p
    return None


def vault_registered_at():
    cfg = obsidian_config_path()
    if not cfg:
        return None
    for v in load_json(cfg, {}).get("vaults", {}).values():
        if pathlib.Path(v.get("path", "")).resolve() == VAULT.resolve():
            return (v.get("ts") or 0) / 1000
    return None


def register_obsidian_vault():
    cfg = obsidian_config_path()
    if not cfg or vault_registered_at() is not None:
        return False
    data = load_json(cfg, {})
    data.setdefault("vaults", {})[uuid.uuid4().hex[:16]] = {"path": str(VAULT.resolve()), "ts": int(time.time() * 1000)}
    save_json(cfg, data)
    return True


def obsidian_launcher():
    if os.environ.get("OBSIDIAN_BIN"):
        return [os.environ["OBSIDIAN_BIN"]]
    if shutil.which("obsidian"):
        return ["obsidian"]
    for d in (pathlib.Path.home() / "Applications", pathlib.Path.home() / "Downloads", pathlib.Path("/opt")):
        hits = sorted(d.glob("Obsidian*.AppImage")) if d.exists() else []
        if hits:
            return [str(hits[-1]), "--no-sandbox"]
    if shutil.which("flatpak") and subprocess.run(["flatpak", "info", "md.obsidian.Obsidian"], capture_output=True).returncode == 0:
        return ["flatpak", "run", "md.obsidian.Obsidian"]
    for opener in ("xdg-open", "open"):
        if shutil.which(opener):
            return [opener]
    if os.name == "nt":
        return ["cmd", "/c", "start", ""]
    return None


def obsidian_running_since():
    proc = pathlib.Path("/proc")
    if not proc.exists():
        return None
    try:
        btime = next(int(l.split()[1]) for l in open("/proc/stat") if l.startswith("btime"))
        hz = os.sysconf("SC_CLK_TCK")
    except (OSError, StopIteration, ValueError):
        return None
    times = []
    for d in proc.iterdir():
        if not d.name.isdigit():
            continue
        try:
            cmd = (d / "cmdline").read_bytes().replace(b"\0", b" ").split()
            exe = cmd[0].decode(errors="ignore").lower()
            if exe.endswith("/obsidian") and not any(a.startswith(b"--type=") for a in cmd):
                st = (d / "stat").read_text().rsplit(")", 1)[1].split()
                times.append(btime + int(st[19]) / hz)
        except (OSError, IndexError):
            continue
    return min(times) if times else None


def open_in_obsidian(rel, heading=""):
    target = (VAULT / rel).resolve() if rel else VAULT.resolve()
    if VAULT.resolve() not in target.parents and target != VAULT.resolve():
        raise ValueError("path outside vault")
    first = register_obsidian_vault()
    if heading and rel:
        # file=<vault-relative path without .md>#<heading>: Obsidian opens the note and scrolls to that heading
        file = str(target.relative_to(VAULT.resolve())).removesuffix(".md")
        uri = "obsidian://open?vault=" + quote(VAULT.name, safe="") + "&file=" + quote(file + "#" + heading, safe="")
    else:
        uri = "obsidian://open?path=" + quote(str(target), safe="")
    since, reg = obsidian_running_since(), vault_registered_at()
    if since and reg and reg > since:
        return {"uri": uri, "launched": False, "needs_restart": True, "registered_now": first}
    launcher = obsidian_launcher()
    if launcher:
        subprocess.Popen(launcher + [uri], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, stdin=subprocess.DEVNULL, start_new_session=True)
    return {"uri": uri, "launched": bool(launcher), "needs_restart": False, "registered_now": first}


# ---------------------------------------------------------------- http
class Handler(BaseHTTPRequestHandler):
    server_version = "KriteqDatasheetStudy/1.0"

    def log_message(self, *a):
        pass

    def send(self, code, body, ctype="application/json; charset=utf-8"):
        data = body if isinstance(body, bytes) else json.dumps(body, ensure_ascii=False).encode()
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(data)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        if ctype.startswith("text/html"):
            self.send_header("Content-Security-Policy", "default-src 'self'; style-src 'self' 'unsafe-inline'; img-src 'self' data:; object-src 'none'; base-uri 'none'")
        self.end_headers()
        self.wfile.write(data)

    def host_ok(self):
        host = (self.headers.get("Host") or "").split(":")[0]
        return host in ("127.0.0.1", "localhost")    # blocks DNS rebinding

    def body(self):
        n = int(self.headers.get("Content-Length", 0))
        return self.rfile.read(n) if n else b""

    def do_GET(self):
        if not self.host_ok():
            return self.send(403, {"error": "forbidden"})
        u = urlparse(self.path)
        q = {k: v[0] for k, v in parse_qs(u.query).items()}
        try:
            if u.path in ("/", "/index.html"):
                html = (APP / "static" / "index.html").read_text(encoding="utf-8").replace("__TOKEN__", TOKEN)
                return self.send(200, html.encode(), "text/html; charset=utf-8")
            if u.path.startswith("/static/"):
                return self.static(u.path[len("/static/"):])
            if not u.path.startswith("/api/"):
                return self.send(404, {"error": "not found"})
            if self.headers.get("X-Study-Token") != TOKEN:
                return self.send(403, {"error": "token"})
            return self.api_get(u.path, q)
        except Exception as e:  # noqa: BLE001
            return self.send(500, {"error": str(e)})

    def api_get(self, path, q):
        if path == "/api/status":
            pages = wiki_pages()
            usage = read_jsonl(study_dir() / "usage.jsonl")
            quiz = load_json(study_dir() / "quiz.json", {})
            prog = load_json(study_dir() / "progress.json", {})
            logp = VAULT / "wiki" / "log.md"
            return self.send(200, {
                "vault": str(VAULT), "key_source": KEY_SOURCE, "key_ok": KEY_OK[0], "key_msg": KEY_OK[1],
                "key_file": str(cc.KEY_FILE), "prefs": prefs(),
                "models": {k: {kk: v[kk] for kk in ("label", "input", "output")} for k, v in cc.MODELS.items()},
                "counts": {f: sum(p["path"].startswith(f + "/") for p in pages) for f in FOLDERS}, "pages": len(pages),
                "spent": sum(u.get("cost", 0) for u in usage), "spending": spending(), "quiz_total": len(quiz),
                "quiz_seen": len(prog), "quiz_right": sum(1 for v in prog.values() if v.get("last")),
                "log": logp.read_text(encoding="utf-8").splitlines()[-12:] if logp.exists() else [],
                "obsidian_registered": vault_registered_at() is not None,
                "docs": load_json(study_dir() / "docs.json", {}),
                "pdfs": sorted(p.name for p in (study_dir() / "pdfs").glob("*.pdf")) if (study_dir() / "pdfs").exists() else [],
            })
        if path == "/api/pages":
            return self.send(200, [{"path": p["path"], "name": p["name"], "title": p["title"]} for p in wiki_pages()])
        if path == "/api/page":
            p = safe_child(VAULT / "wiki", q["path"])
            text = p.read_text(encoding="utf-8")
            name = p.stem
            back = [x["path"] for x in wiki_pages() if x["path"] != q["path"] and f"[[{name}" in x["text"]]
            return self.send(200, {"path": q["path"], "text": text, "backlinks": back})
        if path == "/api/search":
            terms = q.get("q", "").lower().split()
            return self.send(200, [{"path": p["path"], "name": p["name"], "title": p["title"]} for p in wiki_pages()
                                   if all(t in (p["path"] + " " + p["text"]).lower() for t in terms)])
        if path == "/api/raw":
            f = raw_path(q["doc"], int(q["page"]))
            if not f.exists():
                return self.send(200, {"text": None})
            body = f.read_text(encoding="utf-8")
            m = re.search(r"```text\n(.*)\n```", body, re.S)
            return self.send(200, {"text": m.group(1) if m else body})
        if path == "/api/outline":
            pdf = safe_child(study_dir() / "pdfs", q["file"])
            o = pdf_tools.outline(str(pdf))
            o["doc_id"] = pdf_tools.doc_id_from(pdf.name)
            o["file"] = pdf.name
            o["done"] = load_json(study_dir() / "docs.json", {}).get(o["doc_id"], {}).get("ingested", [])
            return self.send(200, o)
        if path == "/api/estimate":
            pr = prefs()
            return self.send(200, {**estimate(pr["model"], int(q.get("pages", 0)), pr["effort"]), "label": cc.MODELS[pr["model"]]["label"], "effort": pr["effort"]})
        if path == "/api/ask-estimate":
            try:
                return self.send(200, ask_estimate(q.get("q", "")))
            except RuntimeError as e:
                return self.send(200, {"error": str(e)})
        if path == "/api/job":
            j = JOBS.get(q["id"])
            return self.send(200, {k: v for k, v in j.items() if k != "stop"} if j else {"error": "no job"})
        if path == "/api/guides":
            gd = study_dir() / "guides"
            docs = load_json(study_dir() / "docs.json", {})
            out = []
            for k, d in docs.items():
                g = load_json(gd / f"{k}.json", None)
                out.append({"doc": k, "title": d.get("title", k), "has_guide": bool(g), "one_line": (g or {}).get("one_line", ""),
                            "steps": len((g or {}).get("steps", [])), "done": len((g or {}).get("done", [])),
                            "ingested": d.get("ingested", [])})
            return self.send(200, out)
        if path == "/api/guide":
            g = load_json(study_dir() / "guides" / f"{q['doc']}.json", None)
            if g:
                quiz = [x for x in load_json(study_dir() / "quiz.json", {}).values() if x.get("doc") == q["doc"]]
                prog = load_json(study_dir() / "progress.json", {})
                g["quiz_total"] = len(quiz)
                g["quiz_right"] = sum(1 for x in quiz if (prog.get(x["id"]) or {}).get("last"))
            return self.send(200, g or {"error": "none"})
        if path == "/api/guide-estimate":
            try:
                return self.send(200, guide_estimate(q["doc"]))
            except RuntimeError as e:
                return self.send(200, {"error": str(e)})
        if path == "/api/limits":
            return self.send(200, all_limits())
        if path == "/api/quiz":
            return self.send(200, self.quiz_set(q.get("doc", ""), q.get("wrong") == "1"))
        return self.send(404, {"error": "not found"})

    def quiz_set(self, doc, only_wrong):
        import random
        quiz = list(load_json(study_dir() / "quiz.json", {}).values())
        if doc:
            quiz = [x for x in quiz if x.get("doc") == doc]
        else:
            quiz += limit_questions(all_limits())
        prog = load_json(study_dir() / "progress.json", {})
        for x in quiz:
            x["progress"] = prog.get(x["id"])
        if only_wrong:
            quiz = [x for x in quiz if x["progress"] and not x["progress"].get("last")]
        rank = lambda x: 0 if not x["progress"] else (1 if not x["progress"].get("last") else 2)  # noqa: E731
        random.shuffle(quiz)
        quiz.sort(key=rank)
        return quiz[:10]

    def do_POST(self):
        if not self.host_ok() or self.headers.get("X-Study-Token") != TOKEN:
            return self.send(403, {"error": "forbidden"})
        global CLIENT, KEY_SOURCE, KEY_OK
        u = urlparse(self.path)
        try:
            if u.path == "/api/upload":
                name = re.sub(r"[^A-Za-z0-9._-]+", "_", os.path.basename(self.headers.get("X-Filename", "document.pdf")))
                if not name.lower().endswith(".pdf"):
                    name += ".pdf"
                data = self.body()
                if not data.startswith(b"%PDF"):
                    return self.send(400, {"error": "PDF 파일이 아닙니다."})
                d = study_dir() / "pdfs"
                d.mkdir(exist_ok=True)
                (d / name).write_bytes(data)
                return self.send(200, {"file": name})
            data = json.loads(self.body() or b"{}")
            if u.path == "/api/prefs":
                pr = prefs()
                if data.get("model") in cc.MODELS:
                    pr["model"] = data["model"]
                if data.get("effort") in ("low", "medium", "high"):
                    pr["effort"] = data["effort"]
                for k in ("usd_krw", "monthly_budget_usd"):
                    if k in data:
                        try:
                            pr[k] = max(0.0, float(data[k]))
                        except (TypeError, ValueError):
                            pass
                save_json(study_dir() / "prefs.json", pr)
                return self.send(200, pr)
            if u.path == "/api/recheck-key":
                CLIENT, KEY_SOURCE = cc.make_client()
                KEY_OK = cc.check(CLIENT)
                return self.send(200, {"key_source": KEY_SOURCE, "key_ok": KEY_OK[0], "key_msg": KEY_OK[1]})
            if u.path == "/api/ingest":
                if not KEY_OK[0]:
                    return self.send(400, {"error": "API 키가 확인되지 않았습니다. " + KEY_OK[1]})
                if spending()["over_budget"] and not data.get("over_budget_ok"):
                    return self.send(402, {"error": f"이번 달 예산 ${prefs()['monthly_budget_usd']:.2f}을 다 썼습니다. 설정에서 예산을 올리거나, 이번만 계속하려면 다시 눌러 확인해 주세요.", "over_budget": True})
                if any(j["status"] == "running" and j["kind"] == "ingest" for j in JOBS.values()):
                    return self.send(409, {"error": "이미 정리 작업이 돌고 있습니다."})
                pdf = safe_child(study_dir() / "pdfs", data["file"])
                doc_id = re.sub(r"[^A-Z0-9-]", "", str(data.get("doc_id", "DOC")).upper()) or "DOC"
                ranges = [{"title": str(r["title"])[:120], "start": int(r["start"]), "end": int(r["end"])} for r in data["ranges"]]
                job = new_job("ingest", {"doc": doc_id, "pages": sum(r["end"] - r["start"] + 1 for r in ranges)})
                threading.Thread(target=run_ingest, args=(job, pdf, doc_id, data.get("title") or doc_id, ranges), daemon=True).start()
                return self.send(200, {"job": job["id"]})
            if u.path == "/api/guide":
                if not KEY_OK[0]:
                    return self.send(400, {"error": "API 키가 확인되지 않았습니다. " + KEY_OK[1]})
                if spending()["over_budget"] and not data.get("over_budget_ok"):
                    return self.send(402, {"error": f"이번 달 예산 ${prefs()['monthly_budget_usd']:.2f}을 다 썼습니다. 설정에서 예산을 올리거나, 이번만 계속하려면 다시 눌러 확인해 주세요.", "over_budget": True})
                doc_id = re.sub(r"[^A-Z0-9-]", "", str(data.get("doc", "")).upper())
                job = new_job("guide", {"doc": doc_id})
                threading.Thread(target=run_guide, args=(job, doc_id), daemon=True).start()
                return self.send(200, {"job": job["id"]})
            if u.path == "/api/guide/check":
                doc_id = re.sub(r"[^A-Z0-9-]", "", str(data.get("doc", "")).upper())
                with LOCK:
                    gp = study_dir() / "guides" / f"{doc_id}.json"
                    g = load_json(gp, None)
                    if not g:
                        return self.send(404, {"error": "no guide"})
                    done = set(g.get("done", []))
                    (done.add if data.get("done") else done.discard)(int(data["step"]))
                    g["done"] = sorted(done)
                    save_json(gp, g)
                return self.send(200, {"done": g["done"]})
            if u.path == "/api/stop":
                if data.get("id") in JOBS:
                    JOBS[data["id"]]["stop"] = True
                return self.send(200, {"ok": True})
            if u.path == "/api/ask":
                if not KEY_OK[0]:
                    return self.send(400, {"error": "API 키가 확인되지 않았습니다. " + KEY_OK[1]})
                if spending()["over_budget"] and not data.get("over_budget_ok"):
                    return self.send(402, {"error": f"이번 달 예산 ${prefs()['monthly_budget_usd']:.2f}을 다 썼습니다. 설정에서 예산을 올리거나, 이번만 계속하려면 다시 눌러 확인해 주세요.", "over_budget": True})
                job = new_job("ask", {"q": data["q"]})
                threading.Thread(target=run_ask, args=(job, data["q"]), daemon=True).start()
                return self.send(200, {"job": job["id"]})
            if u.path == "/api/quiz/answer":
                with LOCK:
                    p = study_dir() / "progress.json"
                    prog = load_json(p, {})
                    e = prog.setdefault(data["id"], {"seen": 0, "right": 0})
                    e["seen"] += 1
                    e["right"] += 1 if data["ok"] else 0
                    e["last"] = bool(data["ok"])
                    e["at"] = time.time()
                    save_json(p, prog)
                return self.send(200, e)
            if u.path == "/api/obsidian":
                return self.send(200, open_in_obsidian(data.get("path", ""), str(data.get("heading", ""))))
            return self.send(404, {"error": "not found"})
        except Exception as e:  # noqa: BLE001
            return self.send(500, {"error": str(e)})

    def static(self, rel):
        f = safe_child(APP / "static", rel)
        if not f.is_file():
            return self.send(404, {"error": "not found"})
        ctype = {".js": "text/javascript", ".mjs": "text/javascript", ".css": "text/css", ".svg": "image/svg+xml"}.get(f.suffix, "application/octet-stream")
        return self.send(200, f.read_bytes(), ctype + "; charset=utf-8")


def limit_questions(limits):
    import random
    out = []
    for name, l in limits.items():
        page = l["_page"].split("/")[-1][:-3]
        for side in ("max", "min"):
            v = l.get(side)
            if not isinstance(v, (int, float)) or isinstance(v, bool):
                continue
            wrong = {round(x, 3) for x in (v * 2, v / 2, v + (1 if float(v).is_integer() else 0.5), 1 if v == 0 else v * 1.5)} - {v}
            choices = [v] + list(wrong)[:3]
            random.shuffle(choices)
            choices = [f"{c:g}" for c in choices]
            out.append({"id": f"lim:{name}:{side}", "kind": "limit",
                        "question": f"{name}의 {'최댓값(max)' if side == 'max' else '최솟값(min)'}은?" + (f" ({', '.join(map(str, l.get('applies_to') or []))})" if l.get("applies_to") else ""),
                        "choices": choices, "answer_index": choices.index(f"{v:g}"),
                        "explanation": f"제약 쪽 [[{page}]]에 적힌 값입니다.", "cite": l.get("cite", ""), "page_link": page})
        if isinstance(l.get("allowed"), list) and len(l["allowed"]) >= 2:
            real = [str(x) for x in l["allowed"]][:3]
            try:
                fake = str(max(float(x) for x in l["allowed"]) + 1).removesuffix(".0")
            except (TypeError, ValueError):
                continue
            choices = real + [fake]
            random.shuffle(choices)
            out.append({"id": f"lim:{name}:allowed", "kind": "limit", "question": f"{name}에 쓸 수 없는 값은?", "choices": choices,
                        "answer_index": choices.index(fake), "explanation": f"허용값은 [{', '.join(map(str, l['allowed']))}]입니다.",
                        "cite": l.get("cite", ""), "page_link": page})
    return out


def main():
    global VAULT, CLIENT, KEY_SOURCE, KEY_OK
    ap = argparse.ArgumentParser(description="Kriteq 데이터시트 학습 (로컬)")
    ap.add_argument("--vault", default=os.environ.get("STUDY_VAULT", str(pathlib.Path.home() / "Documents" / "datasheet-study")),
                    help="옵시디언 보관함으로 쓸 폴더 (없으면 만듭니다)")
    ap.add_argument("--port", type=int, default=int(os.environ.get("PORT", "8420")))
    ap.add_argument("--set-key", action="store_true", help="API 키를 이 컴퓨터에 저장하고 끝냅니다")
    ap.add_argument("--no-browser", action="store_true")
    a = ap.parse_args()
    if a.set_key:
        cc.set_key_interactively()
        return
    VAULT = pathlib.Path(a.vault).expanduser().resolve()
    ensure_vault()
    CLIENT, KEY_SOURCE = cc.make_client()
    KEY_OK = cc.check(CLIENT)
    try:
        srv = ThreadingHTTPServer(("127.0.0.1", a.port), Handler)
    except OSError:
        print(f"포트 {a.port}을 이미 다른 프로그램이 쓰고 있습니다. --port 8421 처럼 다른 번호로 실행해 주세요.")
        sys.exit(1)
    url = f"http://127.0.0.1:{a.port}"
    print(f"보관함: {VAULT}")
    print(f"API 키: {KEY_SOURCE} — {KEY_OK[1]}")
    if not KEY_OK[0]:
        print("  키 넣기: python3 local_app.py --set-key   (또는 ANTHROPIC_API_KEY 환경변수)")
    sp = spending()
    print(f"API 비용: 오늘 ${sp['today']:.3f} · 이번 달 ${sp['month']:.3f} · 전체 ${sp['total']:.3f}")
    print(f"열기: {url}   (끝내려면 Ctrl+C)", flush=True)
    if not a.no_browser:
        try:
            import webbrowser
            threading.Timer(0.8, lambda: webbrowser.open(url)).start()
        except Exception:  # noqa: BLE001
            pass
    try:
        srv.serve_forever()
    except KeyboardInterrupt:
        pass


if __name__ == "__main__":
    main()
