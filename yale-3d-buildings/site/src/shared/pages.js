export const PAGES = [
  ['cesium', 'CesiumJS'], ['deckgl', 'deck.gl'], ['maplibre', 'MapLibre'], ['three', 'Three.js'],
  ['arcgis', 'ArcGIS SDK'], ['giro3d', 'Giro3D'],
]

// Basemap choice, shared by every viewer page (kept in this browser; changing it reloads the page).
// "aerial" is Connecticut's 2023 statewide orthoimagery (3 inch, flown with the lidar), served as
// Web Mercator tiles by CT ECO.
const AERIAL = 'https://cteco.uconn.edu/ctraster/rest/services/images/Ortho_2023_tiled/ImageServer/tile'
export const BASEMAPS = {
  streets: { label: 'Streets (OpenStreetMap)', xyz: (z, x, y) => `https://tile.openstreetmap.org/${z}/${x}/${y}.png`, template: 'https://tile.openstreetmap.org/{z}/{x}/{y}.png', credit: '© OpenStreetMap contributors', maxZoom: 19 },
  aerial: { label: '2023 aerial photo (CT ECO)', xyz: (z, x, y) => `${AERIAL}/${z}/${y}/${x}`, template: `${AERIAL}/{z}/{y}/{x}`, credit: 'Imagery: State of Connecticut 2023, CT ECO', maxZoom: 21 },
}
export function basemapId() {
  const h = new URLSearchParams(location.hash.slice(1)).get('b')
  const v = h || localStorage.getItem('y3d-basemap')
  return BASEMAPS[v] ? v : 'streets'
}

// Site data: a pinned, content-hashed version on S3/CloudFront in production builds
// (site/.env.production), ./data (site/public/data, written by the pipeline) otherwise.
// The I3S copies stay next to the site: I3S clients ask for folder URLs, which need a host that
// serves a folder's index.html (GitHub Pages does, S3/CloudFront does not).
export const DATA = (import.meta.env.VITE_DATA_BASE || './data').replace(/\/$/, '')
export const I3S = './data/i3s'
