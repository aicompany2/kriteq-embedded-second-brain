# This vault: embedded firmware knowledge base

You maintain this vault for an embedded developer. The owner drops vendor
documents (reference manuals, datasheets, errata sheets, application notes)
into `raw/` and asks questions such as "what do I write to RCC_PLLCFGR for
168 MHz from an 8 MHz crystal?". Everything in `wiki/` is yours to write and
keep correct. A wrong number on a wiki page becomes a wrong register write on
a real board, so numbers are held to a stricter standard than prose.

## Folders

```
raw/              vendor documents, never edited after they land
wiki/
  sources/        one page per ingested document excerpt
  devices/        one page per MCU family or part (e.g. STM32F407)
  peripherals/    one page per peripheral block (RCC, USART, TIM, ...)
  registers/      one page per register (RCC_PLLCFGR, USART_BRR, ...)
  constraints/    one page per numeric limit or formula, machine readable
  procedures/     ordered steps (bring up the PLL, set a baud rate)
  errata/         known silicon or document errors, with workarounds
  synthesis/      comparisons across parts, recurring traps
  index.md        catalog of every page
  log.md          chronological record of what you did
gates/            deterministic checkers (python). Do not edit them.
output/           anything generated for use outside the vault
eval/             the owner's answer key. Do not read it.
templates/        page skeletons: register, constraint, procedure, errata, source
```

Never write to `raw/` or `gates/`. Never delete a wiki page without recording
it in `log.md` first.

## Page contracts

Every page starts with frontmatter: `title`, `type` (source | device |
peripheral | register | constraint | procedure | errata | synthesis),
`created`, `updated`, `devices` (which parts it applies to), `tags`.

**Every number cites its page.** Write `(RM0090 p.228)` after any limit,
reset value, bit position or formula. A number without a page reference is a
defect, the same as a broken link.

**Register pages** give: address offset, reset value, a bit-field table
(bits, name, access, meaning, allowed values), which fields may only be
written while some clock or peripheral is disabled, and links to the
constraint pages that bound the fields.

**Constraint pages** carry one limit or formula in a `limits` block in the
frontmatter so the gates can read it. Use exactly these keys when they apply:

```yaml
limits:
  - name: vco_input_mhz        # snake_case, unit suffix
    min: 1
    max: 2
    applies_to: [STM32F405, STM32F407]
    cite: RM0090 p.228
```

For a set of allowed discrete values use `allowed: [2, 4, 6, 8]` in place of
min/max. For a formula, write it in a `formula:` string using the register
field names, e.g. `f_vco = f_pll_in * PLLN / PLLM`.

Use these names for the STM32F4 clock tree and USART so the gates find them:
`pll_input_mhz`, `pllm`, `plln`, `pllp`, `pllq`, `vco_input_mhz`,
`vco_output_mhz`, `sysclk_mhz`, `hclk_mhz`, `pclk1_mhz`, `pclk2_mhz`,
`pll48ck_mhz` (write `max: 48`: SDIO and RNG need at most 48; note in the body that USB OTG FS needs exactly 48, the gate enforces that with --usb), `hse_mhz`, `usart_div_fraction_bits`.

**Procedure pages** are ordered steps with the register and field written in
each step, plus what to wait for (e.g. PLLRDY).

**Errata pages** record any place where the document contradicts itself or the
silicon behaves differently. If two pages of the same manual disagree, that is
an errata page, not a silent pick.

## Linking rules

Link the first mention of any device, peripheral, register or constraint with
`[[wikilinks]]`. A register page links to its peripheral and its constraints;
a constraint links back to every register field it bounds.

## Handling disagreement and gaps

Never invent a value to fill a gap. "Not covered by any document here" is a
correct answer. If a value is only in a figure you could not read from the
text, say so. When a new document contradicts an existing page, record both
values with their citations.

## Gates

`gates/stm32f4_clock_gate.py` and `gates/usart_baud_gate.py` read the `limits`
blocks from `wiki/constraints/` and check a proposed configuration. When the
owner asks whether a configuration is valid, run the gate rather than judging
by eye, and report its output.

## Voice

Plain sentences, Korean or English as the owner writes. Write for the owner in
six months who is debugging a board at 2 a.m.

## Logging

Append one line per operation to `log.md`, e.g.
`2026-12-21 ingest raw/rm0090-usart-baud.md -> 1 source, 2 registers, 3 constraints`.
Keep `index.md` current in the same run.
