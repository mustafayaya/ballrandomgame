const UNITS = ['', 'K', 'M', 'B', 'T', 'Qa', 'Qi', 'Sx', 'Sp', 'Oc', 'No', 'Dc'];

export function num(n) {
  if (!Number.isFinite(n)) return '∞';
  if (n < 1000) return trim(n, n < 100 ? 2 : 0);
  let e = Math.min(Math.floor(Math.log10(n) / 3), UNITS.length);
  if (e >= UNITS.length) return n.toExponential(2).replace('e+', 'e');
  let v = n / 1000 ** e;
  if (v >= 999.995 && e + 1 < UNITS.length) { v = 1; e++; }
  return trim(Math.floor(v * 100) / 100, v < 10 ? 2 : v < 100 ? 1 : 0) + UNITS[e];
}

const trim = (n, digits) => String(+n.toFixed(digits));
export const roman = (n) => ['0', 'I', 'II', 'III', 'IV'][n] ?? String(n);

export function value(n, kind) {
  switch (kind) {
    case 'mult': return num(n) + 'x';
    case 'sec': return trim(n, 2) + 's';
    case 'pct': return trim(n * 100, 1) + '%';
    case 'xp': return num(n) + ' XP';
    case 'plus': return '+' + num(n);
    case 'tier': return 'Tier ' + roman(n);
    case 'onoff': return n ? 'On' : 'Off';
    default: return num(n);
  }
}

export function duration(s) {
  if (s < 60) return Math.ceil(s) + 's';
  if (s < 3600) return Math.floor(s / 60) + 'm';
  return Math.floor(s / 3600) + 'h ' + Math.floor((s % 3600) / 60) + 'm';
}
