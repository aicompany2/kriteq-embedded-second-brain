"""Grade the vault.

1. Limits: compare wiki/constraints limits with eval/reference_limits.yaml
   (copy reference_limits.example.yaml and fill it in by hand from your own document).
2. Questions (optional, costs Claude usage): run each question in eval/questions.yaml
   through `claude -p "/ask ..."` and save answers to eval/answers/ for you to mark.

  python3 eval/run_eval.py --device STM32F407
  python3 eval/run_eval.py --device STM32F407 --ask --model haiku
"""
import argparse, json, pathlib, subprocess, sys

VAULT = pathlib.Path(__file__).resolve().parent.parent
sys.path.insert(0, str(VAULT / "gates"))
import yaml  # noqa: E402
from wiki_limits import load_limits  # noqa: E402

KEYS = ["min", "max", "allowed", "over8_0", "over8_1", "value"]


def grade_limits(device):
    ref_file = VAULT / "eval" / "reference_limits.yaml"
    if not ref_file.exists():
        print("eval/reference_limits.yaml not found: copy the .example file and fill it from your document")
        return
    wiki, ref = load_limits(device, "wiki"), load_limits(device, "reference")
    ok = 0
    for name, r in ref.items():
        w = wiki.get(name)
        if w is None:
            print(f"MISSING {name}")
            continue
        diff = {k: (r.get(k), w.get(k)) for k in KEYS if k in r and r.get(k) != w.get(k)}
        print(("OK      " if not diff else "DIFF    ") + name + ("" if not diff else f"  reference vs wiki: {diff}"))
        ok += not diff
    print(f"LIMITS {ok}/{len(ref)} match")


def ask_all(model):
    qfile = VAULT / "eval" / "questions.yaml"
    if not qfile.exists():
        print("eval/questions.yaml not found: copy the .example file")
        return
    out = VAULT / "eval" / "answers"
    out.mkdir(exist_ok=True)
    total = 0.0
    for q in yaml.safe_load(qfile.read_text())["questions"]:
        cmd = ["claude", "-p", "/ask " + q["ask"], "--model", model,
               "--allowedTools", "Read", "Glob", "Grep", "Bash(python3 gates/*)",
               "--disallowedTools", "WebFetch", "WebSearch", "Read(eval/**)", "Write", "Edit",
               "--max-budget-usd", "1", "--output-format", "json"]
        p = subprocess.run(cmd, capture_output=True, text=True, cwd=VAULT, stdin=subprocess.DEVNULL)
        try:
            d = json.loads(p.stdout)
        except json.JSONDecodeError:
            d = {"result": p.stdout + p.stderr}
        total += d.get("total_cost_usd") or 0
        (out / f"{q['id']}.md").write_text(f"# {q['ask']}\n\nexpected: {q['expect']}\n\n---\n\n{d.get('result', '')}\n")
        print(f"{q['id']} saved")
    print(f"ASK cost ${total:.2f}. Mark eval/answers/*.md against 'expected'.")


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--device", default="STM32F407")
    ap.add_argument("--ask", action="store_true")
    ap.add_argument("--model", default="haiku")
    a = ap.parse_args()
    grade_limits(a.device)
    if a.ask:
        ask_all(a.model)
