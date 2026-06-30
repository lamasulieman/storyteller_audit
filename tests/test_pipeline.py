import json
import os
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def _write_feed(path, story_id, title="Test story"):
    with path.open("w") as fh:
        json.dump(
            {
                "tenant_id": "tenant_test",
                "tenant_name": "Test Tenant",
                "last_synced_at": "2026-02-14T10:05:00Z",
                "stories": [
                    {
                        "story_id": story_id,
                        "story_title": title,
                        "pages": [
                            {
                                "page_id": "page_1",
                                "type": "image",
                                "asset_url": "https://example.com/a.jpg",
                                "action": {
                                    "cta": "Read more",
                                    "url": "https://example.com/read"
                                }
                            },
                            {
                                "page_id": "page_2",
                                "type": "video",
                                "asset_url": "https://example.com/b.mp4",
                                "action": {
                                    "cta": "Watch now",
                                    "url": "https://example.com/watch"
                                }
                            }
                        ],
                        "context": {
                            "categories": ["Test", "Story"],
                            "tenant": "Test Tenant",
                            "publish_date": "2026-02-14"
                        }
                    }
                ]
            },
            fh,
        )


def test_cli_runs_and_writes_report(tmp_path):
    feed_path = tmp_path / "feed.json"
    report_path = tmp_path / "report.json"
    _write_feed(feed_path, "story_test_1")

    result = subprocess.run(
        [sys.executable, "audit_pipeline.py", str(feed_path), "--output", str(report_path)],
        cwd=ROOT,
        capture_output=True,
        text=True,
        env={**os.environ, "PYTHONPATH": str(ROOT)},
    )

    assert result.returncode == 0, result.stderr
    assert report_path.exists()
    payload = json.loads(report_path.read_text())
    assert payload["total_stories"] == 1
    assert payload["results"][0]["story_id"] == "story_test_1"


def test_directory_input_processes_multiple_feeds(tmp_path):
    feeds_dir = tmp_path / "feeds"
    feeds_dir.mkdir()
    _write_feed(feeds_dir / "feed_a.json", "story_a")
    _write_feed(feeds_dir / "feed_b.json", "story_b")
    report_path = tmp_path / "report.json"

    result = subprocess.run(
        [sys.executable, "audit_pipeline.py", str(feeds_dir), "--output", str(report_path)],
        cwd=ROOT,
        capture_output=True,
        text=True,
        env={**os.environ, "PYTHONPATH": str(ROOT)},
    )

    assert result.returncode == 0, result.stderr
    assert report_path.exists()
    payload = json.loads(report_path.read_text())
    assert payload["total_stories"] == 2
    assert {item["story_id"] for item in payload["results"]} == {"story_a", "story_b"}
