# Dashboard

A Streamlit dashboard on `127.0.0.1:8502`, driven by the supervised-control API on `127.0.0.1:8711`.

```powershell
pip install -e ".[dashboard]"
.\scripts\start-dashboard.ps1      # starts the control API (if not running) and the dashboard
```

The script creates a control token for the session if `DEEP_RESEARCH_CONTROL_TOKEN` is not set. It never prints the token.

| Page | What it does |
|---|---|
| Dashboard | Welcome banner, four stat tiles (total, completed, in progress, average completion time), recent researches, upcoming reminders, tool usage, source types and the honest status line |
| Interview Tour 🎤 | Eight-step guided checklist (6–8 minutes) linking to each relevant page, with talking points and a reminder never to show real tokens or personal paths |
| New Research | Ask a Question / Upload Files (PDF, DOCX, PPTX, TXT, MD, images) / From URL (any public web page, read as a cited source in live mode, or a direct PDF/document/image link; every hop is SSRF-checked), research approval mode (Pre-select / Step-by-step / Auto) and the default mode from **Settings → General → Default research mode**. Starting a run opens the live run view with Approve / Reject, Pause / Resume / Stop |
| My Researches | Searchable, filterable list with tags and status; opens the report (Markdown, per-claim confidence, numbered citations with credibility badges, PDF / DOCX / PPTX / JSON / Markdown download) or the live run. The report page has a **Verification / Evidence** panel (claims, evidence IDs, sources, verdicts, external API calls, estimated cost), **Ask this report** (grounded follow-up chat), **Notes & reminders** and **Share** (static HTML, revocable read-only link with an expiry in days, 0 = never; the list shows active/revoked/expired and the expiry time) tabs |
| Knowledge Base | Reports, claims and uploaded files from all runs |
| Sources | Source types and every cited source with its credibility badge, de-duplicated across reports |
| Tools & Integration | The engine's real tools with their current state, plus Provider Health |
| Settings | General (saved to `dashboard_runs/prefs.json`) — theme, time zone, **Default research mode** (`offline` / `live`; this replaces the old "Web Search toggle = live mode"), items in Recent Researches and **Interview / Demo Mode**; Research (approval policy, engine limits), Profile & Preferences (saved topics, preferred/blocked sources and domains, default depth), Reminders (local only; the Dashboard's Reminders **Manage** link opens this tab via `?page=settings&tab=reminders`), Account (masked API keys) |

All counts come from the control API and the runs saved under `dashboard_runs/`. Audio and video analysis shows its real state (off / not installed / on) from `ADR_MEDIA_*` and the installed `media` extra; uploads of MP3/WAV/M4A/OGG/FLAC/MP4/WEBM/MOV/MKV and YouTube links are accepted only when it is on. Chat history, profile, notes, reminders and shares are stored in PostgreSQL (logical store id `data/assistant.db`; see [ASSISTANT.md](ASSISTANT.md)).

Credibility badges (High / Medium / Unverified / Low, or Provided for your own files) come from a domain heuristic; hover for the reason. Claim confidence scores each cited statement by the number of distinct sources and their credibility, lowered for hedged wording. Times are shown in IST (`DEEP_RESEARCH_DISPLAY_TZ` to change).
## Live Research View

On a run's live screen, the left panel stacks the real sources the agents read (web pages from search hits and fetched pages, plus attached files) as overlapping cards that slide in as they arrive; the right panel is a green terminal tailing the run log: plan tasks, search queries, fetched sources, evaluator verdicts and step approvals. Everything comes from `/control/runs/{id}/logs`; the orchestrator emits these events through an optional `trace()` hook on the step gate. Offline mode has no web sources, so the card stack stays empty there.

## Interview / Demo Mode

Settings → General → **Interview / Demo Mode** is for screen shares and interviews. It is stored in `dashboard_runs/prefs.json` (default off) and only changes the UI; it never rewrites your saved research mode. When on:

- The **Default research mode** selector is forced to Offline demo and disabled (the saved preference is kept unchanged).
- Risky controls are disabled: Approve / Reject, Pause / Resume / Stop, Create share link / Revoke, note and reminder Delete, lesson delete, Save key (and its password field), Auto-approve low-risk steps / Save policy, Re-check backends, Sync graph to Neo4j and Save copy / Save profile.
- Share tokens, credential-bearing URLs and local/personal paths (e.g. `C:\Users\…`, `/home/…`) are masked, and error messages are redacted, before display.
- A **Demo Mode ON · controls locked** badge appears in the topbar and on the Dashboard.

With Demo Mode off the dashboard behaves exactly as before. Turn it off again in Settings → General for normal use.

## Interview Tour 🎤

The **Interview Tour 🎤** nav page is an 8-step checklist (recommended flow: 6–8 minutes): Dashboard, New Research (approval mode), Live View (steps/sources), Report (evidence/verification panel), Knowledge Base (graph), Sources + Tools honest states, Identity & Learning, and Settings (Demo Mode on/off and limitations). Each step has a talking point and a link to the relevant page. Do not show real tokens or personal filesystem paths while presenting.

## Verification / Evidence panel and honest status wording

Each report has a **Verification / Evidence** panel built only from the run's real data: claim count, evidence-ID count, source count, verdict / support / contradiction counts, external API calls from `runtime.usage`, estimated cost (`₹0 in offline mode`, otherwise the recorded estimate) and the static test-suite line `Full suite: 1674 passed / 58 skipped (v1.2.0)`. Values that were not recorded are shown as "not recorded" — nothing is invented.

Status wording is deliberately conservative: the Dashboard and Providers pages derive the free-model statement from provider health and point to [docs/policies/MODEL_POLICY.md](policies/MODEL_POLICY.md) instead of blanket assertions, and the sidebar reports `28/28 tasks implemented · 56 High CVEs documented` rather than "100% capabilities shipped".
