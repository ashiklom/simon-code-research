// Small geodesy helpers shared by the viewer pages.
const A = 6378137, E2 = 0.00669438002290
export function metresPerDegree(lat) {
  const s = Math.sin((lat * Math.PI) / 180), w = Math.sqrt(1 - E2 * s * s)
  return { lon: ((Math.PI / 180) * A * Math.cos((lat * Math.PI) / 180)) / w, lat: ((Math.PI / 180) * A * (1 - E2)) / (w * w * w) }
}
// lon/lat -> metres east/north of the origin (good to a few cm over the ~3 km campus)
export function makeLocal(origin) {
  const m = metresPerDegree(origin.lat)
  return {
    toLocal: (lon, lat) => [(lon - origin.lon) * m.lon, (lat - origin.lat) * m.lat],
    toLonLat: (x, y) => [origin.lon + x / m.lon, origin.lat + y / m.lat],
  }
}
export const tileX = (lon, z) => ((lon + 180) / 360) * 2 ** z
export const tileY = (lat, z) => ((1 - Math.asinh(Math.tan((lat * Math.PI) / 180)) / Math.PI) / 2) * 2 ** z
export const tileLon = (x, z) => (x / 2 ** z) * 360 - 180
export const tileLat = (y, z) => (Math.atan(Math.sinh(Math.PI * (1 - (2 * y) / 2 ** z))) * 180) / Math.PI

// Footprint lookup: which polygon (by fid) contains a lon/lat, or lies within `tol` metres.
// Used where a framework cannot report which feature inside a tile was clicked.
export function footprintIndex(geojson) {
  const feats = geojson.features.map((f) => {
    const polys = f.geometry.type === 'Polygon' ? [f.geometry.coordinates] : f.geometry.coordinates
    let x0 = 180, y0 = 90, x1 = -180, y1 = -90
    for (const p of polys) for (const [x, y] of p[0]) { x0 = Math.min(x0, x); x1 = Math.max(x1, x); y0 = Math.min(y0, y); y1 = Math.max(y1, y) }
    return { fid: f.properties.fid, h: f.properties.height_m, polys, bbox: [x0, y0, x1, y1] }
  })
  const inRing = (r, x, y) => {
    let c = false
    for (let i = 0, j = r.length - 1; i < r.length; j = i++) {
      if ((r[i][1] > y) !== (r[j][1] > y) && x < ((r[j][0] - r[i][0]) * (y - r[i][1])) / (r[j][1] - r[i][1]) + r[i][0]) c = !c
    }
    return c
  }
  const inPoly = (p, x, y) => inRing(p[0], x, y) && !p.slice(1).some((h) => inRing(h, x, y))
  return (lon, lat, tol = 2.5) => {
    const m = metresPerDegree(lat), dx = tol / m.lon, dy = tol / m.lat
    let best = null, bestD = Infinity
    for (const f of feats) {
      if (lon < f.bbox[0] - dx || lon > f.bbox[2] + dx || lat < f.bbox[1] - dy || lat > f.bbox[3] + dy) continue
      for (const p of f.polys) {
        if (inPoly(p, lon, lat)) return f.fid
        for (const r of p) for (let i = 0; i < r.length - 1; i++) {
          const ax = (r[i][0] - lon) * m.lon, ay = (r[i][1] - lat) * m.lat, bx = (r[i + 1][0] - lon) * m.lon, by = (r[i + 1][1] - lat) * m.lat
          const ex = bx - ax, ey = by - ay, t = Math.max(0, Math.min(1, -(ax * ex + ay * ey) / (ex * ex + ey * ey || 1)))
          const d = Math.hypot(ax + t * ex, ay + t * ey)
          if (d < bestD) { bestD = d; best = f.fid }
        }
      }
    }
    return bestD <= tol ? best : null
  }
}
