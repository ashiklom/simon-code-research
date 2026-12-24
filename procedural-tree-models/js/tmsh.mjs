// Tiny mesh container shared by the JS, Python and L-Py workers: u32 header length, JSON header, raw arrays.
import { writeFileSync } from 'node:fs';
const T = [[Float32Array, 'f4'], [Uint32Array, 'u4'], [Uint8Array, 'u1']];
export function writeTmsh(path, arrays, meta) {
  const list = [], parts = []; let off = 0;
  for (const [name, [arr, width]] of Object.entries(arrays)) {
    if (!arr) continue;
    const dtype = T.find(([C]) => arr instanceof C)[1];
    list.push({ name, dtype, shape: [arr.length / width, width], offset: off });
    parts.push(Buffer.from(arr.buffer, arr.byteOffset, arr.byteLength)); off += arr.byteLength;
  }
  let head = Buffer.from(JSON.stringify({ ...meta, arrays: list }));
  head = Buffer.concat([head, Buffer.alloc((4 - (head.length % 4)) % 4, 32)]);
  const n = Buffer.alloc(4); n.writeUInt32LE(head.length);
  writeFileSync(path, Buffer.concat([n, head, ...parts]));
}
