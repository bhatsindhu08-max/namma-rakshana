# Namma Rakshane API Contract

**Status:** Agreed with the frontend/operator-dashboard teammate.

Base path: `/api/v1`

This is a prototype API. It does not dispatch official emergency services.

## Categories and statuses

Accepted categories:

- `road_accident`
- `possible_visible_injury`
- `fire_smoke`
- `other_hazard`
- `no_clear_emergency`
- `uncertain`

Incident statuses: `new`, `reviewing`, `resolved`, `closed`.

Call statuses: `not_started`, `queued`, `initiated`, `ringing`, `answered`,
`completed`, `failed`, `unknown`.

## Create an incident

`POST /api/v1/incidents` accepts JSON when no photo is attached. Required
fields are `category`, `ai_summary`, `latitude`, and `longitude`. Coordinates
are each `number | null` and must be provided together: both numeric or both
`null` when GPS is unavailable. A request with only one coordinate, or one
`null` and one numeric coordinate, returns `422 Unprocessable Entity`.
`confidence` may be a number from 0 to 1 or `null`; `needs_human_review` defaults to `true`;
`address` and `image_reference` may be strings or `null`; and
`witness_answers` defaults to an empty object.

When a citizen attaches a photo, use `POST /api/v1/incidents/with-photo` as
`multipart/form-data`. Send the same incident fields as a JSON string in the
`report_json` form field, and attach the image as `photo`. Supported photo
types are JPEG, PNG, and WebP, up to 8 MB. The backend validates the image,
stores it locally under `backend/storage/incident_photos` (or
`INCIDENT_PHOTO_DIR`), and associates it with the incident. The response's
`image_reference` is a content hash reference; retrieve the photo with
`GET /api/v1/incidents/{id}/photo`. It is stored on this backend and used by
the local Ollama model for optional draft analysis. When using the temporary
Cloudflare phone tunnel, photo and report requests are relayed through
Cloudflare before reaching this Mac.
GPS coordinates are stored in the same incident record. If browser GPS is
denied or unavailable, both coordinates may be `null` while the photo is
still uploaded.

On the review screen, the citizen app first calls
`POST /api/v1/incidents/analyze-photo` with a `photo` multipart field. This
endpoint uses the local Ollama model named by `LOCAL_VISION_MODEL` and returns
`{"summary":"...","model":"...","provider":"local"}`. The image is
sent only to the Ollama server at `OLLAMA_BASE_URL` (default
`http://127.0.0.1:11434`); no cloud vision provider is used. If Ollama or its
model is not running, the endpoint returns `503` with setup details and the
citizen can enter a description manually. The AI text is only a draft and
requires human review.

Clients may send an optional `Idempotency-Key` header (1–128 characters). A
retry with the same key and same request returns the original incident without
creating another. Reusing the key with a different body returns `409 Conflict`.

Example request:

```json
{
  "category": "uncertain",
  "ai_summary": "Smoke-like haze is visible; the cause is unclear.",
  "confidence": 0.35,
  "needs_human_review": true,
  "latitude": 12.9716,
  "longitude": 77.5946,
  "address": "Indiranagar, Bengaluru, Karnataka, India",
  "witness_answers": {},
  "image_reference": null
}
```

For `POST /api/v1/incidents/with-photo`, put the example object above into the
`report_json` form field and attach the camera image in `photo`.

Successful response: `201 Created` with one incident object.

## Incident response object

This object is returned by `POST /incidents`, each item in `GET /incidents`,
`GET /incidents/{id}`, and a successful
`PATCH /incidents/{id}/status`.

```json
{
  "id": "420efe71-f5d3-4240-8178-499df97ceaed",
  "category": "uncertain",
  "ai_summary": "Smoke-like haze is visible; the cause is unclear.",
  "confidence": 0.35,
  "needs_human_review": true,
  "latitude": 12.9716,
  "longitude": 77.5946,
  "address": "Indiranagar, Bengaluru, Karnataka, India",
  "witness_answers": {},
  "image_reference": "sha256:0123456789abcdef0123456789abcdef0123456789abcdef0123456789abcdef.jpg",
  "status": "new",
  "duplicate_review": {
    "is_candidate": false,
    "candidate_ids": []
  },
  "call_status": "not_started",
  "created_at": "2026-10-30T11:08:01+00:00"
}
```

`duplicate_review` contains exactly:

- `is_candidate`: boolean
- `candidate_ids`: array of incident ID strings

## List incidents

`GET /api/v1/incidents` returns `200 OK` and a JSON array of incident response
objects. An empty collection is `[]`.

```json
[
  {
    "id": "420efe71-f5d3-4240-8178-499df97ceaed",
    "category": "uncertain",
    "ai_summary": "Smoke-like haze is visible; the cause is unclear.",
    "confidence": 0.35,
    "needs_human_review": true,
    "latitude": 12.9716,
    "longitude": 77.5946,
    "address": null,
    "witness_answers": {},
    "image_reference": null,
    "status": "new",
    "duplicate_review": {
      "is_candidate": false,
      "candidate_ids": []
    },
    "call_status": "not_started",
    "created_at": "2026-10-30T11:08:01+00:00"
  }
]
```

## Get one incident

`GET /api/v1/incidents/{id}` returns `200 OK` and one incident response
object.

`GET /api/v1/incidents/{id}/photo` returns the stored JPEG, PNG, or WebP image
when one was uploaded with the report. It returns `404` when no photo is
attached. These prototype endpoints do not require authentication; keep the
backend private to the demo network and do not upload sensitive images to a
publicly exposed instance.

## Update incident status

`PATCH /api/v1/incidents/{id}/status` accepts:

```json
{
  "status": "reviewing"
}
```

It returns `200 OK` and the updated incident response object.

## Get call status

`GET /api/v1/incidents/{id}/call-status` returns `200 OK` with:

```json
{
  "incident_id": "420efe71-f5d3-4240-8178-499df97ceaed",
  "call_status": "not_started",
  "human_acknowledged": false
}
```

`human_acknowledged` remains `false` until a separate acknowledgement feature
exists. A completed call does not prove that a person acknowledged the report.
The response also includes `browser_call_status`, which tracks the separate
browser call interface and may be `preparing`, `ready`, `answered`, `declined`,
`ended`, `completed`, or `failed`. Browser-call state does not overwrite the
optional phone-provider `call_status`.

## Browser voice notifications

The citizen app creates a browser notification after each newly stored incident
(not on an idempotent retry). It prepares a concise, factual voice script using
the submitted summary, incident category, reported time in
`INCIDENT_TIMEZONE`, and readable address or GPS coordinates. It labels the AI
visual summary as unverified and says this prototype does not dispatch official
emergency services. The local Ollama model configured with `VOICE_SCRIPT_MODEL`
may refine the wording; if unavailable or invalid, a fixed factual template is
used.

`GET /api/v1/notifications/incoming` returns notifications with status `ready`,
`answered`, or `failed`. Keep `/recipient` open in the citizen app in a recipient browser
to receive the visual incoming-call screen. The response contains the message,
`spoken_text` (Kannada when configured, otherwise English), location, reported
time, category, and summary, but no phone number or photo.
`audio_url` is present only when a real configured Kannada translation and TTS
file are ready and a valid signed media URL can be created. Silent mock audio is
never sent to the browser. Otherwise the browser uses its built-in English
speech synthesis after Answer.

`GET /api/v1/notifications/{id}` returns one notification object. The recipient
screen can update its state using `PATCH /api/v1/notifications/{id}/status`:

```json
{"status":"answered"}
```

Allowed transitions are `ready` → `answered` or `declined`, and `answered` →
`ended`, `completed`, or `failed`. Invalid transitions return `409 Conflict`.
`GET /api/v1/notifications/by-incident/{incident_id}` returns the browser-call
state used by the report receipt. `GET /api/v1/incidents/{id}/call-status`
reports the browser status separately as `browser_call_status`.

The recipient page does not request microphone access. It never plays audio
until a recipient taps **Answer**; replay is also an explicit tap. This is a
browser-based prototype call, not a cellular/PSTN call. A recipient must open
`/recipient` and keep the page available. Browser speech synthesis is English;
Kannada audio requires configured Bhashini or Google translation/TTS and signed
media settings. Browser call state does not prove acknowledgement.

## Optional supervised test-call extension

The following prototype operations are disabled unless explicitly configured;
they never target official emergency services.

`POST /api/v1/incidents/{id}/test-call` requests one call to the configured
consenting team test contact. It requires
`Authorization: Bearer <OPERATOR_API_TOKEN>`, `CALLS_ENABLED=true`,
`CALL_MODE=twilio`, verified Kannada translation and generated Kannada speech,
and an allowed demo contact. It returns `202 Accepted` with a JSON object such
as `{"status":"queued"}`. If disabled or prerequisites are missing, the
request returns an error and no call is placed. Repeated requests do not place
a second call while the first is unresolved or after it completes.

Before a manual call, an authorized operator can prepare and review speech with
`POST /api/v1/incidents/{id}/call-preparation`, using the same bearer token.
This endpoint does not place a call. It returns translation/TTS state and the
Kannada script (or `null` if translation is not available). A call is accepted
only after real Kannada translation and TTS have both succeeded through
Bhashini or Google; mock translation and silent mock audio are never callable.

Twilio posts signed delivery callbacks to
`POST /api/v1/webhooks/twilio/status`; invalid signatures are rejected. Twilio
plays generated MP3 or WAV files through a signed HTTPS URL under
`GET /api/v1/media/{filename}`. Media signatures expire within ten minutes.
Provider delivery statuses update `call_status`; they never set
`human_acknowledged` to `true`.

For supervised automatic test calls, `AUTO_TEST_CALLS_ENABLED=true` starts one
call after each newly created report to the configured consenting demo
contact. `DEMO_TEST_CONTACT` can override category routing, including the
app's current `uncertain` category. The audio begins playing when the call is
answered. Never configure `112` or another official emergency service as a
demo recipient. The citizen app's header and report receipt show a separate
`tel:` link for the configured demo contact.

## Missing GPS

When GPS is unavailable, requests and responses use `"latitude": null` and
`"longitude": null`. Both keys remain present. The API rejects a request with
only one coordinate or with one coordinate `null` and the other numeric. Do
not use `0, 0` as a missing-location placeholder.

Example request with no GPS fix:

```json
{
  "category": "uncertain",
  "ai_summary": "A hazard was reported, but its details are unclear.",
  "confidence": null,
  "needs_human_review": true,
  "latitude": null,
  "longitude": null,
  "address": null,
  "witness_answers": {},
  "image_reference": null
}
```

The dashboard should omit incidents with null coordinates from the map while
keeping them visible in the incident list.

## Errors

- Unknown incident ID: `404 Not Found` with
  `{"detail":"Incident not found"}`.
- Idempotency-Key reused with a different request: `409 Conflict`.
- Invalid request fields: `422 Unprocessable Entity`.

## Optional readable area lookup

After browser GPS succeeds, the review screen automatically calls BigDataCloud's
free client-side reverse-geocoding endpoint directly with the current phone
coordinates and the phone's IP address; this does not go through the backend.
BigDataCloud says it may aggregate coordinate and IP pairings anonymously to
improve IP geolocation. The endpoint returns a locality/city, subdivision,
country, and sometimes postcode, not a street address. The UI explains this
before the automatic lookup. If a result is available, the client submits it in
the existing `address` field along with the original coordinates. The operator
dashboard displays it. If lookup fails, coordinates still submit and the call
script uses them as a fallback. See the
[BigDataCloud endpoint](https://www.bigdatacloud.com/docs/free-api/free-reverse-geocode-to-city-api)
and its [fair-use policy](https://www.bigdatacloud.com/docs/article/fair-use-policy-for-free-client-side-reverse-geocoding-api).

## Current scope limits

- Photo upload is implemented through `POST /api/v1/incidents/with-photo`.
- Street-level reverse geocoding is not implemented; the optional free lookup
  returns a locality/city name only.
- The local Ollama image analysis creates a human-reviewed draft summary.
- The prototype does not dispatch official emergency services.
