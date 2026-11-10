import pytest

from app.media import MAX_PHOTO_BYTES, MediaError, validate_photos
from conftest import JPEG, PNG, data_uri, submit_body


def test_valid_types():
    out = validate_photos([data_uri(JPEG), data_uri(PNG, "image/png"),
                           data_uri(b"RIFF\x00\x00\x00\x00WEBPVP8 " + b"\x00" * 20, "image/webp")])
    assert [o.split(";")[0] for o in out] == ["data:image/jpeg", "data:image/png", "data:image/webp"]


def test_bad_magic_bytes():
    with pytest.raises(MediaError):
        validate_photos([data_uri(b"<svg onload=alert(1)>" + b" " * 50)])
    with pytest.raises(MediaError):
        validate_photos([data_uri(b"GIF89a" + b"\x00" * 50, "image/gif")])
    with pytest.raises(MediaError):
        validate_photos(["https://example.com/a.jpg"])


def test_type_comes_from_bytes_not_label():
    out = validate_photos([data_uri(PNG, "image/jpeg")])
    assert out[0].startswith("data:image/png;")


def test_too_big():
    with pytest.raises(MediaError, match="too large"):
        validate_photos([data_uri(b"\xff\xd8\xff" + b"\x00" * MAX_PHOTO_BYTES)])


def test_more_than_three():
    with pytest.raises(MediaError, match="Up to 3"):
        validate_photos([data_uri(JPEG)] * 4)


def test_submit_rejects_bad_photo(client, fake):
    r = client.post("/api/submit", json=submit_body(photos=[data_uri(b"MZ\x90\x00" + b"\x00" * 50)]))
    assert r.status_code == 422 and r.json()["fields"][0]["field"] == "photos"
    r = client.post("/api/submit", json=submit_body(photos=[data_uri(JPEG)] * 4))
    assert r.status_code == 422
    assert not any(c[0] == "POST" for c in fake.calls)
