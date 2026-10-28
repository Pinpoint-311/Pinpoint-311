"""Resident history: keyed fingerprints and the safeguards around the lookup.

The feature lets staff see a resident's earlier reports. For a government
deployment the properties that matter are what it does NOT do: store PII in a
searchable form, match scrubbed records, show reports outside a clerk's
departments, return more than the minimum, or run unaudited.
"""
import inspect

import pytest

from app.core import resident_index as ri


@pytest.fixture
def fixed_key(monkeypatch):
    """The key loaded and the module on, as maintain() leaves a process."""
    monkeypatch.setattr(ri, "_key", b"k" * 32)
    monkeypatch.setattr(ri, "_enabled", True)
    yield
    ri.reset_key_cache()


# ---- normalisation ----------------------------------------------------------

def test_email_is_normalised_before_fingerprinting():
    assert ri.normalise_email("  Jane.Doe@Example.ORG ") == "jane.doe@example.org"
    assert ri.normalise_email("") is None
    assert ri.normalise_email("not-an-email") is None


@pytest.mark.parametrize("written", [
    "(609) 555-0142", "609-555-0142", "609.555.0142", "6095550142",
    "+1 609 555 0142", "1-609-555-0142", " 609 555 0142 ", "609-555-0142 ext 12", "(609) 555-0142 x7",
])
def test_one_phone_number_however_it_is_written(written):
    assert ri.normalise_phone(written) == "+16095550142"


def test_an_international_number_keeps_its_country_code():
    assert ri.normalise_phone("+44 20 7946 0958") == "+442079460958"
    assert ri.normalise_phone("0044 20 7946 0958") == "+442079460958"


@pytest.mark.parametrize("not_a_number", ["", None, "555-0142", "12345", "0000000000", "(000) 000-0000",
                                          "999-999-9999", "call me", "5"])
def test_too_short_or_placeholder_numbers_have_no_fingerprint(not_a_number):
    """A clerk's 000-000-0000 must not lump every phone-in caller together."""
    assert ri.normalise_phone(not_a_number) is None


def test_full_name_only():
    """One part alone would group every 'John' in town under one fingerprint."""
    assert ri.normalise_name("  Jane ", "Q  Doe") == "jane q doe"
    assert ri.normalise_name("Jane", None) is None
    assert ri.normalise_name(None, None) is None


def test_placeholder_addresses_have_no_fingerprint():
    """Connector imports without an email all share one placeholder; giving it a
    fingerprint would make every import look like one resident's history."""
    assert ri.normalise_email("integration-seeclickfix@intake.local") is None
    assert ri.normalise_email("manual-1a2b3c4d@intake.local") is None
    assert ri.normalise_email("someone@local") is None


def test_unicode_forms_agree():
    composed, decomposed = "Jos\u00e9", "Jose\u0301"
    assert ri.normalise_name(composed, "Doe") == ri.normalise_name(decomposed, "Doe")


def test_retention_sentinels_have_no_fingerprint():
    """The scrub rewrites fields to these, so a scrubbed report cannot be linked."""
    assert ri.normalise_email("archived-12@retention.local") is None
    assert ri.normalise_name("[ARCHIVED]", "[ARCHIVED]") is None
    assert ri.normalise_name("Jane", "[ARCHIVED]") is None


# ---- fingerprints -----------------------------------------------------------

def test_same_email_same_fingerprint(fixed_key):
    assert ri.email_index("Jane@Example.org") == ri.email_index(" jane@example.org")
    assert ri.email_index("jane@example.org") != ri.email_index("john@example.org")


def test_fingerprint_is_not_the_value(fixed_key):
    fp = ri.email_index("jane@example.org")
    assert "jane" not in fp and len(fp) == 64


def test_email_and_name_fingerprints_are_domain_separated(fixed_key):
    """A name that happens to equal an email string must not collide with it."""
    k = b"k" * 32
    assert ri._mac(k, b"email", "a b") != ri._mac(k, b"name", "a b")


def test_phone_fingerprints_are_domain_separated(fixed_key):
    """A phone and an email that happen to normalise alike never collide."""
    assert ri.phone_index("609-555-0142") == ri.phone_index("+1 (609) 555 0142")
    assert ri.phone_index("609-555-0142") != ri.email_index("+16095550142@x.org")
    assert ri.phone_index("609-555-0142") != ri.phone_index("609-555-0143")


def test_search_box_name_splits_first_and_rest(fixed_key):
    assert ri.name_index_from_full("Jane  Q Doe") == ri.name_index("Jane", "Q Doe")
    assert ri.name_index_from_full("Jane") is None


def test_the_key_is_random_and_wrapped_not_derived_from_secret_key():
    src = inspect.getsource(ri._load_or_create_key)
    assert "os.urandom(32)" in src and "_wrap(" in src
    assert "secret_key" not in src.lower()


def test_the_key_is_never_wrapped_by_the_silent_fallback():
    """encrypt_pii drops to a SECRET_KEY-only scheme when the KMS call fails;
    the index key must be created under the real envelope or not at all."""
    src = inspect.getsource(ri._wrap)
    assert "pii_crypto.encrypt(" in src and "encrypt_pii(" not in src.split('"""')[-1]


def test_a_value_that_will_not_decrypt_raises_instead_of_reading_as_empty(monkeypatch):
    pytest.importorskip("cryptography")
    with pytest.raises(Exception):
        ri._decrypt_strict("pii2:bm90:YQ==:YQ==")


# ---- the model keeps fingerprints in step -----------------------------------

def test_setting_and_scrubbing_a_record_updates_its_fingerprints(fixed_key):
    from app.models import ServiceRequest
    from app.services.retention_scrub import apply_scrub

    rec = ServiceRequest(first_name="Jane", last_name="Doe", email="jane@example.org")
    assert rec.resident_email_index == ri.email_index("jane@example.org")
    assert rec.resident_name_index == ri.name_index("Jane", "Doe")
    assert rec.pii_index_version is None, "left for maintain() to confirm"

    apply_scrub(rec, ["name", "email"])
    assert rec.resident_email_index is None
    assert rec.resident_name_index is None


def test_a_phone_is_fingerprinted_and_a_scrub_unlinks_it(fixed_key):
    from app.models import ServiceRequest
    from app.services.retention_scrub import apply_scrub

    rec = ServiceRequest(email="manual-1@intake.local", phone="(609) 555-0142")
    assert rec.resident_email_index is None, "placeholder address"
    assert rec.resident_phone_index == ri.phone_index("609.555.0142")
    rec.phone = None
    assert rec.resident_phone_index is None
    rec.phone = "609 555 0142"
    apply_scrub(rec, ["phone"])
    assert rec.resident_phone_index is None
    assert rec.pii_index_version is None


def test_setters_never_load_the_key(monkeypatch):
    """The setters run on the request path: no key loaded means no fingerprint
    now (maintain() fills it), never a database or KMS call."""
    from app.models import ServiceRequest

    def boom():
        raise AssertionError("setter tried to load the key")

    monkeypatch.setattr(ri, "ensure_key", boom)
    monkeypatch.setattr(ri, "_key", None)
    monkeypatch.setattr(ri, "_enabled", True)
    rec = ServiceRequest(first_name="Jane", last_name="Doe", email="jane@example.org")
    assert rec.resident_email_index is None and rec.resident_name_index is None
    assert rec.pii_index_version is None


def test_nothing_is_fingerprinted_while_the_module_is_off(monkeypatch):
    from app.models import ServiceRequest
    monkeypatch.setattr(ri, "_key", b"k" * 32)
    monkeypatch.setattr(ri, "_enabled", False)
    rec = ServiceRequest(first_name="Jane", last_name="Doe", email="jane@example.org")
    assert rec.resident_email_index is None and rec.resident_name_index is None


def test_turning_the_module_off_erases_fingerprints():
    src = inspect.getsource(ri.maintain)
    assert "SET resident_email_index = NULL" in src
    assert "resident_name_index = NULL" in src
    assert "resident_phone_index = NULL" in src


def test_existing_reports_are_refingerprinted_for_phone():
    """VERSION moved, so maintain() revisits every row and fills the phone."""
    assert ri.VERSION >= 3
    assert "resident_phone_index = phone_index(" in inspect.getsource(ri._backfill)


# ---- the API's safeguards ---------------------------------------------------

def _src(fn):
    return inspect.getsource(fn)


@pytest.fixture(autouse=True)
def _needs_app_stack(request):
    """CI installs only the crypto and HTTP libraries; tests touching the
    models or the API skip there rather than fail collection."""
    if request.node.name.startswith(("test_setting_and_scrubbing", "test_setters_never",
                                     "test_nothing_is_fingerprinted", "test_the_module_defaults")):
        pytest.importorskip("sqlalchemy")
    if request.node.name.startswith(("test_both_endpoints", "test_results_are", "test_only_minimal",
                                     "test_every_lookup", "test_the_audit_never", "test_search_is_a_post",
                                     "test_the_card_matches")):
        pytest.importorskip("fastapi.routing")


def test_both_endpoints_are_off_unless_the_module_is_on():
    from app.api import resident_history as rh
    for fn in (rh.history_for_request, rh.search_by_resident):
        assert "_module_enabled(db)" in _src(fn) and "_off()" in _src(fn)


def test_the_module_defaults_off():
    from app.models import SystemSettings
    assert SystemSettings.__table__.c.modules.default.arg["resident_history"] is False


def test_results_are_department_scoped():
    from app.api import resident_history as rh
    assert "department_scope_filters(" in _src(rh._matches)
    assert "scoped_request(" in _src(rh.history_for_request)


def test_only_minimal_fields_are_returned():
    from app.api.resident_history import HistoryItem
    assert set(HistoryItem.model_fields) == {
        "service_request_id", "service_name", "status", "requested_datetime"}


def test_every_lookup_is_audited_and_fails_closed():
    from app.api import resident_history as rh
    for fn in (rh.history_for_request, rh.search_by_resident):
        src = _src(fn)
        assert "record_admin_action(" in src
        assert "if not recorded:" in src and "_audit_failed()" in src
        # Audited before anything is returned.
        assert src.index("record_admin_action(") < src.rindex("return ")


def test_the_audit_never_carries_the_searched_value():
    from app.api import resident_history as rh
    src = _src(rh.search_by_resident)
    details = src[src.index("details={"):src.index("}", src.index("details={"))]
    assert "email" not in details.replace('"searched_by"', "")
    assert "name" not in details.replace('"searched_by"', "")


def test_search_is_a_post_so_pii_stays_out_of_urls():
    from app.api.resident_history import router
    methods = {r.path: r.methods for r in router.routes}
    assert methods["/search"] == {"POST"}


def test_the_card_matches_by_email_or_phone_never_name():
    """Two residents can share a name; the card must not mix them up. A
    phone-in report has no email, so phone counts too."""
    from app.api import resident_history as rh
    src = _src(rh.history_for_request)
    assert "resident_email_index" in src and "resident_phone_index" in src
    assert "resident_name_index" not in src


def test_search_takes_exactly_one_of_email_phone_or_name():
    from app.api import resident_history as rh
    src = _src(rh.search_by_resident)
    assert "resident_phone_index" in src
    assert "sum(map(bool, (email, phone, name))) != 1" in src
