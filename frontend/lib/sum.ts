const hex = (bytes: ArrayBuffer | Uint8Array<ArrayBuffer>) => [...new Uint8Array(bytes)].map((b) => b.toString(16).padStart(2, "0")).join("");

/** SHA-256, from the browser when it offers it. It doesn't on a page that came over plain HTTP, like the app's on the same Wi-Fi. */
export async function sum(data: Uint8Array<ArrayBuffer>) {
  return globalThis.crypto?.subtle ? hex(await crypto.subtle.digest("SHA-256", data)) : hex(sha256(data));
}

/** The fractions of the square or cube roots of the first primes, which SHA-256 is built on. */
function roots(count: number, power: number) {
  const out: number[] = [];
  for (let n = 2; out.length < count; n++) {
    let prime = true;
    for (let d = 2; d * d <= n; d++) if (n % d === 0) prime = false;
    if (prime) out.push(((n ** power % 1) * 2 ** 32) | 0);
  }
  return out;
}

const START = roots(8, 1 / 2);
const K = Int32Array.from(roots(64, 1 / 3));

const W = new Int32Array(64);

/** Mixes whole blocks into the state. Written plainly, because on the same Wi-Fi it runs over every byte of every photo. */
function mix(state: Int32Array, data: DataView, length: number) {
  const w = W;
  const k = K;
  let h0 = state[0], h1 = state[1], h2 = state[2], h3 = state[3], h4 = state[4], h5 = state[5], h6 = state[6], h7 = state[7];
  for (let at = 0; at < length; at += 64) {
    for (let i = 0; i < 16; i++) w[i] = data.getInt32(at + (i << 2));
    for (let i = 16; i < 64; i++) {
      const x = w[i - 15];
      const y = w[i - 2];
      w[i] = (w[i - 16] + w[i - 7] + (((x >>> 7) | (x << 25)) ^ ((x >>> 18) | (x << 14)) ^ (x >>> 3)) + (((y >>> 17) | (y << 15)) ^ ((y >>> 19) | (y << 13)) ^ (y >>> 10))) | 0;
    }
    let a = h0, b = h1, c = h2, d = h3, e = h4, f = h5, g = h6, h = h7;
    for (let i = 0; i < 64; i++) {
      const x = (h + (((e >>> 6) | (e << 26)) ^ ((e >>> 11) | (e << 21)) ^ ((e >>> 25) | (e << 7))) + ((e & f) ^ (~e & g)) + k[i] + w[i]) | 0;
      const y = ((((a >>> 2) | (a << 30)) ^ ((a >>> 13) | (a << 19)) ^ ((a >>> 22) | (a << 10))) + ((a & b) ^ (a & c) ^ (b & c))) | 0;
      h = g;
      g = f;
      f = e;
      e = (d + x) | 0;
      d = c;
      c = b;
      b = a;
      a = (x + y) | 0;
    }
    h0 = (h0 + a) | 0;
    h1 = (h1 + b) | 0;
    h2 = (h2 + c) | 0;
    h3 = (h3 + d) | 0;
    h4 = (h4 + e) | 0;
    h5 = (h5 + f) | 0;
    h6 = (h6 + g) | 0;
    h7 = (h7 + h) | 0;
  }
  state.set([h0, h1, h2, h3, h4, h5, h6, h7]);
}

export function sha256(data: Uint8Array) {
  const state = Int32Array.from(START);
  const whole = data.length - (data.length % 64);
  mix(state, new DataView(data.buffer, data.byteOffset, data.length), whole);
  // What's left, a mark, and the length in bits.
  const rest = data.subarray(whole);
  const end = new Uint8Array(rest.length < 56 ? 64 : 128);
  end.set(rest);
  end[rest.length] = 0x80;
  const view = new DataView(end.buffer);
  view.setUint32(end.length - 8, Math.floor(data.length / 2 ** 29));
  view.setUint32(end.length - 4, data.length << 3);
  mix(state, view, end.length);
  const out = new DataView(new ArrayBuffer(32));
  state.forEach((v, i) => out.setInt32(i * 4, v));
  return new Uint8Array(out.buffer);
}
