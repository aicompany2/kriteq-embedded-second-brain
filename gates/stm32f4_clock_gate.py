"""Deterministic STM32F4 main-PLL / bus clock checker.

Example (168 MHz from 8 MHz HSE, USB on):
  python3 gates/stm32f4_clock_gate.py --hse 8 --m 8 --n 336 --p 2 --q 7 \
      --ahb 1 --apb1 4 --apb2 2 --usb
Exit code 0 = every check PASS, 1 = any FAIL or MISSING (fails closed).
"""
import argparse
import sys

from wiki_limits import check, load_limits


def evaluate(a, limits):
    r = []
    check("hse_mhz", a.hse, limits, r)
    check("pllm", a.m, limits, r)
    check("plln", a.n, limits, r)
    check("pllp", a.p, limits, r)
    check("pllq", a.q, limits, r)
    vco_in = a.hse / a.m
    vco_out = vco_in * a.n
    sysclk = vco_out / a.p
    pll48 = vco_out / a.q
    hclk = sysclk / a.ahb
    pclk1 = hclk / a.apb1
    pclk2 = hclk / a.apb2
    check("vco_input_mhz", vco_in, limits, r)
    check("vco_output_mhz", vco_out, limits, r)
    check("sysclk_mhz", sysclk, limits, r)
    check("hclk_mhz", hclk, limits, r)
    check("pclk1_mhz", pclk1, limits, r)
    check("pclk2_mhz", pclk2, limits, r)
    check("pll48ck_mhz", pll48, limits, r, exact=48.0 if a.usb else None)
    derived = dict(vco_in=vco_in, vco_out=vco_out, sysclk=sysclk, pll48ck=pll48,
                   hclk=hclk, pclk1=pclk1, pclk2=pclk2)
    return r, derived


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--device", default="STM32F407")
    ap.add_argument("--hse", type=float, required=True, help="PLL input clock in MHz")
    ap.add_argument("--m", type=int, required=True)
    ap.add_argument("--n", type=int, required=True)
    ap.add_argument("--p", type=int, required=True)
    ap.add_argument("--q", type=int, required=True)
    ap.add_argument("--ahb", type=int, default=1)
    ap.add_argument("--apb1", type=int, default=4)
    ap.add_argument("--apb2", type=int, default=2)
    ap.add_argument("--usb", action="store_true", help="USB OTG FS used: PLL48CK must be exactly 48 MHz")
    ap.add_argument("--limits", choices=["wiki", "reference"], default="wiki")
    a = ap.parse_args()
    limits = load_limits(a.device, a.limits)
    results, d = evaluate(a, limits)
    print(f"limits from: {a.limits}  device: {a.device}")
    print("derived MHz: " + ", ".join(f"{k}={v:g}" for k, v in d.items()))
    for status, msg in results:
        print(f"{status:7} {msg}")
    bad = [s for s, _ in results if s != "PASS"]
    print("VERDICT: " + ("PASS" if not bad else f"REJECT ({len(bad)} problem(s))"))
    sys.exit(0 if not bad else 1)


if __name__ == "__main__":
    main()
