# Backend setup (local development)

Namma Rakshane is a prototype for development and demonstrations. It is not an
official emergency dispatch service.

## Requirements

- Python 3.10 or newer
- Git

## Create and activate the virtual environment

From the repository root, run:

```bash
cd backend
python3 -m venv .venv
source .venv/bin/activate
python -m pip install --upgrade pip
python -m pip install -r requirements.txt
```

On Windows PowerShell, activate with `.venv\\Scripts\\Activate.ps1` instead.

## Configure and run the API

Copy `.env.example` to `.env` in the repository root. The default CORS allowlist
supports the local development origins `http://localhost:5173`,
`http://localhost:5174`, `http://127.0.0.1:5173`, and
`http://127.0.0.1:5174`; set `CORS_ORIGINS` to a comma-separated list if the
frontend development servers use different ports. Do not use `*` for production.

From the `backend` directory with the virtual environment active:

```bash
uvicorn app.main:app --reload
```

The health endpoint is `http://127.0.0.1:8000/api/v1/health`. It should return:

```json
{"status":"ok"}
```

Interactive API docs are available at `http://127.0.0.1:8000/docs`.

## Run the citizen app and operator dashboard

Install the current Node.js LTS release from [nodejs.org](https://nodejs.org/en/download/)
if `node` and `npm` are not available in the terminal. Reopen VS Code after the
installer finishes, then check `node --version` and `npm --version`.

In a second terminal, run the citizen app:

```bash
cd frontend/citizen-app
cp .env.example .env
npm install
npm run dev
```

Open `http://localhost:5173`.

Open `http://localhost:5173/recipient` in a second browser or on the recipient
device and leave that page open. When a new incident is submitted, the page
polls the backend and shows an incoming-call screen. The recipient must tap
**Answer** before any audio plays. With the default mock provider settings, the
recipient page speaks the prepared English message using the browser's built-in
speech synthesis; it does not play the silent diagnostic mock WAV. The page
does not request microphone permission. This is a browser call interface, not a
cellular call and does not dial the configured demo phone number.

In a third terminal, run the operator dashboard:

```bash
cd frontend/operator-dashboard
cp .env.example .env
npm install
npm run dev
```

Open `http://localhost:5174`. Both apps use
`VITE_API_BASE_URL=http://127.0.0.1:8000/api/v1` by default. Start the backend
first so each page can connect. Localhost supports camera/geolocation APIs in
modern browsers; phone deployment requires HTTPS for those browser features.

## Free local vision analysis

Image summaries run locally with Ollama; photos are not sent to a cloud vision
provider. Install Ollama for macOS from [ollama.com/download/mac](https://ollama.com/download/mac),
then in Terminal install the compact vision model:

```bash
ollama pull qwen3-vl:2b-instruct
```

Leave Ollama running while the backend is running. The citizen app requests
analysis after you continue to the review screen. The first analysis can take
longer while the model loads. The model is about 1.9 GB and runs locally; it
may be slower on an 8 GB MacBook Air. If Ollama or the model is unavailable,
the review screen explains how to fix it and allows a manual description.

Build either frontend for production preview with `npm run build`. The
dashboard loads map tiles from OpenStreetMap and includes its attribution.

## Run backend checks

From `backend` with `.venv` active:

```bash
python -m unittest discover -s tests -v
```

The test suite uses temporary SQLite databases and mocked provider adapters. It
does not make Google Cloud or Twilio requests or place calls.

## What works without provider credentials

- Incident creation, list/detail, status updates, nullable paired GPS
  coordinates, duplicate-candidate marking, idempotency keys, and health check
  run locally.
- `TRANSLATION_MODE=mock` deliberately returns an untranslated state. It does
  not pretend to create Kannada text.
- `TTS_MODE=mock` deliberately creates a short silent WAV for local diagnostics.
  It contains no voice and is never sent to the browser call interface or
  eligible for a phone call. The recipient browser instead speaks the English
  message after the recipient taps Answer.
- Browser call notifications, script text, and status transitions are stored
  in SQLite. The local `VOICE_SCRIPT_MODEL` can refine the English script; if
  Ollama or the model is unavailable, a factual template is used. The AI visual
  summary is always labeled unverified and requires human review.
- Calls are disabled by default. This is a prototype and it does not contact
  emergency services.

## Bhashini Kannada call speech

Bhashini is the preferred call-language provider. Obtain ULCA API access and
choose a pipeline that supports English-to-Kannada translation and Kannada
text-to-speech. Set `TRANSLATION_MODE=bhashini`, `TTS_MODE=bhashini`, and fill
`BHASHINI_USER_ID`, `BHASHINI_ULCA_API_KEY`, and `BHASHINI_PIPELINE_ID` in the
root `.env`. The backend requests service IDs and inference authorization from
Bhashini's pipeline-config API, then requests Kannada text and speech. Never
put these secrets in Git, screenshots, or chat. A failed Bhashini request
prevents a Twilio phone call from sending silence or untranslated text. The
browser call instead falls back to its English speech synthesis after Answer.

The spoken message includes the report ID, incident type, report date/time in
`INCIDENT_TIMEZONE` (default `Asia/Kolkata`), readable area or GPS fallback,
and the AI-generated visual summary labeled as unverified. Twilio plays the
prepared audio automatically when the consenting demo recipient answers. This
does not prove that a person acknowledged the report.

The browser recipient interface uses the same Bhashini/Google translation and
TTS adapters when real providers are configured. A generated Kannada audio
asset is played only after Answer and only when a valid signed media link can
be produced. If translation, speech, or media signing is unavailable, the
browser falls back to English speech synthesis after Answer.

## Optional Google Kannada translation and speech

These integrations require a Google Cloud project with Cloud Translation and
Cloud Text-to-Speech enabled, billing configured, and credentials authorized
for both services. Set up Application Default Credentials in your own shell,
then use `TRANSLATION_MODE=google` and `TTS_MODE=google` in the root `.env`.
The default speech voice is `kn-IN-Standard-B`. Do not put credential JSON or
API secrets in Git, screenshots, or chat. Provider usage may incur charges.
Google fallback from Bhashini is off by default. Only set
`BHASHINI_FALLBACK_TO_GOOGLE=true` if you explicitly permit Google requests and
any associated billing.

If provider access is not ready, leave both modes as `mock`; all local incident
API features remain available.

## Optional outbound test calls (Twilio or Exotel)

The call flow is strictly opt-in and is not enabled by this repository's
defaults. It requires a provider account, permitted caller ID, consenting
recipient, and an externally reachable HTTPS URL for the provider callback.
Calls may incur charges or consume trial credits. Do not configure
emergency-service numbers.

Calls remain disabled by default. Provider trials may include limited credits,
but calls are not free indefinitely. Use a consenting test recipient and
synthetic incident data only. Do not configure 112, police, ambulance, fire, or
other public emergency numbers as demo recipients.

Only after the team has explicitly agreed on a test number and call window:

1. Add that consenting test number in E.164 format to `DEMO_TEST_CONTACT` to
   receive the current app category, including uncertain reports, or use the
   category-specific `DEMO_*_TEST_CONTACT` settings. Never use 112, police,
   ambulance, fire, or another public emergency number as a demo recipient.
2. Configure one provider in the root `.env` and set `PUBLIC_BASE_URL` to a
   public HTTPS URL that reaches this backend, including when using a temporary
   development tunnel.

   For Twilio, configure `TWILIO_ACCOUNT_SID`, `TWILIO_AUTH_TOKEN`, and
   `TWILIO_FROM_NUMBER`.

   For Exotel, configure `EXOTEL_ACCOUNT_SID`, `EXOTEL_API_KEY`,
   `EXOTEL_API_TOKEN`, `EXOTEL_CALLER_ID`, `EXOTEL_FLOW_APP_ID`, and
   `EXOTEL_WEBHOOK_SECRET`. Set `EXOTEL_REGION=in` for an India account. In the
   Exotel dashboard, create and publish a voice flow with a Greeting applet.
   Set the Greeting applet's dynamic text URL to
   `<PUBLIC_BASE_URL>/api/v1/webhooks/exotel/announcement?secret=<EXOTEL_WEBHOOK_SECRET>`;
   `PUBLIC_BASE_URL` must already include `https://` (for example,
   `https://your-demo.trycloudflare.com`).
   The endpoint supplies a short factual English message for Exotel's trial
   TTS voice after the recipient answers. For Exotel call-state callbacks,
   configure `PUBLIC_BASE_URL` and the same webhook secret in the backend.
3. Generate separate random secrets for `MEDIA_SIGNING_SECRET` and
   `OPERATOR_API_TOKEN`; run this twice and use a different result for each:

   ```bash
   python -c 'import secrets; print(secrets.token_urlsafe(32))'
   ```

   Never reuse a provider token for either purpose.
4. For Twilio, configure Bhashini (or Google) translation and speech, and
   verify the generated Kannada audio before calling. For Exotel, Bhashini is
   optional: the configured Greeting applet speaks a factual English fallback
   with Exotel's trial TTS voice. Review that message before placing the test
   call. Silent/mock audio is never called.
5. For one manually requested test call, set `CALL_MODE=twilio` or
   `CALL_MODE=exotel` and `CALLS_ENABLED=true`, leave
   `AUTO_TEST_CALLS_ENABLED=false`, and send
   `POST /api/v1/incidents/{id}/test-call` with
   `Authorization: Bearer <OPERATOR_API_TOKEN>`.
6. Keep `AUTO_TEST_CALLS_ENABLED=false` for this first test. Only enable it for
   a planned, supervised demo where the configured demo recipient(s) have
   explicitly consented.

Twilio callbacks are signature-validated; Exotel callbacks and its dynamic
greeting URL require a private random URL token. Provider call creation is not
retried after a network timeout because the first request may already have
placed the call; the state becomes `unknown` for operator review. Callback
progress can set `call_status` to `answered` or `completed`, but
`human_acknowledged` stays false because there is no acknowledgement
interaction. Exotel TTS uses its trial voice and reads an English fallback; it
does not provide verified Kannada speech through this integration.

## Photo storage and known limits

The citizen app can submit a report with an attached photo to
`POST /api/v1/incidents/with-photo`. Install backend dependencies after pulling
this change (`python -m pip install -r requirements.txt`) to add multipart form
support. GPS coordinates and a JPEG, PNG, or WebP photo (maximum 8 MB) are
stored with the incident in the backend's local SQLite database and
`backend/storage/incident_photos` directory. The operator dashboard displays
the submitted photo. The local Ollama model can generate a visual summary when
installed and running; the model only produces a draft and a person must
review it. After GPS capture, the review page automatically requests a free
BigDataCloud locality/city lookup. The phone sends its coordinates and IP
directly to BigDataCloud. This lookup does not return a street address. The
backend stores the returned area name with the report; if lookup fails, GPS
coordinates remain available and are used in the call script. When GPS
permission is unavailable, both coordinates remain null and the report still
appears in the list.
