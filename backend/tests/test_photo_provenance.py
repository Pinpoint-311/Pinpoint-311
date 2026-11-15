"""Reading the "made with AI" marker off an upload, before it is stripped."""
import base64
import io

from PIL import Image

from app.services import image_redaction, photo_provenance

IPTC = b"http://cv.iptc.org/newscodes/digitalsourcetype/"


def _jpeg_with_xmp(source_type: bytes, tool: bytes = b"") -> bytes:
    """A real JPEG carrying an XMP packet in an APP1 segment, as Google and
    Meta write IPTC digital source type."""
    buf = io.BytesIO()
    Image.new("RGB", (40, 30), (120, 90, 60)).save(buf, "JPEG")
    jpeg = buf.getvalue()
    creator = b' xmp:CreatorTool="' + tool + b'"' if tool else b""
    xmp = (b'<x:xmpmeta xmlns:x="adobe:ns:meta/"><rdf:RDF><rdf:Description'
           + creator + b' Iptc4xmpExt:DigitalSourceType="' + IPTC + source_type
           + b'"/></rdf:RDF></x:xmpmeta>')
    payload = b"http://ns.adobe.com/xap/1.0/\x00" + xmp
    segment = b"\xff\xe1" + (len(payload) + 2).to_bytes(2, "big") + payload
    return jpeg[:2] + segment + jpeg[2:]


def _c2pa_like(source_type: bytes, generator: bytes) -> bytes:
    """The bytes a C2PA manifest puts in the file: a JUMBF box labelled c2pa,
    CBOR text for claim_generator and the action's digitalSourceType."""
    cbor_text = lambda b: (bytes([0x60 + len(b)]) if len(b) < 24 else b"\x78" + bytes([len(b)])) + b
    url = IPTC + source_type
    return (b"\xff\xd8junk jumb\x00\x00jumdc2pa\x00 claim_generator" + cbor_text(generator)
            + b"tclaim_generator_info digitalSourceType" + cbor_text(url) + b"\xff\xd9")


def test_generated_in_xmp():
    m = photo_provenance.read_marker(_jpeg_with_xmp(b"trainedAlgorithmicMedia", b"Google AI"))
    assert m == {"marker": "generated", "source": "xmp", "tool": "Google AI"}


def test_edited_with_ai_in_xmp():
    m = photo_provenance.read_marker(_jpeg_with_xmp(b"compositeWithTrainedAlgorithmicMedia"))
    assert m == {"marker": "edited", "source": "xmp", "tool": None}


def test_c2pa_manifest_names_the_tool():
    m = photo_provenance.read_marker(_c2pa_like(b"trainedAlgorithmicMedia", b"ChatGPT c2pa-rs/0.33.1"))
    assert m == {"marker": "generated", "source": "c2pa", "tool": "ChatGPT"}


def test_generated_wins_over_edited():
    raw = _c2pa_like(b"compositeWithTrainedAlgorithmicMedia", b"X") + IPTC + b"trainedAlgorithmicMedia"
    assert photo_provenance.read_marker(raw)["marker"] == "generated"


def test_camera_photo_and_non_ai_source_types_carry_no_marker():
    buf = io.BytesIO()
    Image.new("RGB", (40, 30)).save(buf, "JPEG")
    assert photo_provenance.read_marker(buf.getvalue()) is None
    # digitalCapture (a camera) and algorithmicMedia (no trained model) are not AI.
    assert photo_provenance.read_marker(_jpeg_with_xmp(b"digitalCapture")) is None
    assert photo_provenance.read_marker(_jpeg_with_xmp(b"algorithmicMedia")) is None
    assert photo_provenance.read_marker(b"") is None


def test_data_uri():
    raw = _jpeg_with_xmp(b"trainedAlgorithmicMedia")
    uri = "data:image/jpeg;base64," + base64.b64encode(raw).decode()
    assert photo_provenance.read_marker_from_data_uri(uri)["marker"] == "generated"
    assert photo_provenance.read_marker_from_data_uri("https://example.org/a.jpg") is None
    assert photo_provenance.read_marker_from_data_uri("data:image/jpeg;base64,@@@") is None


def test_stored_copy_has_lost_the_marker():
    """Why it is read at upload: the stored, stripped photo no longer has it."""
    raw = _jpeg_with_xmp(b"trainedAlgorithmicMedia")
    assert photo_provenance.read_marker(raw) is not None
    assert photo_provenance.read_marker(image_redaction.strip_exif(raw)) is None


def test_tool_name_is_cleaned_and_bounded():
    m = photo_provenance.read_marker(_c2pa_like(b"trainedAlgorithmicMedia", b"<b>Evil</b>" + b"x" * 12))
    assert "<" not in m["tool"] and len(m["tool"]) <= 60


def test_markers_are_placed_on_their_photo():
    from app.api.open311 import _place_markers
    found = [(0, {"marker": "generated"}), (2, {"marker": "edited"}), (5, {"marker": "edited"})]
    # Slot 1 was withheld for review, so slot 2 is the second photo shown; 5 is not shown.
    placed = _place_markers(found, {0: "a", 2: "c"})
    assert [p["photo"] for p in placed] == [1, 2, None]


def test_current_manifests_name_the_tool_in_claim_generator_info():
    """C2PA 2.x drops claim_generator; the product is the first name in
    claim_generator_info. This is how a ChatGPT image came through untitled."""
    url = IPTC + b"trainedAlgorithmicMedia"
    raw = (b"\xff\xd8 jumb jumdc2pa claim_generator_info\x81\xa2\x64name\x67ChatGPT"
           b"\x67version\x631.0 digitalSourceType\x78" + bytes([len(url)]) + url)
    assert photo_provenance.read_marker(raw)["tool"] == "ChatGPT"

