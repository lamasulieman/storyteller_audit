"""
Storyteller — AI-Powered Content Quality Audit Pipeline
Runs structural, semantic, and anomaly checks on a JSON story feed.
Usage: python audit_pipeline.py [path/to/feed.json]
Default input: sample_data.json
"""

import argparse
import json
import os
import sys
import time
from datetime import datetime
from difflib import SequenceMatcher
from pathlib import Path

# initial plan to use Claude API, but now using Gemini API for the free-tier flow
try:
    import google.generativeai as genai
except ModuleNotFoundError:  # pragma: no cover - exercised in minimal environments
    genai = None

try:
    from dotenv import load_dotenv
except ModuleNotFoundError:  # pragma: no cover - exercised in minimal environments
    def load_dotenv() -> bool:
        return False

load_dotenv()
_model = None
if genai is not None:
    try:
        genai.configure(api_key=os.environ.get("GEMINI_API_KEY"))
        _model = genai.GenerativeModel("gemini-2.5-flash")
    except Exception:
        _model = None
# ─── Scoring penalties ───────────────────────────────────────────────────────

# Exact per-check penalties mirror the provided diagram.
PENALTIES = {
    "S1": 12,
    "S2": 10,
    "S3": 8,
    "S4": 8,
    "S5": 7,
    "SE1": 15,
    "SE2": 15,
    "SE3": 10,
    "A1": 15,
}

# ─── Structural checks (rule-based, no AI cost) ───────────────────────────────

def run_structural_checks(story: dict) -> dict:
    """S1–S5: deterministic checks on JSON fields."""
    results = {}
    pages = story.get("pages", [])

    # S1 — CTA presence: every page must have an action object
    missing = [p["page_id"] for p in pages if "action" not in p]
    results["S1"] = {
        "passed": len(missing) == 0,
        "detail": "All pages have CTAs" if not missing
                  else f"Missing CTA on: {', '.join(missing)}",
    }

    # S2 — CTA URL non-empty
    empty = [p["page_id"] for p in pages
             if not p.get("action", {}).get("url", "").strip()]
    results["S2"] = {
        "passed": len(empty) == 0,
        "detail": "All URLs populated" if not empty
                  else f"Empty URL on: {', '.join(empty)}",
    }

    # S3 — URL format validity: must start with https://
    bad = [p["page_id"] for p in pages
           if p.get("action", {}).get("url", "") and
              not p["action"]["url"].startswith("https://")]
    results["S3"] = {
        "passed": len(bad) == 0,
        "detail": "All URLs valid" if not bad
                  else f"Non-https URL on: {', '.join(bad)}",
    }

    # S4 — Publish date present and parseable
    pub = story.get("context", {}).get("publish_date", "")
    date_ok = False
    if pub:
        try:
            datetime.strptime(pub, "%Y-%m-%d")
            date_ok = True
        except ValueError:
            pass
    results["S4"] = {
        "passed": date_ok,
        "detail": f"Publish date: {pub}" if date_ok
                  else "Missing or unparseable publish date",
    }

    # S5 — Minimum page count (>=2)
    results["S5"] = {
        "passed": len(pages) >= 2,
        "detail": f"{len(pages)} pages" if len(pages) >= 2
                  else f"Only {len(pages)} page — minimum is 2",
    }

    return results


# ─── Semantic checks (Gemini API) ─────────────────────────────────────────────

def _call_claude(prompt: str, max_tokens: int = 250) -> dict:
    """Call the Claude API(Gemini Api for now) with the given prompt."""
    if _model is None:
        raise RuntimeError("Gemini client is not available")
    time.sleep(6)
    response = _model.generate_content(prompt)
    raw = response.text.strip()
    if raw.startswith("```"):
        raw = raw.split("```")[1]
        if raw.startswith("json"):
            raw = raw[4:]
    return json.loads(raw.strip())


def _semantic_fallback(story: dict) -> dict:
    """Simple heuristic fallback when Gemini is unavailable."""
    title = (story.get("story_title", "") or "").lower()
    categories = [str(c).lower() for c in story.get("context", {}).get("categories", [])]
    pages = story.get("pages", [])

    has_actions = all(
        isinstance(p.get("action"), dict)
        and str(p.get("action", {}).get("cta", "")).strip()
        and str(p.get("action", {}).get("url", "")).strip()
        for p in pages
    )
    title_has_context = any(term and term in title for term in categories)

    return {
        "SE1": {
            "passed": bool(title) and (title_has_context or not categories),
            "detail": "Fallback semantic check passed"
            if bool(title) and (title_has_context or not categories)
            else "Fallback semantic check flagged due to weak title/category alignment",
        },
        "SE2": {
            "passed": has_actions,
            "detail": "All CTAs and URLs are populated"
            if has_actions
            else "Missing CTA/URL details",
        },
        "SE3": {
            "passed": has_actions and len(pages) >= 2,
            "detail": "Fallback semantic flow check passed"
            if has_actions and len(pages) >= 2
            else "Fallback semantic flow check flagged",
        },
    }


def run_semantic_checks(story: dict) -> dict:
    """SE1–SE3: combined Gemini call for title/category alignment, CTA intent, and flow."""
    results = {}
    title = story.get("story_title", "")
    categories = story.get("context", {}).get("categories", [])
    pages = story.get("pages", [])

    page_summary = [
        {
            "page_id": p.get("page_id"),
            "type": p.get("type", "unknown"),
            "cta": p.get("action", {}).get("cta", ""),
            "url": p.get("action", {}).get("url", ""),
        }
        for p in pages
    ]

    prompt = f"""You are a content quality checker for a sports media platform.

Story title: "{title}"
Categories: {json.dumps(categories)}
Pages: {json.dumps(page_summary)}

For each check, respond ONLY with valid JSON — no preamble, no markdown:

{{
  "SE1": {{
    "aligned": true or false,
    "reason": "one concise sentence"
  }},
  "SE2": {{
    "mismatches": [
      {{
        "page_id": "string",
        "reason": "one concise sentence"
      }}
    ]
  }},
  "SE3": {{
    "coherent": true or false,
    "issues": ["list specific issues, or empty list if none"]
  }}
}}"""

    try:
        parsed = _call_claude(prompt, max_tokens=500)
        se1 = parsed.get("SE1", {})
        se2 = parsed.get("SE2", {})
        se3 = parsed.get("SE3", {})

        results["SE1"] = {
            "passed": bool(se1.get("aligned", False)),
            "detail": se1.get("reason", "No reason provided"),
        }

        mismatches = se2.get("mismatches", []) or []
        mismatch_details = []
        for m in mismatches:
            pid = m.get("page_id", "unknown")
            reason = m.get("reason", "CTA/URL mismatch")
            mismatch_details.append(f"{pid}: {reason}")

        results["SE2"] = {
            "passed": len(mismatch_details) == 0,
            "detail": "All CTAs match their destinations" if not mismatch_details
                      else " | ".join(mismatch_details),
        }

        coherent = bool(se3.get("coherent", False))
        issues = se3.get("issues", []) or []
        if isinstance(issues, str):
            issues = [issues]
        results["SE3"] = {
            "passed": coherent,
            "detail": "Story flows coherently" if coherent
                      else "; ".join(issues or ["Incoherent story"]),
        }
    except Exception as exc:
        results = _semantic_fallback(story)
        for k, item in results.items():
            item["detail"] = f"{item['detail']} (fallback after error: {exc})"

    return results


# ─── Anomaly checks (pattern-based) ──────────────────────────────────────────

def run_anomaly_checks(story: dict, all_stories: list, story_index: int) -> dict:
    """A1: near-duplicate detection against earlier stories only."""
    results = {}
    title = story.get("story_title", "").lower()
    this_id = story.get("story_id")

    similar = []
    for idx, other in enumerate(all_stories):
        if idx >= story_index:
            continue
        if other.get("story_id") == this_id:
            continue
        other_title = other.get("story_title", "").lower()
        ratio = SequenceMatcher(None, title, other_title).ratio()
        if ratio > 0.80:
            similar.append(
                f"{other['story_id']} ({int(ratio * 100)}% title similarity)"
            )

    results["A1"] = {
        "passed": len(similar) == 0,
        "detail": "No near-duplicates detected" if not similar
                  else f"Near-duplicate of: {', '.join(similar)}",
    }

    return results


# ─── Scoring ──────────────────────────────────────────────────────────────────

def compute_score(structural: dict, semantic: dict, anomaly: dict) -> tuple[int, list]:
    """
    Penalty-based model: start at 100, deduct per failed check using exact chart values.
    """
    deductions = 0.0
    failed = []

    for cid, r in structural.items():
        if r["passed"] is False:
            deductions += PENALTIES.get(cid, 0)
            failed.append(cid)

    for cid, r in semantic.items():
        if r["passed"] is False:
            deductions += PENALTIES.get(cid, 0)
            failed.append(cid)

    for cid, r in anomaly.items():
        if r["passed"] is False:
            deductions += PENALTIES.get(cid, 0)
            failed.append(cid)

    score = max(0, round(100 - deductions))
    return score, failed


def status_label(score: int) -> str:
    if score >= 85:
        return "✅ PASS"
    if score >= 60:
        return "⚠️  REVIEW"
    return "🚨 FLAG"


def action_label(score: int) -> str:
    if score >= 85:
        return "no action needed"
    if score >= 60:
        return "surface to ops team for light check"
    return "hold for manual review before publish"


# ─── Output formatting ────────────────────────────────────────────────────────

def _check_icon(passed) -> str:
    if passed is True:
        return "✅"
    if passed is False:
        return "🚨"
    return "⚠️ "


def print_story_report(story_id, title, score, structural, semantic, anomaly, failed):
    status = status_label(score)
    action = action_label(score)

    print(f"\n{'─' * 64}")
    print(f"story_id:       {story_id}")
    print(f"title:          \"{title}\"")
    print(f"overall_status: {status}")
    print(f"confidence:     {score}/100\n")
    print("checks:")

    for cid, r in structural.items():
        icon = _check_icon(r["passed"])
        print(f"  {icon} {cid:<5} {r['detail']}")

    for cid, r in semantic.items():
        icon = _check_icon(r["passed"])
        print(f"  {icon} {cid:<5} {r['detail']}")

    for cid, r in anomaly.items():
        icon = _check_icon(r["passed"])
        print(f"  {icon} {cid:<5} {r['detail']}")

    if failed:
        print(f"\nrecommended_action: {action}")
        print(f"flagged_by:         {', '.join(failed)}")


def print_summary(results: list):
    print(f"\n{'═' * 64}")
    print("BATCH SUMMARY")
    print(f"{'═' * 64}")
    print(f"{'Story ID':<16} {'Score':>7}  {'Status':<10}  Failed checks")
    print(f"{'─' * 64}")

    for r in results:
        icon = r["status"].split(" ")[0]
        status_word = r["status"].split(" ", 1)[1].strip()
        failed_str = ", ".join(r["failed"]) if r["failed"] else "—"
        print(
            f"{r['story_id']:<16} {r['score']:>5}/100  "
            f"{icon} {status_word:<8}  {failed_str}"
        )

    passed  = sum(1 for r in results if "PASS"   in r["status"])
    review  = sum(1 for r in results if "REVIEW" in r["status"])
    flagged = sum(1 for r in results if "FLAG"   in r["status"])
    total   = len(results)

    print(f"\nTotal: {total} stories  —  "
          f"✅ {passed} passed  ⚠️  {review} for review  🚨 {flagged} flagged")


# ─── Main ─────────────────────────────────────────────────────────────────────

def audit_story(story: dict, all_stories: list, story_index: int) -> dict:
    story_id = story.get("story_id", "unknown")
    title    = story.get("story_title", "untitled")

    print(f"\n  → Auditing {story_id}: \"{title}\"")

    structural = run_structural_checks(story)
    semantic = run_semantic_checks(story)
    anomaly = run_anomaly_checks(story, all_stories, story_index)

    score, failed = compute_score(structural, semantic, anomaly)
    print_story_report(story_id, title, score, structural, semantic, anomaly, failed)

    return {
        "story_id": story_id,
        "title":    title,
        "score":    score,
        "status":   status_label(score),
        "failed":   failed,
    }


def resolve_input_paths(raw_inputs: list[str]) -> list[Path]:
    if not raw_inputs:
        return [Path("sample_data.json")]

    paths: list[Path] = []
    for raw in raw_inputs:
        path = Path(raw)
        if not path.exists():
            raise FileNotFoundError(f"Input path not found: {raw}")
        if path.is_dir():
            json_files = sorted(p for p in path.glob("*.json") if p.is_file())
            if not json_files:
                raise FileNotFoundError(f"No JSON files found in directory: {path}")
            paths.extend(json_files)
        else:
            paths.append(path)

    return paths


def process_feed(input_path: Path, story_index_offset: int = 0) -> dict:
    with input_path.open("r") as f:
        feed = json.load(f)

    stories = feed.get("stories", [])
    print(f"Tenant:  {feed.get('tenant_name', 'unknown')}")
    print(f"Stories: {len(stories)}")
    print(f"Synced:  {feed.get('last_synced_at', 'unknown')}")

    results = []
    for idx, story in enumerate(stories):
        story_result = audit_story(story, stories, story_index_offset + idx)
        results.append(story_result)

    print_summary(results)
    return {
        "source_file": str(input_path),
        "tenant_name": feed.get("tenant_name", "unknown"),
        "story_count": len(stories),
        "results": results,
        "summary": {
            "passed": sum(1 for r in results if "PASS" in r["status"]),
            "review": sum(1 for r in results if "REVIEW" in r["status"]),
            "flagged": sum(1 for r in results if "FLAG" in r["status"]),
        },
    }


def write_report(output_path: Path, report: dict) -> None:
    output_path.parent.mkdir(parents=True, exist_ok=True)
    with output_path.open("w") as f:
        json.dump(report, f, indent=2)
    print(f"\nReport written to: {output_path}")


def build_report(input_paths: list[Path]) -> dict:
    file_reports = []
    all_results = []
    story_offset = 0

    for input_path in input_paths:
        print(f"\nLoading feed: {input_path}")
        file_report = process_feed(input_path, story_offset)
        file_reports.append(file_report)
        all_results.extend(file_report["results"])
        story_offset += file_report["story_count"]

    return {
        "generated_at": datetime.utcnow().replace(microsecond=0).isoformat() + "Z",
        "inputs": [str(path) for path in input_paths],
        "files": file_reports,
        "total_stories": len(all_results),
        "totals": {
            "passed": sum(1 for r in all_results if "PASS" in r["status"]),
            "review": sum(1 for r in all_results if "REVIEW" in r["status"]),
            "flagged": sum(1 for r in all_results if "FLAG" in r["status"]),
        },
        "results": all_results,
    }


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Audit storyteller content feeds")
    parser.add_argument(
        "inputs",
        nargs="*",
        help="One or more JSON feed files or a directory containing JSON files",
    )
    parser.add_argument(
        "--output",
        dest="output",
        help="Optional path to write the batch report JSON",
    )
    return parser.parse_args()


def main() -> None:
    args = parse_args()
    print(f"\nStoryteller Audit Pipeline")
    print(f"{'═' * 64}")

    input_paths = resolve_input_paths(args.inputs)
    report = build_report(input_paths)

    if args.output:
        write_report(Path(args.output), report)


if __name__ == "__main__":
    main()





