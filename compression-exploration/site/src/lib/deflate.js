// Real DEFLATE sizes in the browser via the Compression Streams API.
export async function deflateSize(bytes) {
  if (typeof CompressionStream === 'undefined') return NaN
  const cs = new CompressionStream('deflate-raw')
  const stream = new Blob([bytes]).stream().pipeThrough(cs)
  const buf = await new Response(stream).arrayBuffer()
  return buf.byteLength
}

/** Byte shuffle: transpose an array of `size`-byte elements into byte planes. */
export function byteShuffle(bytes, size) {
  const n = bytes.length / size
  const out = new Uint8Array(bytes.length)
  for (let i = 0; i < n; i++) for (let b = 0; b < size; b++) out[b * n + i] = bytes[i * size + b]
  return out
}

/** Bit shuffle: transpose into bit planes (bitshuffle's layout without its 8-element blocking). */
export function bitShuffle(bytes, size) {
  const n = bytes.length / size
  const nbits = size * 8
  const out = new Uint8Array(Math.ceil((n * nbits) / 8))
  let o = 0
  for (let bit = 0; bit < nbits; bit++) {
    const byte = bit >> 3, sh = bit & 7
    for (let i = 0; i < n; i++, o++) if ((bytes[i * size + byte] >> sh) & 1) out[o >> 3] |= 1 << (o & 7)
  }
  return out
}
