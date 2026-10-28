"""Staff emails say "In progress", not the stored value `in_progress`."""
import inspect

import pytest

from app.services.email_templates import staff_status_label


@pytest.mark.parametrize("status,sub,expected", [
    ("open", None, "Open"),
    ("in_progress", None, "In progress"),
    ("closed", "resolved", "Resolved"),
    ("closed", "no_action", "Closed, no action needed"),
    ("closed", "third_party", "Referred to another agency"),
    ("closed", None, "Closed"),
])
def test_each_status_reads_as_words(status, sub, expected):
    assert staff_status_label(status, sub) == expected


def test_an_enum_is_read_by_its_value():
    from app.schemas import RequestStatus
    assert staff_status_label(RequestStatus.in_progress) == "In progress"


def test_no_staff_email_prints_the_raw_status():
    from app.tasks import service_requests as sr
    src = inspect.getsource(sr)
    assert "status_text = getattr(request.status, 'value', request.status)" not in src
    assert 'str(getattr(req.status, "value", req.status) or "").replace("_", " ")' not in src
