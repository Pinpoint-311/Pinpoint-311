"""The blocked-roads overlay and the road picker's preview, cut at the town line.

The overlay draws, faintly under the redirect pins, the roads each agency looks
after; the preview shows a clerk what a road rule covers. Both used to run as
far as the road data did -- a box around the town -- so a county road reached
well past the town line. Runs against a throwaway PostGIS named by
GIS_LAYERS_PG_URL and skips without one; it drops the public schema, so never
point it at a real database. All names are made up.
"""

import json
import os

import pytest

pytest.importorskip("sqlalchemy")
rm = pytest.importorskip("app.services.road_matching")

PG_URL = os.environ.get("GIS_LAYERS_PG_URL")
pg = pytest.mark.skipif(not PG_URL, reason="needs a throwaway PostGIS (GIS_LAYERS_PG_URL)")

# The town is the square lng -74.02..-74.00, lat 39.99..40.01. Example Road A
# runs east-west through it and on for about 4 km east of the town line.
TOWN = {"type": "Polygon", "coordinates": [[
    [-74.02, 39.99], [-74.00, 39.99], [-74.00, 40.01], [-74.02, 40.01], [-74.02, 39.99]]]}
SEGMENTS = [
    ("a1", "Example Road A", None, [(-74.020, 40.000), (-74.010, 40.000)]),
    ("a2", "Example Road A", None, [(-74.010, 40.000), (-73.950, 40.000)]),
    ("r1", "Example Highway", "NJ 99", [(-74.015, 39.990), (-74.015, 40.010)]),
    ("o1", "Example Road A", None, [(-73.940, 40.000), (-73.930, 40.000)]),   # wholly outside
    ("t1", "Town Lane", None, [(-74.018, 40.005), (-74.012, 40.005)]),
]


@pytest.fixture
async def pgdb():
    from sqlalchemy import text
    from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine
    from sqlalchemy.pool import NullPool
    from app import models

    engine = create_async_engine(PG_URL, poolclass=NullPool)
    async with engine.begin() as conn:
        await conn.execute(text("DROP SCHEMA IF EXISTS public CASCADE"))
        await conn.execute(text("CREATE SCHEMA public"))
        await conn.execute(text("CREATE EXTENSION IF NOT EXISTS postgis"))
        await conn.run_sync(models.Base.metadata.create_all)
        for fid, name, ref, coords in SEGMENTS:
            wkt = "LINESTRING(" + ", ".join(f"{x} {y}" for x, y in coords) + ")"
            await conn.execute(text(
                "INSERT INTO road_segments (source_id, source_feature_id, name, name_norm, ref, ref_norm, geom) "
                "VALUES ('test', :fid, :name, :norm, :ref, :refnorm, ST_GeomFromText(:wkt, 4326))"
            ), {"fid": fid, "name": name, "norm": rm.normalize_road_name(name), "ref": ref,
                "refnorm": rm.normalize_road_name(ref) if ref else None, "wkt": wkt})
    maker = async_sessionmaker(engine, class_=AsyncSession, expire_on_commit=False)
    async with maker() as session:
        yield session
    await engine.dispose()


async def _town(db, boundary=TOWN):
    from app.models import SystemSettings
    db.add(SystemSettings(township_boundary=boundary))
    await db.commit()


async def _service(db, code, name, config, active=True):
    from app.models import ServiceDefinition
    db.add(ServiceDefinition(service_code=code, service_name=name, routing_mode="road_based",
                             routing_config=config, is_active=active))
    await db.commit()


def _east_edge(geometry):
    coords = geometry["coordinates"]
    lines = coords if geometry["type"] == "MultiLineString" else [coords]
    return max(x for line in lines for x, _ in line)


@pg
async def test_one_line_per_agency_and_road_cut_at_the_town_line(pgdb):
    from app.services.blocked_roads import blocked_roads

    await _town(pgdb)
    county = {"jurisdictions": [{"name": "Example County", "roads": ["Example Road A"]}]}
    await _service(pgdb, "pothole", "Pothole", county)
    await _service(pgdb, "signs", "Signs", county)
    await _service(pgdb, "old", "Retired", {"jurisdictions": [{"name": "Gone", "roads": ["Town Lane"]}]}, active=False)

    out = await blocked_roads(pgdb)
    assert out["clipped_to_town"] is True
    [road] = out["features"]                       # both categories, one line; the retired one absent
    assert road["properties"] == {"agency": "Example County", "road": "Example Road A",
                                  "categories": ["Pothole", "Signs"]}
    # Cut at -74.00 plus the 30 m margin (about 0.00035 degrees here), not -73.93.
    assert _east_edge(road["geometry"]) < -73.999


@pg
async def test_a_route_number_finds_the_road_and_switched_off_pieces_stay_off(pgdb):
    from app.services.blocked_roads import blocked_roads

    await _town(pgdb)
    await _service(pgdb, "pothole", "Pothole", {
        "jurisdictions": [{"name": "State DOT", "roads": ["Route 99"]},
                          {"name": "Example County", "roads": ["Example Road A"]}],
        "excluded_segments": ["a1"],
    })
    out = {f["properties"]["agency"]: f for f in (await blocked_roads(pgdb))["features"]}
    assert set(out) == {"State DOT", "Example County"}
    # a1 (west of -74.01) is switched off, so the county line starts at -74.01.
    road = out["Example County"]["geometry"]
    lines = road["coordinates"] if road["type"] == "MultiLineString" else [road["coordinates"]]
    assert min(x for line in lines for x, _ in line) == pytest.approx(-74.010, abs=1e-6)


@pg
async def test_without_a_town_outline_nothing_is_cut(pgdb):
    from app.services.blocked_roads import blocked_roads

    await _service(pgdb, "pothole", "Pothole",
                   {"jurisdictions": [{"name": "Example County", "roads": ["Example Road A"]}]})
    out = await blocked_roads(pgdb)
    assert out["clipped_to_town"] is False
    assert _east_edge(out["features"][0]["geometry"]) == pytest.approx(-73.93, abs=1e-6)


@pg
async def test_the_preview_stops_at_the_town_line(pgdb):
    from app.api.roads import road_geometry

    await _town(pgdb)
    out = await road_geometry(names="Example Road A", db=pgdb, _=None)
    ids = {f["properties"]["feature_id"] for f in out["features"]}
    assert ids == {"a1", "a2"}                     # o1 lies wholly outside the town
    for feature in out["features"]:
        assert _east_edge(feature["geometry"]) < -73.999


def test_the_storage_provider_is_named():
    from app.services.backup_service import storage_provider_name

    assert storage_provider_name(None) == "Amazon S3"
    assert storage_provider_name("s3.us-east-005.backblazeb2.com") == "Backblaze B2"
    assert storage_provider_name("https://ns.compat.objectstorage.us-ashburn-1.oraclecloud.com") == "Oracle Object Storage"
    assert storage_provider_name("https://s3.wasabisys.com") == "Wasabi"
    assert storage_provider_name("https://minio.example.org:9000") == "minio.example.org"
    # A host that merely ends in the same letters is not that provider.
    assert storage_provider_name("https://notbackblazeb2.com") == "notbackblazeb2.com"
