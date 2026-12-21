"""Read machine-readable `limits` blocks from wiki/constraints/*.md frontmatter."""
import pathlib
import yaml

VAULT = pathlib.Path(__file__).resolve().parent.parent


def load_limits(device: str, source: str = "wiki") -> dict:
    """Return {name: limit_dict} for limits that apply to `device`.

    source="wiki" reads the agent-written constraint pages.
    source="reference" reads eval/reference_limits.yaml (hand transcribed answer key).
    """
    out = {}
    if source == "reference":
        data = yaml.safe_load((VAULT / "eval" / "reference_limits.yaml").read_text())
        for lim in data["limits"]:
            out[lim["name"]] = lim
        return out
    for page in sorted((VAULT / "wiki" / "constraints").glob("*.md")):
        text = page.read_text(encoding="utf-8")
        if not text.startswith("---"):
            continue
        try:
            front = yaml.safe_load(text.split("---", 2)[1]) or {}
        except yaml.YAMLError as e:
            print(f"WARN bad frontmatter in {page.name}: {e}")
            continue
        for lim in front.get("limits") or []:
            if not isinstance(lim, dict) or "name" not in lim:
                continue
            applies = lim.get("applies_to") or front.get("devices") or []
            if applies and not any(device.upper().startswith(str(a).upper().rstrip("X")) or str(a).upper() in device.upper() for a in applies):
                continue
            lim = dict(lim)
            lim["_page"] = page.name
            out[lim["name"]] = lim
    return out


def check(name, value, limits, results, exact=None):
    """Append (status, message) for one value. Missing limit fails closed."""
    lim = limits.get(name)
    if lim is None:
        results.append(("MISSING", f"{name} = {value:g}: no limit for this name in the wiki, cannot verify"))
        return
    where = f"[{lim.get('cite', 'no cite')} / {lim.get('_page', 'reference')}]"
    if "allowed" in lim:
        ok = value in lim["allowed"]
        rule = f"allowed {lim['allowed']}"
    else:
        lo, hi = lim.get("min"), lim.get("max")
        ok = (lo is None or value >= lo - 1e-9) and (hi is None or value <= hi + 1e-9)
        rule = f"{lo if lo is not None else '-inf'} .. {hi if hi is not None else 'inf'}"
    if exact is not None:
        ok = ok and abs(value - exact) < 1e-6
        rule += f", must equal {exact}"
    results.append(("PASS" if ok else "FAIL", f"{name} = {value:g} ({rule}) {where}"))
