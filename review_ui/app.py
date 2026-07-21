"""
Local review UI for cloud deletion candidates.

Shows one Google Photos duplicate at a time (side-by-side with the Apple
copy being kept) and lets you Approve or Reject it. Decisions are persisted
to data/deletion_decisions.json — only approved items should ever be passed
to the deletion step.

Usage:
    python -m review_ui.app
    # then open http://127.0.0.1:5000
"""
from __future__ import annotations

import argparse
import json
import logging
import mimetypes
from datetime import datetime, timezone
from pathlib import Path

from flask import Flask, abort, redirect, render_template, request, send_file, url_for

logger = logging.getLogger(__name__)

CANDIDATES_PATH = Path(__file__).resolve().parents[1] / "data" / "deletion_candidates.json"
DECISIONS_PATH = Path(__file__).resolve().parents[1] / "data" / "deletion_decisions.json"


def load_candidates(path: Path) -> list[dict]:
    if not path.exists():
        raise SystemExit(f"Candidates file not found: {path}\nRun cloud_delete/prepare.py first.")
    data = json.loads(path.read_text())
    candidates = data.get("candidates", [])
    for i, c in enumerate(candidates):
        c["idx"] = i
    return candidates


def load_decisions(path: Path) -> dict:
    if not path.exists():
        return {}
    return json.loads(path.read_text())


def save_decisions(path: Path, decisions: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(decisions, indent=2))


def create_app(candidates_path: Path = CANDIDATES_PATH, decisions_path: Path = DECISIONS_PATH) -> Flask:
    app = Flask(__name__)
    app.config["CANDIDATES"] = load_candidates(candidates_path)
    app.config["DECISIONS_PATH"] = decisions_path
    app.config["DECISIONS"] = load_decisions(decisions_path)

    def _counts() -> dict:
        decisions = app.config["DECISIONS"]
        total = len(app.config["CANDIDATES"])
        approved = sum(1 for d in decisions.values() if d["decision"] == "approved")
        rejected = sum(1 for d in decisions.values() if d["decision"] == "rejected")
        return {
            "total": total,
            "approved": approved,
            "rejected": rejected,
            "pending": total - approved - rejected,
        }

    def _next_pending() -> dict | None:
        decisions = app.config["DECISIONS"]
        for c in app.config["CANDIDATES"]:
            if c["google_source_id"] not in decisions:
                return c
        return None

    @app.route("/")
    def index():
        candidate = _next_pending()
        counts = _counts()
        if candidate is None:
            return render_template("done.html", counts=counts)
        return render_template("index.html", candidate=candidate, counts=counts)

    @app.route("/image/<side>/<int:idx>")
    def image(side: str, idx: int):
        candidates = app.config["CANDIDATES"]
        if side not in ("apple", "google") or idx < 0 or idx >= len(candidates):
            abort(404)
        candidate = candidates[idx]
        file_path = Path(candidate["apple_file_path" if side == "apple" else "google_file_path"])
        if not file_path.exists():
            abort(404)
        mimetype = mimetypes.guess_type(str(file_path))[0] or "application/octet-stream"
        return send_file(file_path, mimetype=mimetype, conditional=True)

    @app.route("/decide", methods=["POST"])
    def decide():
        idx = int(request.form["idx"])
        decision = request.form["decision"]
        if decision not in ("approved", "rejected"):
            abort(400)

        candidates = app.config["CANDIDATES"]
        if idx < 0 or idx >= len(candidates):
            abort(404)
        candidate = candidates[idx]

        decisions = app.config["DECISIONS"]
        decisions[candidate["google_source_id"]] = {
            "decision": decision,
            "google_file_path": candidate["google_file_path"],
            "reviewed_at": datetime.now(timezone.utc).isoformat(),
        }
        save_decisions(app.config["DECISIONS_PATH"], decisions)

        return redirect(url_for("index"))

    @app.route("/summary")
    def summary():
        decisions = app.config["DECISIONS"]
        approved = [d | {"google_source_id": k} for k, d in decisions.items() if d["decision"] == "approved"]
        rejected = [d | {"google_source_id": k} for k, d in decisions.items() if d["decision"] == "rejected"]
        return render_template("summary.html", counts=_counts(), approved=approved, rejected=rejected)

    return app


def main() -> None:
    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(message)s")

    parser = argparse.ArgumentParser(description="Run the local deletion-candidate review UI")
    parser.add_argument("--candidates", default=str(CANDIDATES_PATH))
    parser.add_argument("--decisions", default=str(DECISIONS_PATH))
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--port", type=int, default=5000)
    args = parser.parse_args()

    app = create_app(Path(args.candidates), Path(args.decisions))
    logger.info("Reviewing %d candidates. Decisions saved to %s", len(app.config["CANDIDATES"]), args.decisions)
    app.run(host=args.host, port=args.port, debug=False)


if __name__ == "__main__":
    main()
