"""Public company ATS collectors for Greenhouse, Lever, and Ashby.

Only documented, read-only job-board endpoints are used. The board registry is
local configuration; arbitrary endpoint URLs are deliberately not accepted.
"""
from __future__ import annotations

import html
import json
import os
import re
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

import requests
from bs4 import BeautifulSoup

from job_identity import job_key
from storage import Repository, now as storage_now
from utils import classify_job_track, extract_valid_recruiter_email


DEFAULT_REGISTRY = Path(__file__).with_name("ats_boards.json")
SUPPORTED_ATS = {"greenhouse", "lever", "ashby"}
SLUG_PATTERN = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,100}$")
INDIA_TERMS = (
    "india", "bengaluru", "bangalore", "hyderabad", "pune", "chennai",
    "noida", "gurugram", "gurgaon", "mumbai", "delhi", "kolkata",
    "coimbatore", "ahmedabad", "kerala", "karnataka", "telangana",
    "tamil nadu", "maharashtra",
)
GLOBAL_REMOTE_TERMS = ("worldwide", "anywhere", "global remote", "remote - global")
ENGINEERING_TITLE_PATTERNS = (
    r"\bai(?:/ml)? engineer\b", r"\bartificial intelligence engineer\b",
    r"\bml/ai engineer\b", r"\bmachine learning engineer\b",
    r"\bmachine learning\b.*\bengineer\b", r"\bml engineer\b",
    r"\bcomputer vision\b", r"\bvision engineer\b", r"\bapplied ai\b",
    r"\bdeep learning\b", r"\bmlops\b", r"\bresearch scientist\b",
    r"\bsoftware engineer.*(?:ai|ml|machine learning|vision)\b",
    r"\bgenerative ai\b", r"\bgenai\b", r"\bllm\b", r"\brag engineer\b",
    r"\bnlp engineer\b", r"\bgeoai\b", r"\bgeospatial.*(?:ai|machine learning|engineer|scientist)\b",
    r"\bgis\b.*(?:developer|engineer|ai|ml)\b",
    r"\bdata scientist\b", r"\bai research engineer\b", r"\bai developer\b",
    r"\bai automation engineer\b", r"\bai solutions? engineer\b",
)
ANNOTATION_TITLE_PATTERNS = (
    r"\bdata annotat", r"\bdata label", r"\bimage label", r"\bvideo label",
    r"\bai trainer\b", r"\brlhf\b", r"\bllm evaluator\b",
    r"\bmodel evaluator\b", r"\bai data specialist\b", r"\bprompt evaluator\b",
)


def _bool_env(name: str, default: bool = False) -> bool:
    return os.getenv(name, "true" if default else "false").strip().lower() in {"1", "true", "yes", "on"}


def load_board_registry(path: str | os.PathLike[str] | None = None) -> list[dict[str, Any]]:
    """Load and validate enabled board definitions from JSON."""
    registry_path = Path(path or os.getenv("ATS_BOARD_REGISTRY") or DEFAULT_REGISTRY)
    if not registry_path.exists():
        print(f"  ATS registry not found: {registry_path}")
        return []
    raw = json.loads(registry_path.read_text(encoding="utf-8"))
    entries = raw.get("boards", []) if isinstance(raw, dict) else raw
    if not isinstance(entries, list):
        raise ValueError("ATS board registry must contain a 'boards' array")

    boards = []
    seen = set()
    for index, entry in enumerate(entries):
        if not isinstance(entry, dict) or entry.get("enabled", True) is False:
            continue
        ats = str(entry.get("ats", "")).strip().lower()
        slug = str(entry.get("slug", "")).strip()
        company = str(entry.get("company", "")).strip()
        if ats not in SUPPORTED_ATS:
            raise ValueError(f"Unsupported ATS at registry entry {index}: {ats!r}")
        if not SLUG_PATTERN.fullmatch(slug):
            raise ValueError(f"Unsafe or invalid ATS slug at registry entry {index}")
        if not company:
            raise ValueError(f"Missing company at ATS registry entry {index}")
        if entry.get("locations") is not None and not isinstance(entry.get("locations"), list):
            raise ValueError(f"ATS locations must be an array at registry entry {index}")
        identity = (ats, slug.casefold())
        if identity in seen:
            continue
        seen.add(identity)
        boards.append({**entry, "ats": ats, "slug": slug, "company": company})
    return boards


def board_endpoint(board: dict[str, Any]) -> str:
    """Construct a fixed, documented public endpoint (prevents registry SSRF)."""
    ats, slug = board["ats"], board["slug"]
    if ats == "greenhouse":
        return f"https://boards-api.greenhouse.io/v1/boards/{slug}/jobs?content=true"
    if ats == "lever":
        return f"https://api.lever.co/v0/postings/{slug}?mode=json"
    if ats == "ashby":
        return f"https://api.ashbyhq.com/posting-api/job-board/{slug}?includeCompensation=true"
    raise ValueError(f"Unsupported ATS: {ats}")


def _plain_text(value: Any) -> str:
    if not value:
        return ""
    return " ".join(BeautifulSoup(html.unescape(str(value)), "html.parser").get_text(" ", strip=True).split())


def _parse_time(value: Any) -> datetime | None:
    if value in (None, ""):
        return None
    if isinstance(value, (int, float)):
        seconds = float(value) / 1000 if float(value) > 10_000_000_000 else float(value)
        try:
            return datetime.fromtimestamp(seconds, tz=timezone.utc)
        except (ValueError, OSError, OverflowError):
            return None
    text = str(value).strip()
    if text.isdigit():
        return _parse_time(int(text))
    try:
        parsed = datetime.fromisoformat(text.replace("Z", "+00:00"))
        return parsed.replace(tzinfo=timezone.utc) if parsed.tzinfo is None else parsed.astimezone(timezone.utc)
    except ValueError:
        return None


def _age_label(value: datetime | None, date_kind: str) -> str:
    if value is None:
        return "Date not verified"
    seconds = max(0, int((datetime.now(timezone.utc) - value).total_seconds()))
    if seconds < 60:
        age = "just now"
    elif seconds < 3600:
        minutes = seconds // 60
        age = f"{minutes} minute{'s' if minutes != 1 else ''} ago"
    elif seconds < 86400:
        hours = seconds // 3600
        age = f"{hours} hour{'s' if hours != 1 else ''} ago"
    else:
        days = seconds // 86400
        age = f"{days} day{'s' if days != 1 else ''} ago"
    return f"{date_kind} {age}"


def _greenhouse_rows(board: dict[str, Any], payload: Any) -> list[dict[str, Any]]:
    rows = payload.get("jobs", []) if isinstance(payload, dict) else []
    result = []
    for row in rows:
        location = row.get("location") or {}
        result.append({
            "source_job_id": str(row.get("id") or ""), "title": row.get("title"),
            "company": board["company"],
            "location": location.get("name") if isinstance(location, dict) else location,
            "description_snippet": _plain_text(row.get("content")),
            "direct_link": row.get("absolute_url"), "source_time": row.get("updated_at"),
            "date_kind": "Updated",
        })
    return result


def _lever_rows(board: dict[str, Any], payload: Any) -> list[dict[str, Any]]:
    result = []
    for row in payload if isinstance(payload, list) else []:
        categories = row.get("categories") or {}
        locations = categories.get("allLocations") or []
        location = ", ".join(str(item) for item in locations if item) or categories.get("location")
        result.append({
            "source_job_id": str(row.get("id") or ""), "title": row.get("text"),
            "company": board["company"], "location": location,
            "description_snippet": _plain_text(row.get("descriptionPlain") or row.get("description")),
            "direct_link": row.get("hostedUrl") or row.get("applyUrl"),
            "source_time": row.get("createdAt"), "date_kind": "Published",
        })
    return result


def _ashby_rows(board: dict[str, Any], payload: Any) -> list[dict[str, Any]]:
    rows = payload.get("jobs", []) if isinstance(payload, dict) else []
    result = []
    for row in rows:
        if row.get("isListed") is False:
            continue
        result.append({
            "source_job_id": str(row.get("id") or row.get("jobUrl") or ""),
            "title": row.get("title"), "company": board["company"],
            "location": row.get("location"),
            "description_snippet": _plain_text(row.get("descriptionPlain") or row.get("descriptionHtml") or row.get("description")),
            "direct_link": row.get("jobUrl") or row.get("applyUrl"),
            "source_time": row.get("publishedAt") or row.get("createdAt"),
            "date_kind": "Published",
        })
    return result


def parse_board_jobs(board: dict[str, Any], payload: Any) -> list[dict[str, Any]]:
    parsers = {"greenhouse": _greenhouse_rows, "lever": _lever_rows, "ashby": _ashby_rows}
    return parsers[board["ats"]](board, payload)


def _target_title(title: str, track: str) -> bool:
    text = (title or "").casefold()
    engineering = any(re.search(pattern, text) for pattern in ENGINEERING_TITLE_PATTERNS)
    annotation = any(re.search(pattern, text) for pattern in ANNOTATION_TITLE_PATTERNS)
    if track == "engineering":
        return engineering and not annotation
    if track == "annotation":
        return annotation
    return engineering or annotation


def _target_location(location: str, board: dict[str, Any]) -> bool:
    text = " ".join((location or "").casefold().split())
    configured = [str(term).casefold() for term in board.get("locations", []) if str(term).strip()]
    if configured:
        return any(term in text for term in configured)
    if any(term in text for term in INDIA_TERMS + GLOBAL_REMOTE_TERMS):
        return True
    return _bool_env("ATS_ALLOW_GLOBAL_REMOTE") and text in {"remote", "remote-first", "distributed"}


def _fetch_board(board: dict[str, Any], timeout: float) -> list[dict[str, Any]]:
    response = requests.get(
        board_endpoint(board),
        headers={"Accept": "application/json", "User-Agent": "StephenJobHunter/1.0 (+personal job search)"},
        timeout=timeout,
    )
    response.raise_for_status()
    return parse_board_jobs(board, response.json())


def _remember_seen(jobs: list[dict[str, Any]]) -> dict[str, str]:
    """Persist first/last observation without marking a card as delivered."""
    def operation(history):
        records = history.setdefault("ats_seen", {})
        observed_at = storage_now()
        first_seen = {}
        for job in jobs:
            key = job_key(job.get("title", ""), job.get("company", ""), job.get("direct_link", ""))
            record = records.setdefault(key, {
                "id": key, "first_seen_at": observed_at, "title": job.get("title", ""),
                "company": job.get("company", ""), "source": job.get("source", ""),
                "source_job_id": job.get("source_job_id", ""),
                "source_published_at": job.get("source_published_at", ""),
            })
            record["last_seen_at"] = observed_at
            first_seen[key] = record["first_seen_at"]
        return first_seen
    return Repository().mutate(operation)


def fetch_ats_jobs(track: str = "all", registry_path: str | os.PathLike[str] | None = None) -> list[dict[str, Any]]:
    """Fetch fresh targeted jobs from configured public company ATS boards."""
    if not _bool_env("ENABLE_ATS_SCRAPER", True):
        return []
    boards = load_board_registry(registry_path)
    if not boards:
        return []

    lookback_hours = max(1, min(int(os.getenv("ATS_LOOKBACK_HOURS", "72")), 24 * 14))
    cutoff = datetime.now(timezone.utc) - timedelta(hours=lookback_hours)
    include_undated = _bool_env("ATS_INCLUDE_UNDATED", False)
    timeout = max(3.0, min(float(os.getenv("ATS_REQUEST_TIMEOUT", "12")), 30.0))
    max_results = max(1, min(int(os.getenv("ATS_MAX_RESULTS", "60")), 200))
    collected = []

    print(f"Scanning {len(boards)} direct company ATS boards (Greenhouse / Lever / Ashby)...")
    with ThreadPoolExecutor(max_workers=min(6, len(boards)), thread_name_prefix="ats-board") as pool:
        futures = {pool.submit(_fetch_board, board, timeout): board for board in boards}
        for future in as_completed(futures):
            board = futures[future]
            try:
                rows = future.result()
            except Exception as exc:
                print(f"  ATS {board['ats']} board failed for {board['company']}: {type(exc).__name__}: {str(exc)[:160]}")
                continue
            accepted = 0
            for row in rows:
                title = str(row.get("title") or "").strip()
                location = str(row.get("location") or "").strip()
                link = str(row.get("direct_link") or "").strip()
                if not title or not link or not _target_title(title, track) or not _target_location(location, board):
                    continue
                source_time = _parse_time(row.pop("source_time", None))
                if source_time is None and not include_undated:
                    continue
                if source_time is not None and source_time < cutoff:
                    continue
                job_track = classify_job_track(title, row.get("company", ""), row.get("description_snippet", ""))
                if job_track not in {"engineering", "annotation"} or (track != "all" and job_track != track):
                    continue
                source_name = f"Company ATS ({board['ats'].title()})"
                row.update({
                    "source": source_name, "ats": board["ats"], "ats_board": board["slug"],
                    "source_published_at": source_time.isoformat() if source_time else "",
                    "posted_time": _age_label(source_time, row.pop("date_kind", "Published")),
                    "apply_type": "Company Website",
                    "recruiter_email": extract_valid_recruiter_email(row.get("description_snippet", "")),
                    "recruiter_link": "https://www.linkedin.com/search/results/people/?keywords=" + requests.utils.quote(
                        row.get("company", "") + " talent acquisition technical recruiter"
                    ),
                    "track": job_track,
                })
                collected.append(row)
                accepted += 1
            print(f"  {board['company']} ({board['ats']}): {accepted} fresh targeted role(s)")

    unique = {}
    for job in collected:
        unique.setdefault(job_key(job.get("title", ""), job.get("company", ""), job.get("direct_link", "")), job)
    jobs = list(unique.values())
    jobs.sort(key=lambda item: item.get("source_published_at", ""), reverse=True)
    jobs = jobs[:max_results]
    first_seen = _remember_seen(jobs) if jobs else {}
    for job in jobs:
        key = job_key(job.get("title", ""), job.get("company", ""), job.get("direct_link", ""))
        job["first_seen_at"] = first_seen.get(key, "")
    print(f"Direct ATS scan finished: {len(jobs)} fresh targeted job(s)")
    return jobs


if __name__ == "__main__":
    # Network smoke test only: records observations but never sends Telegram/email.
    for item in fetch_ats_jobs(os.getenv("HUNT_TRACK", "all")):
        print(f"[{item['source']}] {item['title']} at {item['company']} ({item['location']})")
