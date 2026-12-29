// Small QR code generator: text -> SVG, no internet or library needed.
// Byte mode, error correction level M, versions 1-10 (up to 213 characters), automatic mask choice.
// Originally written for Holiday Character Studio's phone-remote panel; reused by RetroTap for LAN controller pairing.
(function (global) {
  'use strict';
  const ECC_M = [null, [10, 1], [16, 1], [26, 1], [18, 2], [24, 2], [16, 4], [18, 4], [22, 4], [22, 5], [26, 5]]; // [EC codewords per block, blocks]
  const TOTAL = [0, 26, 44, 70, 100, 134, 172, 196, 242, 292, 346];                                                // all codewords per version
  const ALIGN = [null, [], [6, 18], [6, 22], [6, 26], [6, 30], [6, 34], [6, 22, 38], [6, 24, 42], [6, 26, 46], [6, 28, 50]];

  // Arithmetic in GF(256) for the Reed-Solomon error correction.
  const EXP = new Array(512), LOG = new Array(256);
  for (let i = 0, x = 1; i < 255; i++) { EXP[i] = x; LOG[x] = i; x <<= 1; if (x & 256) x ^= 0x11d; }
  for (let i = 255; i < 512; i++) EXP[i] = EXP[i - 255];
  const mul = (a, b) => (a && b ? EXP[LOG[a] + LOG[b]] : 0);
  function generator(n) {
    let p = [1];
    for (let i = 0; i < n; i++) {
      const q = new Array(p.length + 1).fill(0);
      for (let j = 0; j < p.length; j++) { q[j] ^= p[j]; q[j + 1] ^= mul(p[j], EXP[i]); }
      p = q;
    }
    return p;
  }
  function remainder(data, gen) {
    const n = gen.length - 1, r = new Array(n).fill(0);
    for (const b of data) {
      const f = b ^ r.shift(); r.push(0);
      for (let i = 0; i < n; i++) r[i] ^= mul(gen[i + 1], f);
    }
    return r;
  }
  const bit = (v, i) => ((v >>> i) & 1) === 1;

  function utf8(text) { return Array.from(new TextEncoder().encode(String(text))); }

  function codewords(bytes, version) {
    const [eccLen, blocks] = ECC_M[version], dataCap = TOTAL[version] - eccLen * blocks, bits = [];
    const put = (v, n) => { for (let i = n - 1; i >= 0; i--) bits.push((v >>> i) & 1); };
    put(4, 4); put(bytes.length, version < 10 ? 8 : 16);
    for (const b of bytes) put(b, 8);
    put(0, Math.min(4, dataCap * 8 - bits.length));
    while (bits.length % 8) bits.push(0);
    const data = [];
    for (let i = 0; i < bits.length; i += 8) data.push(parseInt(bits.slice(i, i + 8).join(''), 2));
    for (let pad = 0xec; data.length < dataCap; pad ^= 0xec ^ 0x11) data.push(pad);
    // split into blocks, add error correction to each, then interleave
    const shortLen = Math.floor(dataCap / blocks), longCount = dataCap % blocks, gen = generator(eccLen), parts = [];
    for (let i = 0, at = 0; i < blocks; i++) {
      const len = shortLen + (i >= blocks - longCount ? 1 : 0), d = data.slice(at, at + len); at += len;
      parts.push({ d, e: remainder(d, gen) });
    }
    const out = [];
    for (let i = 0; i <= shortLen; i++) for (const p of parts) if (i < p.d.length) out.push(p.d[i]);
    for (let i = 0; i < eccLen; i++) for (const p of parts) out.push(p.e[i]);
    return out;
  }

  function build(bytes) {
    let version = 1;
    while (version <= 10 && bytes.length + (version < 10 ? 2 : 3) > TOTAL[version] - ECC_M[version][0] * ECC_M[version][1]) version++;
    if (version > 10) throw new Error('Text too long for the QR code');
    const size = 17 + version * 4, mod = [], fn = [];
    for (let y = 0; y < size; y++) { mod.push(new Array(size).fill(false)); fn.push(new Array(size).fill(false)); }
    const setFn = (x, y, v) => { if (x >= 0 && y >= 0 && x < size && y < size) { mod[y][x] = v; fn[y][x] = true; } };
    for (let i = 0; i < size; i++) { setFn(6, i, i % 2 === 0); setFn(i, 6, i % 2 === 0); }
    for (const [cx, cy] of [[3, 3], [size - 4, 3], [3, size - 4]])
      for (let dy = -4; dy <= 4; dy++) for (let dx = -4; dx <= 4; dx++) { const d = Math.max(Math.abs(dx), Math.abs(dy)); setFn(cx + dx, cy + dy, d !== 2 && d !== 4); }
    const pos = ALIGN[version], last = pos.length - 1;
    for (let i = 0; i < pos.length; i++) for (let j = 0; j < pos.length; j++) {
      if ((i === 0 && j === 0) || (i === 0 && j === last) || (i === last && j === 0)) continue;
      for (let dy = -2; dy <= 2; dy++) for (let dx = -2; dx <= 2; dx++) setFn(pos[i] + dx, pos[j] + dy, Math.max(Math.abs(dx), Math.abs(dy)) !== 1);
    }
    const drawFormat = mask => {
      const data = mask; let rem = data;               // error level M has indicator bits 00
      for (let i = 0; i < 10; i++) rem = (rem << 1) ^ ((rem >>> 9) * 0x537);
      const bits = ((data << 10) | rem) ^ 0x5412;
      for (let i = 0; i <= 5; i++) setFn(8, i, bit(bits, i));
      setFn(8, 7, bit(bits, 6)); setFn(8, 8, bit(bits, 7)); setFn(7, 8, bit(bits, 8));
      for (let i = 9; i < 15; i++) setFn(14 - i, 8, bit(bits, i));
      for (let i = 0; i < 8; i++) setFn(size - 1 - i, 8, bit(bits, i));
      for (let i = 8; i < 15; i++) setFn(8, size - 15 + i, bit(bits, i));
      setFn(8, size - 8, true);
    };
    drawFormat(0);
    if (version >= 7) {
      let rem = version;
      for (let i = 0; i < 12; i++) rem = (rem << 1) ^ ((rem >>> 11) * 0x1f25);
      const bits = (version << 12) | rem;
      for (let i = 0; i < 18; i++) { const a = size - 11 + (i % 3), b = Math.floor(i / 3); setFn(a, b, bit(bits, i)); setFn(b, a, bit(bits, i)); }
    }
    // place the data bits in the zigzag order
    const data = codewords(bytes, version);
    let n = 0;
    for (let right = size - 1; right >= 1; right -= 2) {
      if (right === 6) right = 5;
      for (let vert = 0; vert < size; vert++) for (let j = 0; j < 2; j++) {
        const x = right - j, y = ((right + 1) & 2) === 0 ? size - 1 - vert : vert;
        if (!fn[y][x] && n < data.length * 8) { mod[y][x] = bit(data[n >>> 3], 7 - (n & 7)); n++; }
      }
    }
    const maskFn = [(x, y) => (x + y) % 2 === 0, (x, y) => y % 2 === 0, (x, y) => x % 3 === 0, (x, y) => (x + y) % 3 === 0,
      (x, y) => (Math.floor(x / 3) + Math.floor(y / 2)) % 2 === 0, (x, y) => ((x * y) % 2) + ((x * y) % 3) === 0,
      (x, y) => (((x * y) % 2) + ((x * y) % 3)) % 2 === 0, (x, y) => (((x + y) % 2) + ((x * y) % 3)) % 2 === 0];
    const apply = m => { for (let y = 0; y < size; y++) for (let x = 0; x < size; x++) if (!fn[y][x] && maskFn[m](x, y)) mod[y][x] = !mod[y][x]; };
    const penalty = () => {
      let p = 0;
      const line = get => {
        let run = 1, hist = [];
        for (let i = 1; i <= size; i++) {
          if (i < size && get(i) === get(i - 1)) run++; else { if (run >= 5) p += 3 + (run - 5); run = 1; }
        }
        let s = ''; for (let i = 0; i < size; i++) s += get(i) ? '1' : '0';
        const m = s.match(/10111010000|00001011101/g); if (m) p += 40 * m.length;
      };
      for (let y = 0; y < size; y++) line(i => mod[y][i]);
      for (let x = 0; x < size; x++) line(i => mod[i][x]);
      for (let y = 0; y < size - 1; y++) for (let x = 0; x < size - 1; x++) if (mod[y][x] === mod[y][x + 1] && mod[y][x] === mod[y + 1][x] && mod[y][x] === mod[y + 1][x + 1]) p += 3;
      let dark = 0; for (const r of mod) for (const v of r) if (v) dark++;
      p += Math.floor(Math.abs(dark * 20 - size * size * 10) / (size * size)) * 10;
      return p;
    };
    let best = 0, bestScore = Infinity;
    for (let m = 0; m < 8; m++) { apply(m); drawFormat(m); const s = penalty(); if (s < bestScore) { bestScore = s; best = m; } apply(m); }
    apply(best); drawFormat(best);
    return { size, get: (x, y) => mod[y][x] };
  }

  // text -> {size, get(x, y)}
  function encode(text) { return build(utf8(text)); }
  // text -> SVG markup (dark squares on a white background with the required quiet zone)
  function svg(text, px) {
    const q = encode(text), border = 4, dim = q.size + border * 2;
    let d = '';
    for (let y = 0; y < q.size; y++) for (let x = 0; x < q.size; x++) if (q.get(x, y)) d += 'M' + (x + border) + ' ' + (y + border) + 'h1v1h-1z';
    return '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 ' + dim + ' ' + dim + '" width="' + (px || 180) + '" height="' + (px || 180) +
      '" shape-rendering="crispEdges" role="img" aria-label="QR code"><rect width="100%" height="100%" fill="#fff"/><path d="' + d + '" fill="#000"/></svg>';
  }
  global.HCSQR = { encode, svg };
})(typeof window !== 'undefined' ? window : globalThis);
