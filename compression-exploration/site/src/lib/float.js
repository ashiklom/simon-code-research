// float32 bit manipulation helpers (lossy "rounding" family).
const f32 = new Float32Array(1)
const u32 = new Uint32Array(f32.buffer)

export const toBits = (x) => { f32[0] = x; return u32[0] }
export const fromBits = (b) => { u32[0] = b >>> 0; return f32[0] }
export const bitString = (x) => toBits(x).toString(2).padStart(32, '0')

const MBITS = 23

export function shave(x, keep) {
  if (keep >= MBITS) return Math.fround(x)
  const mask = (~((1 << (MBITS - keep)) - 1)) >>> 0
  return fromBits(toBits(x) & mask)
}
export function setbits(x, keep) {
  if (keep >= MBITS) return Math.fround(x)
  return fromBits(toBits(x) | ((1 << (MBITS - keep)) - 1))
}
/** IEEE round-to-nearest-even on the mantissa (numcodecs BitRound / xbitinfo). */
export function bitround(x, keep) {
  if (keep >= MBITS) return Math.fround(x)
  const drop = MBITS - keep
  const b = toBits(x)
  const half = 2 ** (drop - 1)
  const mask = (~((1 << drop) - 1)) >>> 0
  return fromBits(((b + half - 1 + ((b >>> drop) & 1)) & mask) >>> 0)
}
/** BitGroom: alternately shave and set (by element index) to cancel bias. */
export const bitgroom = (x, keep, i) => (i % 2 === 0 ? shave(x, keep) : setbits(x, keep))

/** Bits of mantissa needed to preserve `nsd` decimal significant digits (BitGroom/BitRound in NCO use this). */
export const keepbitsForNSD = (nsd) => Math.ceil(nsd * Math.log2(10)) + 1

/** Granular BitRound: per-value quantum = largest power of two ≤ 10^(e10 - nsd), then round. */
export function granularBitround(x, nsd) {
  if (x === 0 || !isFinite(x)) return x
  const e10 = Math.floor(Math.log10(Math.abs(x))) + 1
  const qpow = Math.floor(Math.log2(10 ** (e10 - nsd)))
  const e2 = Math.floor(Math.log2(Math.abs(x)))
  const keep = Math.max(0, Math.min(MBITS, e2 - qpow))
  return { value: bitround(x, keep), keep }
}
/** DigitRound: like GBR but estimates the decimal exponent from the binary exponent (cheap, approximate). */
export function digitround(x, nsd) {
  if (x === 0 || !isFinite(x)) return x
  const e2 = Math.floor(Math.log2(Math.abs(x))) + 1
  const e10 = Math.ceil(e2 * Math.log10(2)) // may overshoot by one digit
  const qpow = Math.floor(Math.log2(10 ** (e10 - nsd)))
  const keep = Math.max(0, Math.min(MBITS, e2 - 1 - qpow))
  // DigitRound rounds the dropped bits to the middle of the quantization interval
  const drop = MBITS - keep
  if (drop <= 0) return { value: Math.fround(x), keep }
  const b = toBits(x)
  const mask = (~((1 << drop) - 1)) >>> 0
  const v = fromBits(((b & mask) | (1 << (drop - 1))) >>> 0)
  return { value: v, keep }
}
/** numcodecs Quantize(digits): absolute rounding to a power-of-two step ≤ 10^-digits. */
export function quantizeDigits(x, digits) {
  const bits = Math.ceil(Math.log2(10 ** digits))
  const scale = 2 ** bits
  return Math.fround(Math.round(x * scale) / scale)
}
