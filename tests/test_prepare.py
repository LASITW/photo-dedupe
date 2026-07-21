from cloud_delete.prepare import build_candidates


def _match(keeper_source, google_id="IMG_0001.jpg", google_ts="2023-06-01T12:00:00"):
    return {
        "apple_source_id": "apple-uuid-1",
        "apple_file_path": "/apple/IMG_0001.jpg",
        "apple_timestamp": "2023-06-01T12:00:00",
        "apple_resolution": "4000x3000",
        "google_source_id": google_id,
        "google_file_path": f"/takeout/{google_id}",
        "google_timestamp": google_ts,
        "google_resolution": "2000x1500",
        "hamming_distance": 0,
        "suggested_keeper_source_id": "apple-uuid-1" if keeper_source == "apple" else google_id,
        "suggested_keeper_source": keeper_source,
    }


def test_apple_keeper_becomes_candidate():
    candidates, skipped = build_candidates([_match("apple")])
    assert len(candidates) == 1
    assert len(skipped) == 0
    assert candidates[0]["google_filename"] == "IMG_0001.jpg"
    assert candidates[0]["google_date"] == "2023-06-01"


def test_google_keeper_is_skipped_not_deleted():
    candidates, skipped = build_candidates([_match("google")])
    assert len(candidates) == 0
    assert len(skipped) == 1
    assert "reason" in skipped[0]


def test_mixed_matches_split_correctly():
    matches = [
        _match("apple", google_id="a.jpg"),
        _match("google", google_id="b.jpg"),
        _match("apple", google_id="c.jpg"),
    ]
    candidates, skipped = build_candidates(matches)
    assert {c["google_source_id"] for c in candidates} == {"a.jpg", "c.jpg"}
    assert {s["google_source_id"] for s in skipped} == {"b.jpg"}


def test_missing_timestamp_yields_no_date():
    candidates, _ = build_candidates([_match("apple", google_ts=None)])
    assert candidates[0]["google_date"] is None
