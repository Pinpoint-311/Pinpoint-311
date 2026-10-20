"""Redirects are counted where a resident's visit ENDED.

The portal shows a redirect as soon as the pin lands on another agency's road
and never lets the resident submit there, so counting refused submissions
counted nothing (the pilot had zero). Each visit now reports the pin showing
when it ends; the last report for a visit wins.
"""

import os
import tempfile

import pytest

pytest.importorskip("sqlalchemy")
pytest.importorskip("geoalchemy2.types")
pytest.importorskip("aiosqlite")

from sqlalchemy import select  # noqa: E402
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine  # noqa: E402
from sqlalchemy.pool import NullPool  # noqa: E402

from app import models  # noqa: E402
from app.services import redirect_stats, road_blocking  # noqa: E402
from app.services.road_blocking import BlockDecision, NOT_BLOCKED  # noqa: E402

VISIT = "visit-0001-abcd"


@pytest.fixture
async def db():
    with tempfile.TemporaryDirectory() as d:
        engine = create_async_engine(f"sqlite+aiosqlite:///{os.path.join(d, 'r.db')}", poolclass=NullPool)
        async with engine.begin() as conn:
            await conn.run_sync(lambda c: models.Base.metadata.create_all(
                c, tables=[models.BlockedRequestLog.__table__, models.ServiceDefinition.__table__]))
        async with async_sessionmaker(engine, class_=AsyncSession, expire_on_commit=False)() as s:
            yield s
        await engine.dispose()


SERVICE = models.ServiceDefinition(service_code="pothole", service_name="Pothole", routing_mode="road_based")


def roads(monkeypatch, decide):
    """Stand in for the spatial rules: decide(lat) -> BlockDecision."""
    async def evaluate(db, service, lat, lng):
        return decide(lat)
    monkeypatch.setattr(road_blocking, "evaluate", evaluate)


def njdot(road):
    return BlockDecision(blocked=True, block_type="road_based", jurisdiction="NJDOT", road_name=road)


async def end(db, ended_by, lat, kind=None, visit=VISIT):
    return await road_blocking.record_visit_end(db, visit_id=visit, service=SERVICE, lat=lat, lng=-74.2,
                                                ended_by=ended_by, contact_kind=kind)


async def rows(db):
    return (await db.execute(select(models.BlockedRequestLog))).scalars().all()


async def test_a_visit_that_ends_on_a_county_road_counts_once(db, monkeypatch):
    roads(monkeypatch, lambda lat: njdot({1: "Route 72", 2: "US 9", 3: "CR 539"}[lat]))
    assert await end(db, "left", 1)
    assert await end(db, "left", 3)          # moved the pin, left again
    [r] = await rows(db)
    assert (r.jurisdiction_name, r.road_name, r.ended_by) == ("NJDOT", "CR 539", "left")


async def test_moving_onto_a_town_road_or_filing_uncounts_it(db, monkeypatch):
    roads(monkeypatch, lambda lat: njdot("Route 72") if lat == 1 else NOT_BLOCKED)
    await end(db, "left", 1)
    assert len(await rows(db)) == 1
    assert not await end(db, "left", 2)      # last pin is on a town road
    assert await rows(db) == []
    await end(db, "left", 1)
    assert not await end(db, "filed", 1)     # a report was filed after all
    assert await rows(db) == []


async def test_contacting_the_agency_is_sticky(db, monkeypatch):
    roads(monkeypatch, lambda lat: njdot("Route 72"))
    await end(db, "contact", 1, kind="phone")
    await end(db, "left", 1)
    [r] = await rows(db)
    assert r.contacted and r.contact_kind == "phone" and r.ended_by == "left"


async def test_separate_visits_count_separately(db, monkeypatch):
    roads(monkeypatch, lambda lat: njdot("Route 72"))
    await end(db, "left", 1, visit="visit-aaaa-0001")
    await end(db, "left", 1, visit="visit-bbbb-0002")
    assert len(await rows(db)) == 2


async def test_the_statistics_group_roads_under_their_agency(db, monkeypatch):
    roads(monkeypatch, lambda lat: njdot({1: "Route 72", 2: "US 9"}[lat]) if lat < 3
          else BlockDecision(blocked=True, block_type="road_based", jurisdiction="Ocean County", road_name="CR 539"))
    for i, (lat, kind) in enumerate([(1, None), (1, "phone"), (2, None), (3, None)]):
        await end(db, "contact" if kind else "left", lat, kind=kind, visit=f"visit-{i:04d}-xx")
    stats = await redirect_stats.redirect_statistics(db, 30)
    assert stats["total"] == 4 and stats["road_based"] == 4 and stats["contacted"] == 1
    assert stats["previous_total"] == 0
    from datetime import date, timedelta
    assert stats["end"] == date.today().isoformat()                         # the window, for labels
    assert stats["start"] == (date.today() - timedelta(days=29)).isoformat()
    assert len(stats["trend"]) == 5 and stats["trend"][-1]["week"] == (date.today() - timedelta(days=6)).isoformat()
    top = stats["by_agency"][0]
    assert top["label"] == "NJDOT" and top["count"] == 3 and top["contacted"] == 1
    assert top["roads"] == [{"label": "Route 72", "count": 2}, {"label": "US 9", "count": 1}]
    assert len(stats["points"]) == 4 and sum(w["count"] for w in stats["trend"]) == 4
    called = [p for p in stats["points"] if p["contacted"]]
    assert called and called[0]["contact_kind"] == "phone" and called[0]["ended_by"] == "contact" and called[0]["when"]

    csv_text = await redirect_stats.redirect_csv(db, 30, agency="Ocean County")
    lines = csv_text.strip().splitlines()
    assert lines[0].startswith("Date (UTC),Agency,Road") and len(lines) == 2 and "CR 539" in lines[1]

    # Only the residents who did not contact the agency: 3 of the 4.
    not_reached = (await redirect_stats.redirect_csv(db, 30, not_contacted=True)).strip().splitlines()
    assert len(not_reached) == 1 + 3 and all(",No," in line for line in not_reached[1:])


def test_a_road_name_cannot_become_a_spreadsheet_formula():
    assert redirect_stats._cell("=HYPERLINK(\"x\")").startswith("'=")
    assert redirect_stats._cell("Route 72") == "Route 72"
