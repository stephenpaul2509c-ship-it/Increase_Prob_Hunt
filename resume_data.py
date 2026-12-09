"""Candidate resume loader.

Priority:
1. `resume_data_local.py` (gitignored, used locally / when bundled privately)
2. Environment variables (`RESUME_TEXT`, `CANDIDATE_NAME`, optional `RESUME_JSON`)
3. Safe empty template fallback (so public CI / tests run without PII)
"""
from __future__ import annotations

import json
import os

CANDIDATE_NAME = os.getenv("CANDIDATE_NAME", "Candidate")
CANDIDATE_EMAIL = os.getenv("CANDIDATE_EMAIL", "")
CANDIDATE_PHONE = os.getenv("CANDIDATE_PHONE", "")
CANDIDATE_LOCATION = os.getenv("CANDIDATE_LOCATION", "")
PORTFOLIO = os.getenv("CANDIDATE_PORTFOLIO", "")
GITHUB = os.getenv("CANDIDATE_GITHUB", "")
LINKEDIN = os.getenv("CANDIDATE_LINKEDIN", "")
CANDIDATE_EXPERIENCE = os.getenv("CANDIDATE_EXPERIENCE", "")
TARGET_ROLES: list[str] = []
SKILLS_SUMMARY = ""

FULL_RESUME_TEXT = os.getenv("RESUME_TEXT", "").strip()
BASE_STRUCTURED_RESUME: dict = {
    "personal": {
        "name": CANDIDATE_NAME,
        "title": "",
        "location": CANDIDATE_LOCATION,
        "phone": CANDIDATE_PHONE,
        "email": CANDIDATE_EMAIL,
        "portfolio": PORTFOLIO,
        "linkedin": LINKEDIN,
        "github": GITHUB,
    },
    "summary": "",
    "skills": {},
    "experience": [],
    "projects": [],
    "education": [],
}

_raw_json = os.getenv("RESUME_JSON", "").strip()
if _raw_json:
    try:
        parsed = json.loads(_raw_json)
        if isinstance(parsed, dict):
            BASE_STRUCTURED_RESUME = parsed
    except Exception:
        pass

try:
    import resume_data_local as _local  # type: ignore

    CANDIDATE_NAME = getattr(_local, "CANDIDATE_NAME", CANDIDATE_NAME)
    CANDIDATE_EMAIL = getattr(_local, "CANDIDATE_EMAIL", CANDIDATE_EMAIL)
    CANDIDATE_PHONE = getattr(_local, "CANDIDATE_PHONE", CANDIDATE_PHONE)
    CANDIDATE_LOCATION = getattr(_local, "CANDIDATE_LOCATION", CANDIDATE_LOCATION)
    PORTFOLIO = getattr(_local, "PORTFOLIO", PORTFOLIO)
    GITHUB = getattr(_local, "GITHUB", GITHUB)
    LINKEDIN = getattr(_local, "LINKEDIN", LINKEDIN)
    CANDIDATE_EXPERIENCE = getattr(_local, "CANDIDATE_EXPERIENCE", CANDIDATE_EXPERIENCE)
    TARGET_ROLES = getattr(_local, "TARGET_ROLES", TARGET_ROLES)
    SKILLS_SUMMARY = getattr(_local, "SKILLS_SUMMARY", SKILLS_SUMMARY)
    if not FULL_RESUME_TEXT:
        FULL_RESUME_TEXT = getattr(_local, "FULL_RESUME_TEXT", "")
    BASE_STRUCTURED_RESUME = getattr(_local, "BASE_STRUCTURED_RESUME", BASE_STRUCTURED_RESUME)
except ImportError:
    pass
