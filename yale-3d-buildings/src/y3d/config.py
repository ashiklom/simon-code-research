"""Shared constants and paths."""
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
DATA = ROOT / "data"
RAW = DATA / "raw"
WORK = DATA / "work"
RESULTS = ROOT / "results"
SITE_DATA = ROOT / "site" / "public" / "data"

# Main New Haven campus: central, Science Hill, Divinity, medical (lon/lat, WGS84)
BBOX = (-72.942, 41.298, -72.914, 41.326)
CRS_M = "EPSG:6347"  # NAD83(2011) / UTM 18N, metres: working CRS
CRS_CT = "EPSG:6434"  # NAD83(2011) / Connecticut (ftUS): native CRS of state data
FT = 0.3048006096012192  # US survey foot in metres

# Local origin for web models (centre of bbox); meshes are stored in local ENU metres
ORIGIN_LON = (BBOX[0] + BBOX[2]) / 2
ORIGIN_LAT = (BBOX[1] + BBOX[3]) / 2

CT_SVC = "https://services3.arcgis.com/3FL1kr7L4LvwA2Kb/arcgis/rest/services"
SOURCES = {
    "ct": {
        "title": "CT GIS Office: 2023 Connecticut Buildings",
        "url": f"{CT_SVC}/CT_Buildings/FeatureServer/0",
        "license": "CC0 (public domain)",
        "vintage": "2023 (lidar-derived, Dewberry)",
    },
    "ct2d": {
        "title": "CT GIS Office: 2D Building Footprints (with town/county)",
        "url": f"{CT_SVC}/2D_Building_Footprints/FeatureServer/0",
        "license": "CC0 (public domain)",
        "vintage": "2023",
    },
    "ct3d": {
        "title": "CT GIS Office: 2023 3D Buildings (Block 3 file geodatabase, CT ECO)",
        "url": "https://cteco.uconn.edu/download/buildings/2023/CT_3D_Buildings_Block3_2023.zip",
        "license": "public domain (no restrictions)",
        "vintage": "2023 (lidar-derived, Dewberry)",
    },
    "yale": {
        "title": "Yale University: Yale_Buildings (ArcGIS Online)",
        "url": "https://services1.arcgis.com/7uJv7I3kgh2y7Pe0/arcgis/rest/services/Yale_Buildings/FeatureServer/0",
        "license": "not stated (public layer)",
        "vintage": "edited 2022",
    },
    "usa": {
        "title": "FEMA / ORNL USA Structures",
        "url": "https://services2.arcgis.com/FiaPA4ga0iQKduv3/arcgis/rest/services/USA_Structures_View/FeatureServer/0",
        "license": "CC-BY-4.0",
        "vintage": "heights from NGA 2012; footprints refreshed by ORNL",
    },
    "nh3d": {
        "title": "City of New Haven: 3D Buildings (multipatch roof segments)",
        "url": "https://services6.arcgis.com/AWSPcxcHO7OnZlnu/arcgis/rest/services/New_Haven_3D_Buildings/FeatureServer/0",
        "license": "not stated (public layer)",
        "vintage": "2021 (likely from 2016 lidar)",
    },
    "ms": {
        "title": "Microsoft Global ML Building Footprints",
        "url": "https://minedbuildings.z5.web.core.windows.net/global-buildings/dataset-links.csv",
        "license": "ODbL",
        "vintage": "release 2026-02-03",
        "quadkey": "030233222",
    },
    "overture": {
        "title": "Overture Maps buildings",
        "url": "s3://overturemaps-us-west-2/release/2026-11-18.0/theme=buildings",
        "license": "ODbL (OSM-derived) / CDLA-Permissive / public domain, per feature",
        "vintage": "release 2026-11-18.0",
    },
    "osm": {
        "title": "OpenStreetMap",
        "url": "https://api.openstreetmap.org/api/0.6/map",
        "license": "ODbL",
        "vintage": "live at download time",
    },
    "lidar": {
        "title": "Connecticut 2023 statewide QL1 lidar (CT ECO tiles)",
        "url": "https://cteco.uconn.edu/download/LAZ/2023/tiles/",
        "index": "https://services.arcgis.com/QCty4ZXRXx9qyVVL/arcgis/rest/services/Connecticut_download_links_2024/FeatureServer/0",
        "license": "public domain",
        "vintage": "flown 2023-03-22 to 2023-05-07",
    },
}
