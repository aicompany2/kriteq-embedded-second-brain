---
description: Check an STM32F4 clock configuration with the deterministic gate
---

Extract HSE, PLLM, PLLN, PLLP, PLLQ, AHB/APB1/APB2 dividers and whether USB is used from $ARGUMENTS, then run:

`python3 gates/stm32f4_clock_gate.py --hse <MHz> --m <M> --n <N> --p <P> --q <Q> --ahb <d> --apb1 <d> --apb2 <d> [--usb]`

Report the gate output verbatim, then explain each FAIL or MISSING line with the constraint page it came from. Never override the gate's verdict by eye.
