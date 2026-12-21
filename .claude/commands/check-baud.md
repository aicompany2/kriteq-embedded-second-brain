---
description: Compute or check USART_BRR with the deterministic gate
---

Extract the USART kernel clock (MHz), baud rate, OVER8 and, if given, a proposed BRR value from $ARGUMENTS, then run:

`python3 gates/usart_baud_gate.py --pclk <MHz> --baud <bps> --over8 <0|1> [--brr 0x...]`

Report the gate output verbatim and say which APB clock feeds the chosen USART, citing the wiki page.
