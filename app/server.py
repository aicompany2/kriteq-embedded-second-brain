"""Local study site for the embedded second brain.

  python3 app/server.py            # then open http://127.0.0.1:8417

Runs only on this machine (binds 127.0.0.1). PDFs and extracted text stay in
uploads/ and raw/, which git ignores. Turning documents into wiki pages and
answering free questions use your own Claude Code (`claude` CLI); browsing,
quizzes and gates are plain Python and cost nothing.
"""
import json
import mimetypes
import os
import pathlib
import re
import shutil
import subprocess
import sys
import threading
import time
import uuid
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, urlparse

import yaml

APP = pathlib.Path(__file__).resolve().parent
VAULT = APP.parent
sys.path.insert(0, str(APP))
sys.path.insert(0, str(VAULT / "gates"))

import pdf_tools  # noqa: E402
import quiz  # noqa: E402
from wiki_limits import load_limits  # noqa: E402
import stm32f4_clock_gate as clock_gate  # noqa: E402
import usart_baud_gate as baud_gate  # noqa: E402

UPLOADS = VAULT / "uploads"
DATA = APP / "data"
JOBS = DATA / "jobs"
for d in (UPLOADS, DATA, JOBS, VAULT / "raw"):
    d.mkdir(parents=True, exist_ok=True)
PROGRESS = DATA / "progress.json"
DOCS = DATA / "documents.json"
PORT = int(os.environ.get("PORT", "8417"))

# Measured 2026-12-21 on RM0090 (USD per source page, ingest)
COST_PER_PAGE = {"haiku": 0.009, "sonnet": 0.045}
WIKI_TYPES = ["devices", "peripherals", "registers", "constraints", "procedures", "errata", "synthesis", "sources"]
LOCK = threading.Lock()


def load_json(p, default):
    try:
        return json.loads(p.read_text(encoding="utf-8"))
    except (FileNotFoundError, json.JSONDecodeError):
        return default


def save_json(p, data):
    tmp = p.with_suffix(".tmp")
    tmp.write_text(json.dumps(data, ensure_ascii=False, indent=1), encoding="utf-8")
    tmp.replace(p)


def safe_child(base: pathlib.Path, rel: str) -> pathlib.Path:
    p = (base / rel).resolve()
    if base.resolve() not in p.parents and p != base.resolve():
        raise ValueError("path outside vault")
    return p


def split_front(text):
    if text.startswith("---"):
        parts = text.split("---", 2)
        if len(parts) == 3:
            try:
                return yaml.safe_load(parts[1]) or {}, parts[2]
            except yaml.YAMLError:
                pass
    return {}, text


def slug(s):
    return re.sub(r"[^a-z0-9]+", "-", s.lower()).strip("-")[:60] or "section"


# ---------------------------------------------------------------- jobs
def claude_available():
    return shutil.which("claude") is not None


def start_job(kind, prompt, model, budget, meta):
    job_id = time.strftime("%Y%m%d-%H%M%S-") + uuid.uuid4().hex[:6]
    job = {"id": job_id, "kind": kind, "model": model, "status": "running", "started": time.time(),
           "events": [], "result": "", "cost": None, "meta": meta}
    save_json(JOBS / f"{job_id}.json", job)
    threading.Thread(target=run_job, args=(job, prompt, budget), daemon=True).start()
    return job_id


def run_job(job, prompt, budget):
    allowed = ["Read", "Glob", "Grep"]
    if job["kind"] == "ingest":
        allowed += ["Write(wiki/**)", "Edit(wiki/**)"]
        denied = ["WebFetch", "WebSearch", "Bash", "Read(eval/**)"]
    else:
        allowed += ["Bash(python3 gates/*)"]
        denied = ["WebFetch", "WebSearch", "Read(eval/**)", "Write", "Edit"]
    cmd = ["claude", "-p", prompt, "--model", job["model"], "--permission-mode", "acceptEdits",
           "--allowedTools", *allowed, "--disallowedTools", *denied,
           "--max-budget-usd", f"{budget:.2f}", "--output-format", "stream-json", "--verbose"]
    path = JOBS / f"{job['id']}.json"
    try:
        proc = subprocess.Popen(cmd, cwd=VAULT, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                                stdin=subprocess.DEVNULL, text=True)
        for line in proc.stdout:
            line = line.strip()
            if not line.startswith("{"):
                continue
            try:
                ev = json.loads(line)
            except json.JSONDecodeError:
                continue
            if ev.get("type") == "assistant":
                for c in ev.get("message", {}).get("content", []):
                    if c.get("type") == "tool_use":
                        inp = c.get("input", {})
                        target = inp.get("file_path") or inp.get("path") or inp.get("pattern") or inp.get("command") or ""
                        target = str(target).replace(str(VAULT) + "/", "")
                        job["events"].append({"t": round(time.time() - job["started"]), "tool": c.get("name"), "target": target[:140]})
            elif ev.get("type") == "result":
                job["result"] = ev.get("result", "")
                job["cost"] = ev.get("total_cost_usd")
                job["status"] = "error" if ev.get("is_error") else "done"
            save_json(path, job)
        proc.wait()
        if job["status"] == "running":
            job["status"] = "error" if proc.returncode else "done"
    except FileNotFoundError:
        job["status"] = "error"
        job["result"] = "claude CLI를 찾을 수 없습니다. Claude Code를 설치하고 로그인해 주세요."
    job["finished"] = time.time()
    save_json(path, job)


# ---------------------------------------------------------------- wiki
def wiki_tree():
    out = {}
    for t in WIKI_TYPES:
        items = []
        for p in sorted((VAULT / "wiki" / t).glob("*.md")):
            front, body = split_front(p.read_text(encoding="utf-8"))
            items.append({"path": f"wiki/{t}/{p.name}", "name": p.stem,
                          "title": str(front.get("title") or p.stem), "devices": front.get("devices") or []})
        out[t] = items
    return out


def resolve_wikilink(name):
    name = name.split("|")[0].split("#")[0].strip()
    for t in WIKI_TYPES:
        p = VAULT / "wiki" / t / f"{name}.md"
        if p.exists():
            return f"wiki/{t}/{p.name}"
    low = name.lower()
    for p in (VAULT / "wiki").rglob("*.md"):
        if p.stem.lower() == low:
            return str(p.relative_to(VAULT))
        front, _ = split_front(p.read_text(encoding="utf-8"))
        if str(front.get("title", "")).lower() == low:
            return str(p.relative_to(VAULT))
    return None


def backlinks(rel):
    stem = pathlib.Path(rel).stem
    pat = re.compile(r"\[\[" + re.escape(stem) + r"(\||\]|#)", re.I)
    out = []
    for p in (VAULT / "wiki").rglob("*.md"):
        r = str(p.relative_to(VAULT))
        if r != rel and pat.search(p.read_text(encoding="utf-8")):
            out.append(r)
    return sorted(out)


def raw_page(doc, page):
    """Find the extracted text of one page of one document in raw/."""
    for p in sorted((VAULT / "raw").glob("*.md")):
        text = p.read_text(encoding="utf-8", errors="replace")
        front, body = split_front(text)
        d = str(front.get("document") or front.get("source") or "")
        if doc.upper() not in d.upper() and doc.upper() not in p.name.upper():
            continue
        m = re.search(r"<!-- page %d -->\n(.*?)(?=\n<!-- page \d+ -->|\Z)" % page, body, re.S)
        if m:
            return {"file": p.name, "doc": doc, "page": page, "text": m.group(1)}
        # older excerpts without markers: pdftotext page footers "228/1741"
        chunks = re.split(r"\f", body)
        for c in chunks:
            if re.search(r"\b%d/\d{3,5}\b" % page, c):
                return {"file": p.name, "doc": doc, "page": page, "text": c}
    return None


def stats():
    tree = wiki_tree()
    limits = load_limits("STM32F407", "wiki")
    prog = load_json(PROGRESS, {})
    seen = len(prog)
    right = sum(1 for v in prog.values() if v.get("last") is True)
    return {"counts": {k: len(v) for k, v in tree.items()}, "limits": len(limits),
            "quiz_seen": seen, "quiz_right": right, "claude": claude_available(),
            "obsidian": {"registered": obsidian_vault_registered(), "vault": str(VAULT.resolve())},
            "documents": load_json(DOCS, [])}


# ---------------------------------------------------------------- obsidian
def obsidian_config_path():
    for p in (pathlib.Path.home() / ".config" / "obsidian" / "obsidian.json",
              pathlib.Path.home() / "Library" / "Application Support" / "obsidian" / "obsidian.json",
              pathlib.Path(os.environ.get("APPDATA", "/nonexistent")) / "obsidian" / "obsidian.json"):
        if p.exists():
            return p
    return None


def obsidian_vault_registered():
    cfg = obsidian_config_path()
    if not cfg:
        return None
    vaults = load_json(cfg, {}).get("vaults", {})
    return any(pathlib.Path(v.get("path", "")).resolve() == VAULT.resolve() for v in vaults.values())


def register_obsidian_vault():
    """Add this folder to Obsidian's vault list so obsidian:// links can find it."""
    cfg = obsidian_config_path()
    if not cfg or obsidian_vault_registered():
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
            return [str(hits[-1])]
    if shutil.which("flatpak") and subprocess.run(["flatpak", "info", "md.obsidian.Obsidian"], capture_output=True).returncode == 0:
        return ["flatpak", "run", "md.obsidian.Obsidian"]
    for opener in ("xdg-open", "open"):
        if shutil.which(opener):
            return [opener]
    return None


def obsidian_running_since():
    """Start time (epoch) of a running Obsidian main process on Linux, else None."""
    proc = pathlib.Path("/proc")
    if not proc.exists():
        return None
    times = []
    try:
        btime = next(int(l.split()[1]) for l in open("/proc/stat") if l.startswith("btime"))
        hz = os.sysconf("SC_CLK_TCK")
    except (OSError, StopIteration, ValueError):
        return None
    for d in proc.iterdir():
        if not d.name.isdigit():
            continue
        try:
            cmd = (d / "cmdline").read_bytes().replace(b"\0", b" ").split()
            exe = cmd[0].decode(errors="ignore").lower()
            if exe.endswith("/obsidian") and not any(a.startswith(b"--type=") for a in cmd):
                stat = (d / "stat").read_text().rsplit(")", 1)[1].split()
                times.append(btime + int(stat[19]) / hz)
        except (OSError, IndexError):
            continue
    return min(times) if times else None


def vault_registered_at():
    cfg = obsidian_config_path()
    if not cfg:
        return None
    for v in load_json(cfg, {}).get("vaults", {}).values():
        if pathlib.Path(v.get("path", "")).resolve() == VAULT.resolve():
            return (v.get("ts") or 0) / 1000
    return None


def open_in_obsidian(rel):
    from urllib.parse import quote
    target = (VAULT / rel).resolve() if rel else VAULT.resolve()
    first = register_obsidian_vault()
    uri = "obsidian://open?path=" + quote(str(target), safe="")
    since, reg = obsidian_running_since(), vault_registered_at()
    if since and reg and reg > since:
        # Obsidian keeps its vault list in memory: a vault added while it runs is unknown to it
        return {"uri": uri, "launched": False, "needs_restart": True, "registered_now": first, "vault": str(VAULT.resolve())}
    launcher = obsidian_launcher()
    if launcher:
        subprocess.Popen(launcher + [uri], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                         stdin=subprocess.DEVNULL, start_new_session=True)
    return {"uri": uri, "launched": bool(launcher), "needs_restart": False, "registered_now": first, "vault": str(VAULT.resolve())}


# ---------------------------------------------------------------- http
class H(BaseHTTPRequestHandler):
    server_version = "EmbeddedBrain/0.1"

    def log_message(self, *a):
        pass

    def send(self, code, body, ctype="application/json; charset=utf-8"):
        data = body if isinstance(body, bytes) else json.dumps(body, ensure_ascii=False).encode()
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(data)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(data)

    def body(self):
        n = int(self.headers.get("Content-Length", 0))
        return self.rfile.read(n) if n else b""

    def do_GET(self):
        u = urlparse(self.path)
        q = {k: v[0] for k, v in parse_qs(u.query).items()}
        try:
            if u.path in ("/", "/index.html"):
                return self.static("index.html")
            if u.path.startswith("/static/"):
                return self.static(u.path[len("/static/"):])
            if u.path == "/api/stats":
                return self.send(200, stats())
            if u.path == "/api/wiki":
                return self.send(200, wiki_tree())
            if u.path == "/api/page":
                p = safe_child(VAULT, q["path"])
                if not str(p).endswith(".md") or not p.exists():
                    return self.send(404, {"error": "no such page"})
                front, body = split_front(p.read_text(encoding="utf-8"))
                rel = str(p.relative_to(VAULT))
                return self.send(200, {"path": rel, "front": json.loads(json.dumps(front, default=str)),
                                       "body": body, "backlinks": backlinks(rel)})
            if u.path == "/api/resolve":
                return self.send(200, {"path": resolve_wikilink(q["name"])})
            if u.path == "/api/raw":
                r = raw_page(q["doc"], int(q["page"]))
                return self.send(200 if r else 404, r or {"error": "page not found in raw/"})
            if u.path == "/api/search":
                term = q.get("q", "").lower()
                hits = []
                for p in (VAULT / "wiki").rglob("*.md"):
                    t = p.read_text(encoding="utf-8")
                    i = t.lower().find(term)
                    if term and i >= 0:
                        hits.append({"path": str(p.relative_to(VAULT)), "name": p.stem,
                                     "snippet": t[max(0, i - 60): i + 80].replace("\n", " ")})
                return self.send(200, hits[:40])
            if u.path == "/api/quiz":
                prog = load_json(PROGRESS, {})
                only = None
                if q.get("mode") == "wrong":
                    only = [k for k, v in prog.items() if v.get("last") is False]
                qs = quiz.build_set(n=int(q.get("n", 10)), seed=q.get("seed"), only_ids=only)
                public = [{k: v for k, v in x.items() if k not in ("answer", "explain", "derived")} for x in qs]
                return self.send(200, public)
            if u.path == "/api/job":
                return self.send(200, load_json(JOBS / f"{q['id']}.json", {"error": "no job"}))
            if u.path == "/api/jobs":
                jobs = [load_json(p, {}) for p in sorted(JOBS.glob("*.json"), reverse=True)[:20]]
                return self.send(200, [{k: j.get(k) for k in ("id", "kind", "model", "status", "cost", "meta", "started")} for j in jobs])
            if u.path == "/api/errata":
                out = []
                for p in sorted((VAULT / "wiki" / "errata").glob("*.md")):
                    front, body = split_front(p.read_text(encoding="utf-8"))
                    out.append({"path": f"wiki/errata/{p.name}", "title": front.get("title") or p.stem, "body": body})
                return self.send(200, out)
            return self.send(404, {"error": "not found"})
        except (KeyError, ValueError) as e:
            return self.send(400, {"error": str(e)})

    def do_POST(self):
        u = urlparse(self.path)
        try:
            if u.path == "/api/upload":
                name = re.sub(r"[^A-Za-z0-9._-]+", "_", self.headers.get("X-Filename", "document.pdf"))
                if not name.lower().endswith(".pdf"):
                    return self.send(400, {"error": "PDF만 받습니다"})
                data = self.body()
                if not data.startswith(b"%PDF"):
                    return self.send(400, {"error": "PDF 파일이 아닙니다"})
                dest = UPLOADS / name
                dest.write_bytes(data)
                ol = pdf_tools.outline(str(dest))
                doc = {"file": name, "doc_id": pdf_tools.doc_id_from(name), "title": ol["title"], "pages": ol["pages"]}
                with LOCK:
                    docs = [d for d in load_json(DOCS, []) if d["file"] != name] + [doc]
                    save_json(DOCS, docs)
                return self.send(200, {**doc, "items": ol["items"], "cost_per_page": COST_PER_PAGE})
            if u.path == "/api/outline":
                req = json.loads(self.body())
                p = safe_child(UPLOADS, req["file"])
                ol = pdf_tools.outline(str(p))
                return self.send(200, {**ol, "cost_per_page": COST_PER_PAGE})
            if u.path == "/api/ingest":
                req = json.loads(self.body())
                if not claude_available():
                    return self.send(400, {"error": "claude CLI가 없습니다. Claude Code 설치 후 다시 시도하세요."})
                pdf = safe_child(UPLOADS, req["file"])
                doc_id = req.get("doc_id") or pdf_tools.doc_id_from(pdf.name)
                title = req.get("title", "")
                model = req.get("model", "haiku")
                pages, files = 0, []
                for s in req["sections"]:
                    s = {"title": s["title"], "start": int(s["start"]), "end": int(s["end"])}
                    fname = f"{doc_id.lower()}--{s['start']:04d}-{s['end']:04d}--{slug(s['title'])}.md"
                    pdf_tools.write_raw(str(pdf), VAULT / "raw" / fname, doc_id, title, s)
                    pages += s["end"] - s["start"] + 1
                    files.append(fname)
                budget = max(1.0, pages * COST_PER_PAGE.get(model, 0.05) * 2.5)
                prompt = "/ingest " + " ".join("raw/" + f for f in files)
                job = start_job("ingest", prompt, model, budget,
                                {"files": files, "pages": pages, "estimate": round(pages * COST_PER_PAGE.get(model, 0.05), 2)})
                return self.send(200, {"job": job, "files": files, "pages": pages})
            if u.path == "/api/ask":
                req = json.loads(self.body())
                if not claude_available():
                    return self.send(400, {"error": "claude CLI가 없습니다."})
                job = start_job("ask", "/ask " + req["q"], req.get("model", "haiku"), 1.0, {"q": req["q"]})
                return self.send(200, {"job": job})
            if u.path == "/api/quiz/answer":
                req = json.loads(self.body())
                qs = quiz.build_set(only_ids=[req["id"]])
                if not qs:
                    return self.send(404, {"error": "question no longer available"})
                qq = qs[0]
                ok = quiz.grade(qq, req.get("answer"))
                with LOCK:
                    prog = load_json(PROGRESS, {})
                    e = prog.get(qq["id"], {"tries": 0, "right": 0})
                    e["tries"] += 1
                    e["right"] += int(ok)
                    e["last"] = ok
                    e["when"] = time.strftime("%Y-%m-%d %H:%M")
                    prog[qq["id"]] = e
                    save_json(PROGRESS, prog)
                return self.send(200, {"correct": ok, "answer": qq["answer"], "explain": qq.get("explain", []),
                                       "cite": qq.get("cite", ""), "page": qq.get("page", "")})
            if u.path == "/api/gate/clock":
                r = json.loads(self.body())
                from types import SimpleNamespace
                a = SimpleNamespace(hse=float(r["hse"]), m=int(r["m"]), n=int(r["n"]), p=int(r["p"]), q=int(r["q"]),
                                    ahb=int(r.get("ahb", 1)), apb1=int(r.get("apb1", 4)), apb2=int(r.get("apb2", 2)),
                                    usb=bool(r.get("usb")))
                results, derived = clock_gate.evaluate(a, load_limits(r.get("device", "STM32F407"), "wiki"))
                bad = sum(1 for s, _ in results if s != "PASS")
                return self.send(200, {"results": results, "derived": derived, "verdict": "PASS" if not bad else f"REJECT ({bad})"})
            if u.path == "/api/gate/baud":
                r = json.loads(self.body())
                limits = load_limits(r.get("device", "STM32F407"), "wiki")
                lim = limits.get("usart_div_fraction_bits")
                over8 = int(r.get("over8", 0))
                fb = lim and (lim.get("over8_0" if over8 == 0 else "over8_1") or lim.get("value"))
                if not fb:
                    return self.send(200, {"verdict": "REJECT", "lines": ["MISSING usart_div_fraction_bits: 위키에 한도가 없어 계산할 수 없습니다"]})
                div, mant, frac, brr, actual = baud_gate.brr_for(float(r["pclk"]) * 1e6, float(r["baud"]), over8, int(fb))
                err = (actual - float(r["baud"])) / float(r["baud"]) * 100
                lines = [f"fraction bits={fb} [{lim.get('cite', '')} / {lim.get('_page', '')}]",
                         f"USARTDIV ideal={div:.4f} mantissa={mant} fraction={frac}",
                         f"BRR=0x{brr:X}", f"actual baud={actual:.1f} error={err:+.3f}%"]
                bad = abs(err) > 2
                if r.get("brr"):
                    ok = int(str(r["brr"]), 16) == brr
                    lines.append(("PASS" if ok else "FAIL") + f" proposed BRR {r['brr']}")
                    bad = bad or not ok
                return self.send(200, {"verdict": "REJECT" if bad else "PASS", "lines": lines})
            if u.path == "/api/obsidian":
                req = json.loads(self.body() or b"{}")
                rel = req.get("path", "")
                if rel:
                    safe_child(VAULT, rel)
                return self.send(200, open_in_obsidian(rel))
            if u.path == "/api/progress/reset":
                save_json(PROGRESS, {})
                return self.send(200, {"ok": True})
            return self.send(404, {"error": "not found"})
        except (KeyError, ValueError, json.JSONDecodeError) as e:
            return self.send(400, {"error": str(e)})

    def static(self, rel):
        p = safe_child(APP / "static", rel)
        if not p.exists():
            return self.send(404, {"error": "not found"})
        ctype = mimetypes.guess_type(str(p))[0] or "application/octet-stream"
        if ctype.startswith("text/") or ctype.endswith("javascript"):
            ctype += "; charset=utf-8"
        return self.send(200, p.read_bytes(), ctype)


if __name__ == "__main__":
    try:
        srv = ThreadingHTTPServer(("127.0.0.1", PORT), H)
    except OSError:
        sys.exit(f"포트 {PORT}을 다른 프로그램이 쓰고 있습니다. PORT=8418 python3 app/server.py 처럼 다른 포트로 실행하세요.")
    print(f"Embedded Second Brain: http://127.0.0.1:{PORT}  (Ctrl+C to stop)")
    try:
        srv.serve_forever()
    except KeyboardInterrupt:
        pass
