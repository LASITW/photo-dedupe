import json
import tempfile
from pathlib import Path

import pytest
from PIL import Image

from review_ui.app import create_app


def _make_image(path: Path) -> None:
    Image.new("RGB", (10, 10), color="red").save(path)


@pytest.fixture
def app_ctx():
    with tempfile.TemporaryDirectory() as tmp:
        tmp = Path(tmp)
        apple_img = tmp / "apple.jpg"
        google_img = tmp / "google.jpg"
        _make_image(apple_img)
        _make_image(google_img)

        candidates_path = tmp / "deletion_candidates.json"
        decisions_path = tmp / "deletion_decisions.json"

        candidates_path.write_text(json.dumps({
            "candidates": [
                {
                    "google_source_id": "IMG_0001.jpg",
                    "google_file_path": str(google_img),
                    "google_filename": "IMG_0001.jpg",
                    "google_timestamp": "2023-06-01T12:00:00",
                    "google_date": "2023-06-01",
                    "google_resolution": "2000x1500",
                    "apple_file_path": str(apple_img),
                    "apple_timestamp": "2023-06-01T12:00:00",
                    "apple_resolution": "4000x3000",
                    "hamming_distance": 0,
                }
            ],
            "skipped": [],
        }))

        app = create_app(candidates_path, decisions_path)
        app.config["TESTING"] = True
        yield app, decisions_path


def test_index_shows_pending_candidate(app_ctx):
    app, _ = app_ctx
    client = app.test_client()
    resp = client.get("/")
    assert resp.status_code == 200
    assert b"IMG_0001.jpg" in resp.data


def test_image_route_serves_file(app_ctx):
    app, _ = app_ctx
    client = app.test_client()
    resp = client.get("/image/google/0")
    assert resp.status_code == 200
    resp2 = client.get("/image/apple/0")
    assert resp2.status_code == 200


def test_image_route_404_for_bad_side_or_index(app_ctx):
    app, _ = app_ctx
    client = app.test_client()
    assert client.get("/image/bogus/0").status_code == 404
    assert client.get("/image/google/99").status_code == 404


def test_decide_approved_persists_and_advances(app_ctx):
    app, decisions_path = app_ctx
    client = app.test_client()

    resp = client.post("/decide", data={"idx": "0", "decision": "approved"}, follow_redirects=True)
    assert resp.status_code == 200
    assert b"All reviewed" in resp.data

    decisions = json.loads(decisions_path.read_text())
    assert decisions["IMG_0001.jpg"]["decision"] == "approved"


def test_decide_rejected_excludes_from_summary_approved(app_ctx):
    app, _ = app_ctx
    client = app.test_client()

    client.post("/decide", data={"idx": "0", "decision": "rejected"})
    resp = client.get("/summary")
    assert resp.status_code == 200
    assert b"Approved for deletion (0)" in resp.data
    assert b"Rejected / kept (1)" in resp.data


def test_decide_rejects_invalid_decision_value(app_ctx):
    app, _ = app_ctx
    client = app.test_client()
    resp = client.post("/decide", data={"idx": "0", "decision": "maybe"})
    assert resp.status_code == 400
