"""The staff list must not defer a column its response model serialises.

GET /staff/requests defers heavy columns it does not return. Deferring one it
DOES return (ai_analysis, in ServiceRequestResponse) made the response
serialiser lazy-load it outside the async session, and the whole list answered
500 as soon as any request had an AI analysis. Checked statically, so it holds
however the query is assembled.
"""
import re
from pathlib import Path

import pytest

BACKEND = Path(__file__).resolve().parents[1]


def _deferred_in_staff_list():
    src = (BACKEND / "app" / "api" / "open311.py").read_text()
    start = src.index('@router.get("/staff/requests", response_model=List[ServiceRequestResponse])')
    end = src.index("@router.get(", start + 10)
    return set(re.findall(r"defer\(ServiceRequest\.(\w+)\)", src[start:end]))


def test_staff_list_defers_nothing_it_returns():
    schemas = pytest.importorskip("app.schemas")
    returned = set(schemas.ServiceRequestResponse.model_fields)
    deferred = _deferred_in_staff_list()
    assert deferred, "expected the list to defer its heavy columns"
    assert not (deferred & returned), f"deferred but serialised: {sorted(deferred & returned)}"
