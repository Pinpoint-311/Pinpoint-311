"""Everything resident- or staff-written in the AI prompt goes through strip_pii."""
import pytest

from app.services import vertex_ai_service as V


def test_custom_fields_and_asset_attributes_are_stripped():
    prompt = V.build_analysis_prompt({
        "service_name": "Pothole",
        "description": "Deep hole",
        "custom_fields": {"Contact": "call me at 555-123-4567 or jo@example.org"},
        "matched_asset": {"asset_type": "Hydrant", "properties": {
            "owner_contact": "owner@example.com", "material": "iron"}},
    })
    assert "555-123-4567" not in prompt
    assert "jo@example.org" not in prompt
    assert "owner@example.com" not in prompt
    assert "[EMAIL]" in prompt and "iron" in prompt


class _Result:
    def __init__(self, rows):
        self._rows = rows

    def all(self):
        return self._rows

    def first(self):
        return self._rows[0] if self._rows else None


class _DB:
    def __init__(self):
        self.calls = 0

    async def execute(self, query):
        self.calls += 1
        if self.calls == 1:
            return _Result([])
        return _Result([("REQ-1", "resolved",
                         "Fixed. Questions? Email pat@town.gov or 555-987-6543.", "closed")])


@pytest.mark.asyncio
async def test_other_reports_completion_message_is_stripped():
    ctx = await V.get_historical_context(_DB(), "12 Elm St", "pothole")
    msg = ctx["past_resolution_quality"]["message"]
    assert "pat@town.gov" not in msg and "555-987-6543" not in msg
    assert msg.startswith("Fixed.")
