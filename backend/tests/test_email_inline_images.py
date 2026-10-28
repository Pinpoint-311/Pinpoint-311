"""The town's logo is carried inside the email, so Outlook shows it before the
reader trusts the sender. Linked from the site, it was "blocked content" and
the masthead opened with a broken-image box (a town's staff reported it)."""
import pytest

notifications = pytest.importorskip("app.services.notifications")
from app.services import email_inline as EI

PNG = b"\x89PNG\r\n\x1a\n" + b"\x00" * 64


@pytest.fixture
def site(tmp_path, monkeypatch):
    monkeypatch.setenv("UPLOAD_DIR", str(tmp_path))
    monkeypatch.setenv("DOMAIN", "town.example.gov")
    (tmp_path / "logo.png").write_bytes(PNG)
    return tmp_path


def test_the_towns_own_upload_is_embedded(site):
    html, parts = EI.inline_images('<img src="https://town.example.gov/api/uploads/logo.png" alt="Town">')
    assert len(parts) == 1
    cid, data, subtype = parts[0]
    assert data == PNG and subtype == "png"
    assert f'src="cid:{cid}"' in html


def test_one_image_used_twice_is_carried_once(site):
    src = '<img src="https://town.example.gov/api/uploads/logo.png">'
    html, parts = EI.inline_images(src + src)
    assert len(parts) == 1 and html.count("cid:") == 2


@pytest.mark.parametrize("src", [
    "https://elsewhere.example.com/api/uploads/logo.png",   # another host: never fetched
    "https://town.example.gov/api/uploads/../secrets.png",  # not a plain file name
    "https://town.example.gov/api/uploads/missing.png",
    "https://town.example.gov/static/logo.png",
])
def test_anything_else_stays_a_link(site, src):
    html, parts = EI.inline_images(f'<img src="{src}">')
    assert parts == [] and src in html


def test_a_file_that_is_not_an_image_or_too_big_stays_a_link(site):
    (site / "notes.png").write_bytes(b"#!/bin/sh\necho hi\n")
    (site / "huge.png").write_bytes(PNG + b"\x00" * (EI.MAX_BYTES + 1))
    for name in ("notes.png", "huge.png"):
        _, parts = EI.inline_images(f'<img src="https://town.example.gov/api/uploads/{name}">')
        assert parts == []


def test_the_smtp_message_carries_the_logo_as_a_related_part(site, monkeypatch):
    sent = []

    class FakeSMTP:
        def __init__(self, *a, **k): pass
        def __enter__(self): return self
        def __exit__(self, *a): return False
        def starttls(self): pass
        def login(self, *a): pass
        def send_message(self, msg): sent.append(msg)

    monkeypatch.setattr(notifications.smtplib, "SMTP", FakeSMTP)
    provider = notifications.EmailProvider(smtp_host="h", smtp_port=587, smtp_user="u", smtp_password="p",
                                           from_email="town@example.gov", from_name="Town", use_tls=True)
    assert provider.send_email("r@example.org", "Hi",
                               '<img src="https://town.example.gov/api/uploads/logo.png"><p>Hi</p>', "Hi")
    msg = sent[0]
    assert msg.get_content_type() == "multipart/alternative"
    text, related = msg.get_payload()
    assert text.get_content_type() == "text/plain"
    assert related.get_content_type() == "multipart/related"
    html, image = related.get_payload()
    assert html.get_content_type() == "text/html" and "cid:" in html.get_payload(decode=True).decode()
    assert image.get_content_type() == "image/png"
    assert image["Content-ID"].startswith("<img-") and image["Content-Disposition"].startswith("inline")
