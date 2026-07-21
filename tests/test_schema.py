import json
import tempfile
from pathlib import Path

from shared.schema import PhotoRecord, read_index, write_index


def _make_record(source="apple", source_id="abc123", phash="aabbccdd11223344"):
    return PhotoRecord(
        source=source,
        source_id=source_id,
        file_path="/fake/path/photo.jpg",
        timestamp="2023-06-01T12:00:00",
        gps=(37.7749, -122.4194),
        width=3024,
        height=4032,
        file_size=2_500_000,
        phash=phash,
    )


def test_roundtrip_with_gps():
    record = _make_record()
    with tempfile.TemporaryDirectory() as tmp:
        path = Path(tmp) / "index.json"
        write_index([record], path)
        loaded = read_index(path)
    assert len(loaded) == 1
    r = loaded[0]
    assert r.source == "apple"
    assert r.gps == (37.7749, -122.4194)
    assert r.phash == "aabbccdd11223344"


def test_roundtrip_without_gps():
    record = _make_record()
    record.gps = None
    record.timestamp = None
    with tempfile.TemporaryDirectory() as tmp:
        path = Path(tmp) / "index.json"
        write_index([record], path)
        loaded = read_index(path)
    assert loaded[0].gps is None
    assert loaded[0].timestamp is None


def test_empty_index():
    with tempfile.TemporaryDirectory() as tmp:
        path = Path(tmp) / "empty.json"
        write_index([], path)
        loaded = read_index(path)
    assert loaded == []


def test_json_structure():
    record = _make_record()
    with tempfile.TemporaryDirectory() as tmp:
        path = Path(tmp) / "index.json"
        write_index([record], path)
        raw = json.loads(path.read_text())
    assert isinstance(raw, list)
    assert raw[0]["source"] == "apple"
    assert isinstance(raw[0]["gps"], list), "GPS should be serialised as list"
