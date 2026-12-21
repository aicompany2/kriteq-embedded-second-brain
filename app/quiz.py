"""Deterministic study questions built from the wiki's machine-readable limits.

Every answer is computed by the gates from the vault's own constraint pages, so a
question can never disagree with the wiki. If the wiki is wrong, the eval/ answer
key and the errata pages are where that shows up, not here.
"""
import random
import sys
import pathlib
from types import SimpleNamespace

VAULT = pathlib.Path(__file__).resolve().parent.parent
sys.path.insert(0, str(VAULT / "gates"))
from wiki_limits import load_limits  # noqa: E402
import stm32f4_clock_gate as clock  # noqa: E402
import usart_baud_gate as baud  # noqa: E402

CLOCK_NAMES = ["hse_mhz", "pllm", "plln", "pllp", "pllq", "vco_input_mhz", "vco_output_mhz",
               "sysclk_mhz", "hclk_mhz", "pclk1_mhz", "pclk2_mhz", "pll48ck_mhz"]
LABEL = {
    "hse_mhz": "HSE 크리스털 주파수 (MHz)", "pllm": "PLLM", "plln": "PLLN", "pllp": "PLLP", "pllq": "PLLQ",
    "vco_input_mhz": "VCO 입력 주파수 (MHz)", "vco_output_mhz": "VCO 출력 주파수 (MHz)",
    "sysclk_mhz": "SYSCLK (MHz)", "hclk_mhz": "HCLK/AHB (MHz)", "pclk1_mhz": "APB1/PCLK1 (MHz)",
    "pclk2_mhz": "APB2/PCLK2 (MHz)", "pll48ck_mhz": "PLL48CK (MHz)",
}


def recall_questions(limits):
    qs = []
    for name, lim in sorted(limits.items()):
        label = LABEL.get(name, name)
        base = {"cite": lim.get("cite", ""), "page": lim.get("_page", ""), "kind": "recall"}
        if "allowed" in lim:
            qs.append({**base, "id": f"recall:{name}:allowed", "q": f"{label}에 쓸 수 있는 값을 모두 쉼표로 적으세요.",
                       "answer": sorted(lim["allowed"]), "format": "list"})
            continue
        if lim.get("max") is not None:
            qs.append({**base, "id": f"recall:{name}:max", "q": f"{label}의 최대값은?", "answer": lim["max"], "format": "number"})
        if lim.get("min") is not None:
            qs.append({**base, "id": f"recall:{name}:min", "q": f"{label}의 최소값은?", "answer": lim["min"], "format": "number"})
        for k in ("over8_0", "over8_1"):
            if lim.get(k) is not None:
                qs.append({**base, "id": f"recall:{name}:{k}", "q": f"OVER8={k[-1]}일 때 USARTDIV 소수부 비트 수는?",
                           "answer": lim[k], "format": "number"})
    return qs


CLOCK_SEEDS = [  # (hse, m, n, p, q, ahb, apb1, apb2, usb)
    (8, 8, 336, 2, 7, 1, 4, 2, True), (8, 4, 168, 2, 7, 1, 2, 2, True), (25, 25, 336, 2, 7, 1, 4, 2, True),
    (8, 16, 336, 2, 7, 1, 4, 2, False), (8, 8, 360, 2, 8, 1, 4, 2, False), (12, 12, 336, 2, 7, 1, 4, 2, True),
    (16, 16, 336, 4, 7, 1, 2, 1, True), (8, 8, 432, 2, 9, 1, 4, 2, True), (8, 8, 96, 2, 2, 1, 2, 1, True),
    (25, 15, 144, 2, 3, 1, 2, 1, True), (8, 8, 336, 2, 7, 1, 4, 1, True), (8, 4, 180, 2, 7, 1, 4, 2, True),
]


def clock_question(limits, rng, params=None):
    if any(n not in limits for n in CLOCK_NAMES):
        return None
    hse, m, n, p, q, ahb, a1, a2, usb = params or rng.choice(CLOCK_SEEDS)
    if float(hse).is_integer():
        hse = int(hse)
    a = SimpleNamespace(hse=hse, m=m, n=n, p=p, q=q, ahb=ahb, apb1=a1, apb2=a2, usb=usb)
    results, derived = clock.evaluate(a, limits)
    fails = [msg.split(" =")[0] for s, msg in results if s != "PASS"]
    cfg = f"HSE {hse} MHz, PLLM {m}, PLLN {n}, PLLP {p}, PLLQ {q}, AHB /{ahb}, APB1 /{a1}, APB2 /{a2}" + (", USB 사용" if usb else "")
    return {"id": f"clock:{hse}:{m}:{n}:{p}:{q}:{ahb}:{a1}:{a2}:{int(usb)}", "kind": "clock",
            "q": f"이 클럭 설정은 쓸 수 있나요? 문제가 있으면 어긋난 항목을 고르세요.\n{cfg}",
            "options": ["문제 없음"] + [LABEL[n] for n in CLOCK_NAMES],
            "answer": ["문제 없음"] if not fails else [LABEL[f] for f in fails],
            "format": "multi", "explain": [f"{s:7} {msg}" for s, msg in results],
            "derived": {k: round(v, 4) for k, v in derived.items()}}


def baud_question(limits, rng, params=None):
    lim = limits.get("usart_div_fraction_bits")
    if not lim:
        return None
    if params:
        pclk, rate, over8 = params
    else:
        pclk = rng.choice([8, 16, 30, 42, 60, 84])
        rate = rng.choice([9600, 19200, 38400, 57600, 115200, 230400, 460800])
        over8 = rng.choice([0, 0, 0, 1])
    fb = lim.get("over8_0" if over8 == 0 else "over8_1") or lim.get("value")
    if fb is None:
        return None
    div, mant, frac, brr, actual = baud.brr_for(pclk * 1e6, rate, over8, int(fb))
    err = (actual - rate) / rate * 100
    return {"id": f"baud:{pclk}:{rate}:{over8}", "kind": "baud",
            "q": f"USART 클럭 {pclk} MHz, {rate} bps, OVER8={over8}일 때 USART_BRR 값은? (16진수, 예: 0x2D9)",
            "answer": f"0x{brr:X}", "format": "hex", "cite": lim.get("cite", ""), "page": lim.get("_page", ""),
            "explain": [f"USARTDIV = {pclk}e6 / (8 x (2 - {over8}) x {rate}) = {div:.4f}",
                        f"mantissa = {mant}, fraction = round(소수부 x {1 << int(fb)}) = {frac}",
                        f"BRR = (mantissa << 4) | fraction = 0x{brr:X}",
                        f"실제 {actual:.1f} bps, 오차 {err:+.3f}%"]}


def question_by_id(qid, limits):
    kind, *rest = qid.split(":")
    if kind == "recall":
        return next((q for q in recall_questions(limits) if q["id"] == qid), None)
    if kind == "clock" and len(rest) == 9:
        v = [float(rest[0])] + [int(x) for x in rest[1:8]] + [rest[8] == "1"]
        return clock_question(limits, None, tuple(v))
    if kind == "baud" and len(rest) == 3:
        return baud_question(limits, None, (int(rest[0]), int(rest[1]), int(rest[2])))
    return None


def build_set(device="STM32F407", n=10, seed=None, only_ids=None):
    limits = load_limits(device, "wiki")
    if only_ids:
        return [q for q in (question_by_id(i, limits) for i in only_ids) if q]
    rng = random.Random(seed)
    pool = recall_questions(limits)
    for _ in range(6):
        for maker in (clock_question, baud_question):
            q = maker(limits, rng)
            if q:
                pool.append(q)
    uniq = {q["id"]: q for q in pool}
    items = list(uniq.values())
    rng.shuffle(items)
    return items[:n]


def grade(q, given):
    fmt = q["format"]
    try:
        if fmt == "number":
            return abs(float(str(given).strip()) - float(q["answer"])) < 1e-6
        if fmt == "list":
            got = sorted(float(x) for x in str(given).replace(" ", "").split(",") if x)
            return got == sorted(float(x) for x in q["answer"])
        if fmt == "hex":
            return int(str(given).strip(), 16) == int(q["answer"], 16)
        if fmt == "multi":
            return sorted(given or []) == sorted(q["answer"])
    except (ValueError, TypeError):
        return False
    return False
