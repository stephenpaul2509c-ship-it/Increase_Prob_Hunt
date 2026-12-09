# Direct company ATS job sources

The cloud scan can read published vacancies directly from Greenhouse, Lever,
and Ashby. These connectors use the platforms' public, read-only job-board
endpoints. They do not log in, submit applications, or scrape search-result
pages.

## Default behavior

- The board list is [`ats_boards.json`](ats_boards.json).
- Only AI/ML/CV/GeoAI/GenAI and annotation/evaluation titles are considered.
- Only India locations and explicitly global/anywhere remote locations pass.
- Jobs older than 72 hours are ignored.
- Jobs without a verifiable source date are ignored to prevent a first-run flood.
- Existing seniority, unwanted-role, track-isolation, AI-score, and Telegram
  delivery rules still run after ATS collection.
- `first_seen_at` and `last_seen_at` are stored in the `ats_seen` collection.
  A job is added to `shown_jobs` only after Telegram confirms delivery.

## Add a company

Find the public careers URL and copy its final board name:

| Careers URL | Registry values |
| --- | --- |
| `https://job-boards.greenhouse.io/acme` | `"ats": "greenhouse", "slug": "acme"` |
| `https://jobs.lever.co/acme` | `"ats": "lever", "slug": "acme"` |
| `https://jobs.ashbyhq.com/acme` | `"ats": "ashby", "slug": "acme"` |

Then add an entry:

```json
{"company": "Acme", "ats": "greenhouse", "slug": "acme", "enabled": true}
```

An optional `locations` array overrides the default India/global location
terms for that board:

```json
{
  "company": "Acme",
  "ats": "lever",
  "slug": "acme",
  "locations": ["India", "Bengaluru", "Remote - India"],
  "enabled": true
}
```

The registry accepts only a supported ATS name and a simple board slug. It does
not accept arbitrary request URLs.

## Environment controls

| Variable | Default | Purpose |
| --- | ---: | --- |
| `ENABLE_ATS_SCRAPER` | `true` | Enable direct ATS collection in cloud mode. |
| `ATS_LOOKBACK_HOURS` | `72` | Accept source dates this many hours old; range 1–336. |
| `ATS_INCLUDE_UNDATED` | `false` | Include jobs lacking a source date. Keep false for normal operation. |
| `ATS_MAX_RESULTS` | `60` | Maximum fresh ATS jobs passed into the common pipeline. |
| `ATS_REQUEST_TIMEOUT` | `12` | Per-board HTTP timeout in seconds. |
| `ATS_ALLOW_GLOBAL_REMOTE` | `false` | Accept a location containing only `Remote`; may include roles unavailable in India. |
| `ATS_BOARD_REGISTRY` | `ats_boards.json` | Optional alternate local registry path. |

## Safe smoke test

This command reads ATS boards and records observation timestamps. It does not
call Telegram, Gmail, or Gemini:

```powershell
.\.venv\Scripts\python.exe ats_scraper.py
```

The full cloud hunt continues to run through `hunter.py`; the ATS jobs are
normalized into the same dictionaries used by all other sources.
