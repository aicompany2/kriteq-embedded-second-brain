"""Deterministic STM32F4 USART_BRR calculator and checker.

baud = f_ck / (8 * (2 - OVER8) * USARTDIV); USARTDIV is fixed point in USART_BRR,
fraction on 4 bits (OVER8=0) or 3 bits (OVER8=1). The fraction bit count is read
from the wiki constraint `usart_div_fraction_bits` (fails closed if missing).

Example: python3 gates/usart_baud_gate.py --pclk 84 --baud 115200 --over8 0
Optional --brr 0x2D9 checks a proposed register value.
"""
import argparse
import sys

from wiki_limits import load_limits


def brr_for(pclk_hz, baud, over8, frac_bits):
    div = pclk_hz / (8 * (2 - over8) * baud)
    scale = 1 << frac_bits
    mant = int(div)
    frac = round((div - mant) * scale)
    if frac == scale:  # carry into mantissa, as in the manual's 50.99 example
        mant, frac = mant + 1, 0
    brr = (mant << 4) | frac  # OVER8=1: fraction in bits [2:0], bit 3 kept clear
    actual_div = mant + frac / scale
    actual = pclk_hz / (8 * (2 - over8) * actual_div)
    return div, mant, frac, brr, actual


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--device", default="STM32F407")
    ap.add_argument("--pclk", type=float, required=True, help="USART kernel clock (PCLK1 or PCLK2) in MHz")
    ap.add_argument("--baud", type=float, required=True)
    ap.add_argument("--over8", type=int, choices=[0, 1], default=0)
    ap.add_argument("--brr", type=lambda s: int(s, 0), help="proposed USART_BRR value to check")
    ap.add_argument("--max-error-pct", type=float, default=2.0)
    ap.add_argument("--limits", choices=["wiki", "reference"], default="wiki")
    a = ap.parse_args()
    limits = load_limits(a.device, a.limits)
    lim = limits.get("usart_div_fraction_bits")
    if lim is None:
        print("MISSING usart_div_fraction_bits: no limit in the wiki, cannot compute BRR")
        print("VERDICT: REJECT (1 problem(s))")
        sys.exit(1)
    fb = lim.get("over8_0" if a.over8 == 0 else "over8_1")
    if fb is None:
        fb = lim.get("value")
    if fb is None:
        print(f"MISSING fraction bit count for OVER8={a.over8} in {lim.get('_page')}")
        sys.exit(1)
    div, mant, frac, brr, actual = brr_for(a.pclk * 1e6, a.baud, a.over8, int(fb))
    err = (actual - a.baud) / a.baud * 100
    print(f"limits from: {a.limits}  fraction bits={fb} [{lim.get('cite', 'no cite')}]")
    print(f"USARTDIV ideal={div:.4f}  mantissa={mant}  fraction={frac}  BRR=0x{brr:X}")
    print(f"actual baud={actual:.1f}  error={err:+.3f}%")
    problems = 0
    if abs(err) > a.max_error_pct:
        print(f"FAIL    error {err:+.3f}% exceeds {a.max_error_pct}%")
        problems += 1
    if a.brr is not None:
        if a.brr == brr:
            print(f"PASS    proposed BRR 0x{a.brr:X} matches")
        else:
            print(f"FAIL    proposed BRR 0x{a.brr:X} != computed 0x{brr:X}")
            problems += 1
    print("VERDICT: " + ("PASS" if not problems else f"REJECT ({problems} problem(s))"))
    sys.exit(0 if not problems else 1)


if __name__ == "__main__":
    main()
