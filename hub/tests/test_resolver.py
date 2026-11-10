"""Point-in-polygon, nearest road and the route decision, on synthetic squares."""
from app.geo import GeoIndex
from app.routing import decide, resolve

from conftest import (ALDER_CLEAR, ALDER_COUNTY_ROAD, ALDER_NEAR_MISS, BIRCH_STATE_ROAD,
                      CEDAR_CLEAR, CEDAR_COUNTY_ROAD, OUTSIDE_TOWNS)


def _geo(cfg):
    g = cfg.geodata
    return GeoIndex.from_files(g.municipalities_path, g.municipality_name_property, g.roads_path,
                               g.road_owner_property, g.road_name_property)


def test_inside_member_town(cfg):
    r = resolve(cfg, _geo(cfg), *ALDER_CLEAR)
    assert r["status"] == "member"
    assert r["member"]["id"] == "alder"
    assert r["road"] is None and r["road_offer"] is None


def test_inside_non_member_town(cfg):
    r = resolve(cfg, _geo(cfg), *CEDAR_CLEAR)
    assert r["status"] == "non_member"
    assert r["non_member"]["phone"] == "555-0103"
    assert r["non_member"]["tool_url"].startswith("https://")
    assert r["road_offer"] is None


def test_outside_every_town(cfg):
    r = resolve(cfg, _geo(cfg), *OUTSIDE_TOWNS)
    assert r["status"] == "outside"


def test_nearest_road_within_and_beyond_25m(cfg):
    geo = _geo(cfg)
    hit = geo.nearest_road(*ALDER_COUNTY_ROAD, max_m=25)
    assert hit and hit.owner_code == "C" and hit.name == "County Route 601"
    assert 8 < hit.distance_m < 14
    assert geo.nearest_road(*ALDER_NEAR_MISS, max_m=25) is None
    assert geo.nearest_road(*ALDER_NEAR_MISS, max_m=60).owner_code == "C"


def test_nearest_road_picks_the_closer_one(cfg):
    geo = _geo(cfg)
    # Crossing of CR 601 (lat 40.15) and CR 602 (lng -74.95): 5 m north, 15 m east.
    hit = geo.nearest_road(40.15 + 5 / 111195, -74.95 + 15 / (111195 * 0.7649), max_m=25)
    assert hit.name == "County Route 601"


def test_non_member_on_county_road_offers_county(cfg):
    r = resolve(cfg, _geo(cfg), *CEDAR_COUNTY_ROAD)
    assert r["status"] == "non_member"
    assert r["road_offer"]["id"] == "lakemoor"
    assert "POTHOLE" in r["road_offer"]["road_categories"]


def test_road_category_on_county_road_goes_to_county_with_mapping(cfg):
    d = decide(cfg, _geo(cfg), "alder", "pothole", *ALDER_COUNTY_ROAD)
    assert d.action == "file" and d.member == "lakemoor" and d.service_code == "POTHOLE"
    assert d.reason == "road_owner" and d.road["name"] == "County Route 601"
    d = decide(cfg, _geo(cfg), "alder", "street_sign", *ALDER_COUNTY_ROAD)
    assert d.service_code == "ROAD_SIGN"


def test_unmapped_road_category_uses_default(cfg):
    cfg.members["alder"].road_categories.append("curb")
    d = decide(cfg, _geo(cfg), "alder", "curb", *ALDER_COUNTY_ROAD)
    assert d.member == "lakemoor" and d.service_code == "POTHOLE"


def test_non_road_category_on_county_road_stays_with_town(cfg):
    d = decide(cfg, _geo(cfg), "alder", "trash", *ALDER_COUNTY_ROAD)
    assert d.action == "file" and d.member == "alder" and d.service_code == "trash"
    assert d.reason == "local"


def test_road_category_away_from_roads_stays(cfg):
    d = decide(cfg, _geo(cfg), "alder", "pothole", *ALDER_NEAR_MISS)
    assert d.member == "alder" and d.service_code == "pothole"


def test_state_road_is_an_agency_redirect(cfg):
    d = decide(cfg, _geo(cfg), "birchfield", "pothole", *BIRCH_STATE_ROAD)
    assert d.action == "agency"
    assert d.agency["id"] == "state_dot" and d.agency["phone"] == "555-0199"


def test_county_category_on_county_road_stays_with_county(cfg):
    d = decide(cfg, _geo(cfg), "lakemoor", "POTHOLE", *CEDAR_COUNTY_ROAD)
    assert d.action == "file" and d.member == "lakemoor" and d.service_code == "POTHOLE"


def test_outlines_are_tagged(cfg):
    out = _geo(cfg).outlines_geojson({"Alder Township": {"status": "member", "member": "alder"}})
    props = {f["properties"]["name"]: f["properties"] for f in out["features"]}
    assert props["Alder Township"]["status"] == "member"
    assert props["Cedar Ridge Township"]["status"] == "unlisted"
