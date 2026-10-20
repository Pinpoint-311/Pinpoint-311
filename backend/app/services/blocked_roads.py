"""The roads other agencies look after, as map lines, cut at the town line.

Two uses:

  * the redirect statistics map draws them faintly under the pins, so a cluster
    of redirects reads against the road that caused them;
  * the road picker's preview (`/roads/geometry`) is clipped the same way. Road
    data is loaded for a box around the town, not its outline, so a county road
    was drawn far past the town line in the preview.

What counts as blocked is read exactly the way the router reads it: each
road-based category's agencies (road_matching.jurisdictions_from_config), the
segments a clerk switched off (excluded_segments) and trimmed (segment_trims),
and "Road (A to B)" entries resolved to the stretch between their cross streets
(road_limits.resolve_limits), falling back to the whole road as routing does.
The same road blocked for several categories becomes one line per agency.
"""

from __future__ import annotations

import json
import logging
from typing import Any, Dict, List, Optional, Tuple

from sqlalchemy import select, text

logger = logging.getLogger(__name__)

# Roads that run along the town line stay visible instead of being cut in half.
TOWN_MARGIN_M = 30

_CLIP_SQL = text(
    "SELECT encode(ST_AsEWKB(ST_Buffer(CAST(ST_GeomFromEWKB(decode(CAST(:inner AS text), 'hex')) "
    "AS geography), CAST(:m AS float8))::geometry), 'hex')"
)

_ENTRY_SQL = text(
    "WITH t AS (SELECT key AS fid, CAST(value->>0 AS float8) AS s, CAST(value->>1 AS float8) AS e "
    "           FROM jsonb_each(CAST(:trims AS jsonb))) "
    "SELECT ST_AsGeoJSON(ST_Union(CASE WHEN t.fid IS NOT NULL AND GeometryType(r.geom) = 'LINESTRING' "
    "       THEN ST_LineSubstring(r.geom, LEAST(t.s, t.e), GREATEST(t.s, t.e)) ELSE r.geom END)) "
    "FROM road_segments r LEFT JOIN t ON t.fid = r.source_feature_id "
    "WHERE (r.name = ANY(CAST(:names AS text[])) OR r.ref = ANY(CAST(:refs AS text[]))) "
    "AND NOT (COALESCE(r.source_feature_id, '') = ANY(CAST(:excluded AS text[])))"
)

_MERGE_SQL = text(
    "SELECT ST_AsGeoJSON(ST_SimplifyPreserveTopology(ST_LineMerge(ST_CollectionExtract(ST_Union(ARRAY("
    "  SELECT ST_SetSRID(ST_GeomFromGeoJSON(g), 4326) FROM unnest(CAST(:geoms AS text[])) AS g"
    ")), 2)), 0.00001))"
)

# ST_CoveredBy first, as gis_layers does: the GEOS in the PostGIS image (3.9.0)
# intersects a straight east-west or north-south line lying wholly inside a
# polygon to EMPTY, and a road wholly in town needs no cutting anyway.
_CLIPPED_SQL = text(
    "WITH x AS (SELECT ST_SetSRID(ST_GeomFromGeoJSON(:g), 4326) AS g, "
    "                  ST_GeomFromEWKB(decode(CAST(:clip AS text), 'hex')) AS c) "
    "SELECT ST_AsGeoJSON(CASE WHEN ST_CoveredBy(g, c) THEN g "
    "                         ELSE ST_CollectionExtract(ST_Intersection(g, c), 2) END) FROM x"
)


async def town_clip_hex(db, margin_m: float = TOWN_MARGIN_M) -> Optional[str]:
    """The town outline plus a margin, as EWKB hex; None with no boundary."""
    from app.services.gis_layers import load_clip

    clip = await load_clip(db)
    if not clip.applied or not clip.inner_hex:
        return None
    return (await db.execute(_CLIP_SQL, {"inner": clip.inner_hex, "m": float(margin_m)})).scalar()


async def _known(db) -> Tuple[List[str], List[str]]:
    """Every road name and route number in the data, once per overlay."""
    rows = (await db.execute(text("SELECT DISTINCT name, ref FROM road_segments"))).all()
    return sorted({r.name for r in rows if r.name}), sorted({r.ref for r in rows if r.ref})


async def _entry_geojson(db, entry, excluded: List[str], trims: Dict[str, Tuple[float, float]],
                         known: Tuple[List[str], List[str]]) -> Optional[str]:
    from app.services.road_limits import resolve_limits
    from app.services.road_matching import road_matches

    if entry.has_limits:
        resolution = await resolve_limits(db, entry)
        if resolution.resolved and resolution.stretch_geojson:
            return resolution.stretch_geojson
        # Unresolved limits route on the whole road; draw what routing does.
    # The router's own matcher, against names and route numbers alike:
    # "Route 72" is "NJ 72" in the data, which an exact match never found.
    names = [n for n in known[0] if road_matches(entry.name, n)]
    refs = [r for r in known[1] if road_matches(entry.name, r)]
    if not names and not refs:
        return None
    return (await db.execute(_ENTRY_SQL, {
        "names": names, "refs": refs, "excluded": excluded, "trims": json.dumps(trims),
    })).scalar()


async def blocked_roads(db) -> Dict[str, Any]:
    """FeatureCollection: one line per (agency, road), with the categories it blocks."""
    from app.models import ServiceDefinition
    from app.services.road_geometry import excluded_feature_ids, parse_trims
    from app.services.road_matching import _as_list, jurisdictions_from_config, parse_road_entry

    services = (await db.execute(
        select(ServiceDefinition).where(ServiceDefinition.routing_mode == "road_based")
        .where(ServiceDefinition.is_active.is_(True))
    )).scalars().all()

    groups: Dict[Tuple[str, str], Dict[str, Any]] = {}
    known = await _known(db) if services else ([], [])
    for service in services:
        config = service.routing_config or {}
        excluded = sorted(excluded_feature_ids(config))
        trims = {fid: (t.start, t.end) for fid, t in parse_trims(config).items()}
        for jurisdiction in jurisdictions_from_config(config):
            agency = str(jurisdiction.get("name") or "").strip() or "Another agency"
            for raw in _as_list(jurisdiction.get("roads")):
                entry = parse_road_entry(raw)
                if entry is None:
                    continue
                group = groups.setdefault((agency, entry.label), {
                    "agency": agency, "road": entry.label, "categories": [], "geoms": [],
                })
                if service.service_name not in group["categories"]:
                    group["categories"].append(service.service_name)
                try:
                    async with db.begin_nested():
                        geojson = await _entry_geojson(db, entry, excluded, trims, known)
                except Exception as exc:  # one bad road must not blank the map
                    logger.info("blocked road %r unavailable: %s", entry.label, exc)
                    geojson = None
                if geojson:
                    group["geoms"].append(geojson)

    clip = await town_clip_hex(db)
    features: List[Dict[str, Any]] = []
    for group in groups.values():
        if not group["geoms"]:
            continue
        merged = (await db.execute(_MERGE_SQL, {"geoms": group["geoms"]})).scalar()
        if merged and clip:
            merged = (await db.execute(_CLIPPED_SQL, {"g": merged, "clip": clip})).scalar()
        geometry = json.loads(merged) if merged else None
        if not geometry or not geometry.get("coordinates"):
            continue
        features.append({
            "type": "Feature",
            "geometry": geometry,
            "properties": {"agency": group["agency"], "road": group["road"],
                           "categories": sorted(group["categories"])},
        })
    return {"type": "FeatureCollection", "features": features, "clipped_to_town": bool(clip)}
