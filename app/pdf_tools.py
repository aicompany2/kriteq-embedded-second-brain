"""PDF helpers: read the outline (chapters with page ranges) and extract page text.

Uses pypdf for the outline and as a text fallback; uses poppler's `pdftotext -layout`
when it is installed because it keeps register tables aligned.
"""
import re
import shutil
import subprocess

from pypdf import PdfReader


def doc_id_from(name: str, reader: PdfReader | None = None) -> str:
    """A short document id used in citations, e.g. 'RM0090' from 'rm0090-stm32f4.pdf'."""
    m = re.match(r"([A-Za-z]{1,4}\d{2,6})", name)
    if m:
        return m.group(1).upper()
    stem = re.sub(r"\.pdf$", "", name, flags=re.I)
    return re.sub(r"[^A-Za-z0-9]+", "-", stem)[:24].strip("-").upper() or "DOC"


def outline(path: str) -> dict:
    r = PdfReader(path)
    n = len(r.pages)
    items = []

    def walk(nodes, depth):
        for x in nodes:
            if isinstance(x, list):
                walk(x, depth + 1)
                continue
            try:
                page = r.get_destination_page_number(x) + 1
            except Exception:
                continue
            items.append({"depth": depth, "title": str(x.title).strip(), "start": page})

    try:
        walk(r.outline, 0)
    except Exception:
        items = []
    # end page = next item at same or shallower depth, minus one
    for i, it in enumerate(items):
        end = n
        for nxt in items[i + 1:]:
            if nxt["depth"] <= it["depth"]:
                end = max(it["start"], nxt["start"] - 1)
                break
        it["end"] = end
        it["pages"] = end - it["start"] + 1
    title = ""
    try:
        title = str((r.metadata or {}).get("/Title") or "")
        title = re.sub(r"<[^>]+>", "", title)
    except Exception:
        pass
    if not items:  # no bookmarks: offer fixed 20-page blocks
        for s in range(1, n + 1, 20):
            e = min(n, s + 19)
            items.append({"depth": 0, "title": f"pages {s}-{e}", "start": s, "end": e, "pages": e - s + 1})
    return {"pages": n, "title": title, "items": items}


def extract_pages(path: str, start: int, end: int) -> list[tuple[int, str]]:
    """Return [(page_number, text)] for pages start..end (1-based, inclusive)."""
    out = []
    if shutil.which("pdftotext"):
        for p in range(start, end + 1):
            txt = subprocess.run(["pdftotext", "-layout", "-f", str(p), "-l", str(p), path, "-"],
                                 capture_output=True, text=True).stdout
            out.append((p, txt))
        return out
    r = PdfReader(path)
    for p in range(start, end + 1):
        try:
            txt = r.pages[p - 1].extract_text(extraction_mode="layout") or ""
        except Exception:
            txt = r.pages[p - 1].extract_text() or ""
        out.append((p, txt))
    return out


def write_raw(path: str, raw_file, doc_id: str, doc_title: str, section: dict) -> int:
    """Write one section to raw/ with a header and <!-- page N --> markers. Returns characters written."""
    pages = extract_pages(path, section["start"], section["end"])
    head = (
        "---\n"
        f"document: {doc_id}\n"
        f"title: {doc_title or doc_id}\n"
        f"section: \"{section['title']}\"\n"
        f"pages: {section['start']}-{section['end']}\n"
        "note: personal study excerpt of a vendor document. Do not redistribute.\n"
        "---\n\n"
        f"Cite pages as ({doc_id} p.N). Page markers below give N.\n\n"
    )
    body = "".join(f"\n<!-- page {p} -->\n{t}" for p, t in pages)
    raw_file.write_text(head + body, encoding="utf-8")
    return len(body)
