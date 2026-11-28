# Namma Rakshane

Namma Rakshane is a Bengaluru community incident-reporting prototype. A citizen
can submit an observation and optional GPS coordinates; demo operators can
review reports on a map and update their status.

> **Prototype notice:** This project does not dispatch emergency services.
> Call 112 directly if someone needs urgent help. The citizen app includes a
> `tel:112` button and never auto-dials it.

## Project status

- **Implemented locally:** FastAPI/SQLite incident API, paired nullable GPS,
  duplicate-candidate review, idempotent incident submissions, camera-only
  capture preview, citizen report form, operator incident queue and map, and
  operator status updates.
- **Provider adapters present, disabled by default:** Google Kannada
  translation/text-to-speech and supervised Twilio demo calls. These require
  provider configuration and consenting test recipients.
- **Simulated:** With default settings, translation is explicitly marked
  untranslated and TTS is explicitly marked silent mock audio.
- **Not implemented:** Photo upload/storage/vision analysis, address
  reverse-geocoding, production operator authentication, and official emergency
  dispatch. The current agreed API accepts JSON and `image_reference` only.

See [docs/API_CONTRACT.md](docs/API_CONTRACT.md) for exact request and response
shapes and [docs/SETUP.md](docs/SETUP.md) for local setup and provider notes.

## Requirements

- Python 3.10+
- Node.js LTS and npm for both frontends
- Git

## Local demo

Create and start the backend:

```bash
cd backend
python3 -m venv .venv
source .venv/bin/activate
python -m pip install -r requirements.txt
cd ..
cp .env.example .env
cd backend
python -m uvicorn app.main:app --reload
```

Open another terminal for the citizen app:

```bash
cd frontend/citizen-app
cp .env.example .env
npm install
npm run dev
```

Open `http://localhost:5173`.

Open another terminal for the operator dashboard:

```bash
cd frontend/operator-dashboard
cp .env.example .env
npm install
npm run dev
```

Open `http://localhost:5174`. Interactive API documentation is at
`http://127.0.0.1:8000/docs`.

Run backend checks from `backend/`:

```bash
source .venv/bin/activate
python -m unittest discover -s tests -v
```

The browser photo preview is intentionally local only; the current API does
not accept or analyze the captured image. The citizen's description/category
are self-reported, not AI results. Reports without GPS remain in the queue and
are omitted from the operator map. The dashboard is a demo surface without
authentication and should stay local until operator access is implemented.
