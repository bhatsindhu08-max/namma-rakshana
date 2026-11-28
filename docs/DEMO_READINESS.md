# Demo checklist and five-minute walkthrough

## Before the demo

- [ ] Install Python and Node.js LTS; install each frontend's npm dependencies.
- [ ] Copy `.env.example` to the root `.env` and both frontend `.env` files.
- [ ] Start the backend, citizen app, and operator dashboard in three terminals.
- [ ] Confirm `http://127.0.0.1:8000/api/v1/health` returns `{"status":"ok"}`.
- [ ] Confirm citizen app at `http://localhost:5173` and dashboard at
      `http://localhost:5174` both load.
- [ ] Test camera permission and retake on the demo device; skip the photo if
      the browser has no camera.
- [ ] Test location allowed and denied. Null GPS should submit and appear only
      in the incident list, not on the map.
- [ ] Submit one report with each witness question answered and one without
      GPS. Confirm the report ID and dashboard details.
- [ ] Change a report status and check the updated status appears in the queue.
- [ ] Verify uncertain/no-clear-emergency reports are visibly marked and
      possible duplicates remain listed.
- [ ] Keep translation/TTS in mock mode and calls disabled unless Google,
      Twilio, HTTPS callbacks, and consenting test numbers have been arranged.
- [ ] Keep a phone ready to call 112 directly if the demo scenario indicates a
      real emergency.

## Five-minute walkthrough

1. **0:00–0:40 — Explain scope.** “This is a reporting and review prototype,
   not an emergency dispatch service. For urgent help, call 112.” Show the
   visible 112 control.
2. **0:40–1:30 — Citizen report.** Capture a photo, review the local vision
   draft, and request GPS. If a readable area name is useful, explain the
   BigDataCloud notice and tap the optional lookup.
3. **1:30–2:00 — Submit.** Submit the report and show its server-returned ID,
   `new` status, and human-review requirement. The photo is stored locally and
   the AI summary is a draft for review.
4. **2:00–3:30 — Operator review.** Open the dashboard. Find the new report in
   the queue, open its detail view, inspect witness observations and GPS marker,
   then update status. Show that reports without coordinates remain in the
   queue.
5. **3:30–4:20 — Duplicate and uncertainty.** Explain duplicate candidates are
   flagged for human comparison, not deleted. Point out “not AI analysis” and
   confidence-unavailable labels.
6. **4:20–5:00 — Call behavior and next work.** Show the explicit mock call
  state and explain no phone call occurs by default. Describe provider setup,
  photo upload/vision, address lookup, and production authentication as future
  work.

## Features: implemented, simulated, and pending

| Area | Current behavior |
| --- | --- |
| Incident API and SQLite | Implemented locally; tested. |
| Citizen submission | Creates an incident and stores an attached photo locally. |
| GPS | Real browser location when granted; otherwise both coordinates are null. |
| Map and incident queue | Real backend data; null-coordinate reports have no marker. |
| Duplicate review | Candidate flag and IDs; operator decides what to do. |
| AI image analysis | Local Ollama vision draft; human must review it. |
| Kannada translation/TTS | Provider adapters available; mock defaults do not claim translation or speech. |
| Outbound calls | Disabled by default; requires supervised provider/test-number setup. |
| Operator login | Not implemented; dashboard explicitly warns it has no authentication. |
| Readable area lookup | Optional BigDataCloud lookup for locality/city; sends coordinates and phone IP to provider; no street address. |
