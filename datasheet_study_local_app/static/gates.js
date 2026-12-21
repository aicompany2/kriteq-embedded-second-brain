// Deterministic checkers. They read limits from the wiki's constraint pages
// (frontmatter `limits:` blocks) and fail closed when a limit is missing.
// Same logic as gates/*.py in the template repository.

const fmt = v => (Math.round(v * 1000) / 1000).toString();

export function check(name, value, limits, exact) {
  const l = limits[name];
  if (!l) return {status: "MISSING", msg: `${name} = ${fmt(value)}: 위키에 이 한계가 없습니다 (검사 불가, 실패로 처리)`};
  let ok, rule;
  if (Array.isArray(l.allowed)) {
    ok = l.allowed.map(Number).includes(value);
    rule = `allowed [${l.allowed.join(", ")}]`;
  } else {
    const lo = l.min ?? -Infinity, hi = l.max ?? Infinity;
    ok = value >= lo - 1e-9 && value <= hi + 1e-9;
    rule = `${l.min ?? "-inf"} .. ${l.max ?? "inf"}`;
  }
  if (exact !== undefined && exact !== null) {
    ok = ok && Math.abs(value - exact) < 1e-6;
    rule += `, must equal ${exact}`;
  }
  return {status: ok ? "PASS" : "FAIL", msg: `${name} = ${fmt(value)} (${rule}) [${l.cite || "출처 없음"}]`, page: l._page};
}

export function clockGate(a, limits) {
  const vin = a.hse / a.m, vout = vin * a.n, sys = vout / a.p, p48 = vout / a.q;
  const hclk = sys / a.ahb, pc1 = hclk / a.apb1, pc2 = hclk / a.apb2;
  const results = [
    check("hse_mhz", a.hse, limits), check("pllm", a.m, limits), check("plln", a.n, limits),
    check("pllp", a.p, limits), check("pllq", a.q, limits),
    check("vco_input_mhz", vin, limits), check("vco_output_mhz", vout, limits),
    check("sysclk_mhz", sys, limits), check("hclk_mhz", hclk, limits),
    check("pclk1_mhz", pc1, limits), check("pclk2_mhz", pc2, limits),
    check("pll48ck_mhz", p48, limits, a.usb ? 48 : undefined),
  ];
  return {results, derived: {vco_in: vin, vco_out: vout, sysclk: sys, pll48ck: p48, hclk, pclk1: pc1, pclk2: pc2}};
}

export function brrFor(pclkHz, baud, over8, fracBits) {
  const div = pclkHz / (8 * (2 - over8) * baud);
  const scale = 1 << fracBits;
  let mant = Math.floor(div);
  let frac = Math.round((div - mant) * scale);
  if (frac === scale) { mant += 1; frac = 0; }   // carry into the mantissa
  const brr = (mant << 4) | frac;
  const actual = pclkHz / (8 * (2 - over8) * (mant + frac / scale));
  return {div, mant, frac, brr, actual};
}

export function baudGate(a, limits) {
  const lim = limits.usart_div_fraction_bits;
  if (!lim) return {results: [{status: "MISSING", msg: "usart_div_fraction_bits: 위키에 없어 BRR을 계산할 수 없습니다"}]};
  const fb = lim[a.over8 ? "over8_1" : "over8_0"] ?? lim.value ?? (lim.allowed && lim.allowed.length === 2 ? (a.over8 ? Math.min(...lim.allowed) : Math.max(...lim.allowed)) : undefined);
  if (fb === undefined) return {results: [{status: "MISSING", msg: `OVER8=${a.over8}일 때 fraction bit 수가 위키에 없습니다`}]};
  const r = brrFor(a.pclk * 1e6, a.baud, a.over8, Number(fb));
  const err = (r.actual - a.baud) / a.baud * 100;
  const results = [];
  results.push({status: Math.abs(err) <= 2 ? "PASS" : "FAIL", msg: `baud error ${err >= 0 ? "+" : ""}${err.toFixed(3)}% (2% 이내여야 함)`});
  if (a.brr !== undefined && a.brr !== null && !Number.isNaN(a.brr)) {
    results.push(a.brr === r.brr
      ? {status: "PASS", msg: `proposed BRR 0x${a.brr.toString(16).toUpperCase()} matches`}
      : {status: "FAIL", msg: `proposed BRR 0x${a.brr.toString(16).toUpperCase()} != computed 0x${r.brr.toString(16).toUpperCase()}`});
  }
  return {results, derived: {fraction_bits: fb, cite: lim.cite, ...r, err}};
}

export const verdict = results => {
  const bad = results.filter(r => r.status !== "PASS").length;
  return bad ? `REJECT (${bad} problem(s))` : "PASS";
};
