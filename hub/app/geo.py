"""Point-in-municipality and nearest-road lookups, indexed once at startup.

Coordinates in the GeoJSON are WGS84 lon/lat. Distances are measured in metres
on a local equirectangular projection centred on the query point: at county
scale (tens of km) and a 25 m threshold the error is far below a GPS fix.
"""
from __future__ import annotations

import json
import logging
import math
from dataclasses import dataclass
from typing import Any, Dict, List, Optional

import numpy as np
import shapely
from shapely.geometry import Point, box, mapping, shape
from shapely.strtree import STRtree

log = logging.getLogger("hub.geo")

EARTH_RADIUS_M = 6_371_008.8
_M_PER_DEG = math.pi * EARTH_RADIUS_M / 180.0


@dataclass(frozen=True)
class RoadHit:
    name: Optional[str]
    owner_code: Optional[str]
    distance_m: float


def _load_features(path: str) -> List[dict]:
    with open(path, encoding="utf-8") as fh:
        data = json.load(fh)
    if data.get("type") == "FeatureCollection":
        return list(data.get("features") or [])
    if data.get("type") == "Feature":
        return [data]
    raise ValueError(f"{path}: expected a GeoJSON FeatureCollection")


class GeoIndex:
    def __init__(self, municipalities: List[dict], name_prop: str,
                 roads: Optional[List[dict]] = None, owner_prop: str = "owner",
                 road_name_prop: str = "name"):
        self.names: List[str] = []
        geoms = []
        for f in municipalities:
            name = (f.get("properties") or {}).get(name_prop)
            if not name or not f.get("geometry"):
                continue
            g = shape(f["geometry"])
            if not g.is_valid:
                g = g.buffer(0)
            self.names.append(str(name))
            geoms.append(g)
        self.muni_geoms = geoms
        self.muni_tree = STRtree(geoms) if geoms else None

        self.road_geoms = []
        self.road_props: List[tuple] = []
        for f in roads or []:
            geom = f.get("geometry")
            if not geom or geom.get("type") not in ("LineString", "MultiLineString"):
                continue
            props = f.get("properties") or {}
            owner = props.get(owner_prop)
            self.road_geoms.append(shape(geom))
            self.road_props.append((
                str(props.get(road_name_prop)) if props.get(road_name_prop) not in (None, "") else None,
                str(owner).strip() if owner not in (None, "") else None,
            ))
        self.road_tree = STRtree(self.road_geoms) if self.road_geoms else None
        log.info("geo index built", extra={"municipalities": len(self.names), "roads": len(self.road_geoms)})

    @classmethod
    def from_files(cls, municipalities_path: str, name_prop: str, roads_path: Optional[str],
                   owner_prop: str, road_name_prop: str) -> "GeoIndex":
        munis = _load_features(municipalities_path)
        roads = _load_features(roads_path) if roads_path else []
        return cls(munis, name_prop, roads, owner_prop, road_name_prop)

    # -- lookups -----------------------------------------------------------
    def municipality_at(self, lat: float, lng: float) -> Optional[str]:
        if self.muni_tree is None:
            return None
        pt = Point(lng, lat)
        hits = self.muni_tree.query(pt, predicate="intersects")
        if len(hits) == 0:
            return None
        # Shared boundaries: the lowest index wins, deterministically.
        return self.names[int(min(hits))]

    def nearest_road(self, lat: float, lng: float, max_m: float = 25.0) -> Optional[RoadHit]:
        if self.road_tree is None:
            return None
        coslat = max(math.cos(math.radians(lat)), 1e-6)
        dlat = max_m / _M_PER_DEG
        dlng = max_m / (_M_PER_DEG * coslat)
        candidates = self.road_tree.query(box(lng - dlng, lat - dlat, lng + dlng, lat + dlat))
        best: Optional[RoadHit] = None
        origin = Point(0.0, 0.0)

        def project(coords: np.ndarray) -> np.ndarray:
            out = np.empty_like(coords)
            out[:, 0] = (coords[:, 0] - lng) * _M_PER_DEG * coslat
            out[:, 1] = (coords[:, 1] - lat) * _M_PER_DEG
            return out

        for idx in candidates:
            idx = int(idx)
            local = shapely.transform(self.road_geoms[idx], project)
            d = float(local.distance(origin))
            if d <= max_m and (best is None or d < best.distance_m):
                name, owner = self.road_props[idx]
                best = RoadHit(name=name, owner_code=owner, distance_m=round(d, 1))
        return best

    def outlines_geojson(self, status_for: Dict[str, Dict[str, Any]], tolerance_deg: float = 0.0001) -> dict:
        """Simplified municipality outlines (~10 m tolerance) for the map."""
        feats = []
        for name, g in zip(self.names, self.muni_geoms):
            simple = g.simplify(tolerance_deg, preserve_topology=True)
            geo = mapping(simple)
            feats.append({
                "type": "Feature",
                "properties": {"name": name, **(status_for.get(name) or {"status": "unlisted"})},
                "geometry": _round_coords(geo),
            })
        return {"type": "FeatureCollection", "features": feats}


def _round_coords(geo: Any, nd: int = 5) -> Any:
    if isinstance(geo, dict):
        return {k: _round_coords(v, nd) for k, v in geo.items()}
    if isinstance(geo, (list, tuple)):
        if geo and all(isinstance(x, (int, float)) for x in geo):
            return [round(float(x), nd) for x in geo]
        return [_round_coords(x, nd) for x in geo]
    return geo
