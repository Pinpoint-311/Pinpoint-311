"""The town's logo appears in its emails.

Uploads are stored as site paths ("/api/uploads/x.png"); email_layout only
accepted absolute https URLs, so every email went out without the logo.
"""
from app.services import email_layout as L


def test_a_site_path_is_made_absolute_against_the_sites_domain(monkeypatch):
    monkeypatch.setenv("DOMAIN", "town.example.org")
    assert L.site_asset_url("/api/uploads/seal.png") == "https://town.example.org/api/uploads/seal.png"
    assert L.site_asset_url("https://cdn.example.org/seal.png") == "https://cdn.example.org/seal.png"


def test_without_a_usable_domain_it_is_left_out_rather_than_guessed(monkeypatch):
    monkeypatch.delenv("DOMAIN", raising=False)
    assert L.site_asset_url("/api/uploads/seal.png") is None
    monkeypatch.setenv("DOMAIN", "localhost")
    assert L.site_asset_url("/api/uploads/seal.png") is None
    for bad in ("//evil.example/x.png", "javascript:alert(1)", "data:image/png;base64,AAAA"):
        assert L.site_asset_url(bad) is None


def test_the_email_carries_the_logo(monkeypatch):
    monkeypatch.setenv("DOMAIN", "town.example.org")
    html = L.build_email(subject="s", township_name="Town", logo_url="/api/uploads/seal.png",
                         primary_color="#336699", blocks=[L.heading("Hi", 2)])["html"]
    assert 'src="https://town.example.org/api/uploads/seal.png"' in html
    # Square attributes: a seal is round, and Outlook sizes from attributes.
    assert 'width="48" height="48"' in html
