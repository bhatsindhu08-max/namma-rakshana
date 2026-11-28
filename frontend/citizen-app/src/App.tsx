import { useEffect, useRef, useState, type FormEvent } from "react";
import RecipientCall from "./RecipientCall";

type Category =
  | "road_accident"
  | "possible_visible_injury"
  | "fire_smoke"
  | "other_hazard"
  | "no_clear_emergency"
  | "uncertain";

type Incident = {
  id: string;
  category: Category;
  ai_summary: string;
  confidence: number | null;
  needs_human_review: boolean;
  latitude: number | null;
  longitude: number | null;
  address: string | null;
  witness_answers: Record<string, unknown>;
  image_reference: string | null;
  status: string;
  duplicate_review: { is_candidate: boolean; candidate_ids: string[] };
  call_status: string;
  created_at: string;
};

type CitizenSection = "report" | "live" | "status" | "help";

type PublicIncident = Pick<Incident, "id" | "category" | "ai_summary" | "address" | "needs_human_review" | "status" | "created_at">;

type AnalysisStatus = "idle" | "loading" | "ready" | "unavailable";
type AddressLookupStatus = "idle" | "loading" | "ready" | "unavailable";


// Use a same-origin API path by default. Vite proxies /api to the local backend,
// so the same build works on localhost and through an HTTPS phone-demo tunnel.
const API_BASE = (import.meta.env.VITE_API_BASE_URL || "/api/v1").replace(/\/$/, "");
const DEMO_CONTACT = import.meta.env.VITE_DEMO_CONTACT || "";

const categories: { id: Category; label: string; icon: string }[] = [
  { id: "road_accident", label: "Road accident", icon: "↗" },
  { id: "possible_visible_injury", label: "Visible injury", icon: "+" },
  { id: "fire_smoke", label: "Fire or smoke", icon: "♨" },
  { id: "other_hazard", label: "Other hazard", icon: "!" },
  { id: "no_clear_emergency", label: "No clear emergency", icon: "○" },
  { id: "uncertain", label: "Not sure", icon: "?" },
];

const officialHelplines = [
  { number: "112", title: "Emergency response", text: "India’s emergency response number for police, fire, health, and other urgent help." },
  { number: "181", title: "Women Helpline", text: "Government of India Women Helpline for support and information." },
  { number: "1091", title: "Bengaluru Women Helpline", text: "Women’s helpline listed by the Bengaluru Urban District, Government of Karnataka." },
];

const callLabels: Record<string, string> = {
  not_started: "No demo call started",
  preparing: "Preparing the browser call",
  ready: "Incoming browser call ready",
  queued: "Demo call queued",
  initiated: "Demo call starting",
  ringing: "Recipient phone is ringing",
  answered: "Call answered; acknowledgement not confirmed",
  completed: "Call completed; acknowledgement not confirmed",
  declined: "Call declined",
  ended: "Call ended",
  failed: "Demo call failed",
  unknown: "Call status is unknown",
};

function readableCategory(category: string) {
  return categories.find((item) => item.id === category)?.label ?? "Uncertain report";
}

function readableStatus(status: string) {
  return status.replaceAll("_", " ");
}

function App({ recipientMode = false }: { recipientMode?: boolean }) {
  const videoRef = useRef<HTMLVideoElement>(null);
  const streamRef = useRef<MediaStream | null>(null);
  const cameraRequestRef = useRef(false);
  const requestKeyRef = useRef<string | null>(null);
  const requestBodyRef = useRef<string | null>(null);
  const [cameraError, setCameraError] = useState("");
  const [cameraActive, setCameraActive] = useState(false);
  const [cameraBusy, setCameraBusy] = useState(false);
  const [photo, setPhoto] = useState<string | null>(null);
  const [step, setStep] = useState<1 | 2>(1);
  const [analysisStatus, setAnalysisStatus] = useState<AnalysisStatus>("idle");
  const [analysisMessage, setAnalysisMessage] = useState("");
  const [location, setLocation] = useState<{ latitude: number; longitude: number } | null>(null);
  const [locationMessage, setLocationMessage] = useState("Location has not been shared.");
  const [locationBusy, setLocationBusy] = useState(false);
  const [readableAddress, setReadableAddress] = useState<string | null>(null);
  const [addressLookupStatus, setAddressLookupStatus] = useState<AddressLookupStatus>("idle");
  const [addressLookupMessage, setAddressLookupMessage] = useState("");
  const category: Category = "uncertain";
  const [summary, setSummary] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [incident, setIncident] = useState<Incident | null>(null);
  const [callStatus, setCallStatus] = useState("not_started");
  const [citizenSection, setCitizenSection] = useState<CitizenSection>("report");
  const [savedReports, setSavedReports] = useState<PublicIncident[]>([]);
  const [reportsBusy, setReportsBusy] = useState(false);
  const [reportsError, setReportsError] = useState("");
  const [selectedSavedReport, setSelectedSavedReport] = useState<PublicIncident | null>(null);
  const [reportsReload, setReportsReload] = useState(0);
  const [feedFilter, setFeedFilter] = useState<"all" | Category>("all");
  const [statusSearch, setStatusSearch] = useState("");
  const [statusIncident, setStatusIncident] = useState<Incident | null>(null);
  const [statusBusy, setStatusBusy] = useState(false);
  const [statusError, setStatusError] = useState("");
  const [statusCall, setStatusCall] = useState<{ browser_call_status?: string; call_status?: string } | null>(null);

  useEffect(() => {
    if (citizenSection !== "live") return;
    let cancelled = false;
    setReportsBusy(true);
    setReportsError("");
    fetch(`${API_BASE}/incidents/public`, { cache: "no-store" })
      .then(async (response) => {
        const data = await response.json().catch(() => []);
        if (!response.ok) throw new Error(`Could not load reports (${response.status}).`);
        if (!Array.isArray(data)) throw new Error("The reports endpoint returned an unexpected response.");
        if (!cancelled) setSavedReports(data as PublicIncident[]);
      })
      .catch((cause) => {
        if (!cancelled) setReportsError(cause instanceof Error ? cause.message : "Could not connect to the reports service.");
      })
      .finally(() => { if (!cancelled) setReportsBusy(false); });
    return () => { cancelled = true; };
  }, [citizenSection, reportsReload]);

  useEffect(() => {
    if (citizenSection !== "live") return;
    const timer = window.setInterval(() => setReportsReload((value) => value + 1), 15000);
    return () => window.clearInterval(timer);
  }, [citizenSection]);

  useEffect(() => {
    if (citizenSection !== "status" || !statusIncident?.id) return;
    let cancelled = false;
    const refreshStatus = async () => {
      try {
        const [incidentResponse, callResponse] = await Promise.all([
          fetch(`${API_BASE}/incidents/${encodeURIComponent(statusIncident.id)}`, { cache: "no-store" }),
          fetch(`${API_BASE}/incidents/${encodeURIComponent(statusIncident.id)}/call-status`, { cache: "no-store" }),
        ]);
        if (incidentResponse.ok && !cancelled) setStatusIncident(await incidentResponse.json() as Incident);
        if (callResponse.ok && !cancelled) setStatusCall(await callResponse.json());
      } catch {
        // Keep the last server-confirmed status visible during temporary outages.
      }
    };
    const timer = window.setInterval(() => void refreshStatus(), 5000);
    return () => { cancelled = true; window.clearInterval(timer); };
  }, [citizenSection, statusIncident?.id]);

  const visibleReports = savedReports.filter((report) => feedFilter === "all" || report.category === feedFilter);
  const statusReviewDone = statusIncident?.status === "reviewing" || statusIncident?.status === "resolved" || statusIncident?.status === "closed";
  const statusResolved = statusIncident?.status === "resolved" || statusIncident?.status === "closed";
  const statusCallLabel = statusCall?.browser_call_status
    ? callLabels[statusCall.browser_call_status] ?? readableStatus(statusCall.browser_call_status)
    : callLabels[statusCall?.call_status ?? statusIncident?.call_status ?? "not_started"] ?? "No call status reported";

  useEffect(() => {
    if (!recipientMode && citizenSection === "report" && step === 1 && !photo) void startCamera();
  }, [recipientMode, citizenSection, step, photo]);

  async function lookUpReport(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const id = statusSearch.trim();
    if (!id) return;
    setStatusBusy(true);
    setStatusError("");
    setStatusIncident(null);
    setStatusCall(null);
    try {
      const response = await fetch(`${API_BASE}/incidents/${encodeURIComponent(id)}`, { cache: "no-store" });
      const result = await response.json().catch(() => ({}));
      if (!response.ok) throw new Error(typeof result.detail === "string" ? result.detail : `Could not find this report (${response.status}).`);
      setStatusIncident(result as Incident);
      const callResponse = await fetch(`${API_BASE}/incidents/${encodeURIComponent(id)}/call-status`, { cache: "no-store" });
      if (callResponse.ok) setStatusCall(await callResponse.json());
    } catch (cause) {
      setStatusError(cause instanceof Error ? cause.message : "Could not connect to the report service.");
    } finally {
      setStatusBusy(false);
    }
  }

  useEffect(() => () => streamRef.current?.getTracks().forEach((track) => track.stop()), []);

  useEffect(() => {
    if (!cameraActive || !streamRef.current || !videoRef.current) return;
    const video = videoRef.current;
    video.srcObject = streamRef.current;
    void video.play().catch(() => setCameraError("The camera opened, but this browser could not start the preview. Try again or continue without a photo."));
    return () => {
      video.pause();
      video.srcObject = null;
    };
  }, [cameraActive]);

  useEffect(() => {
    if (!incident) return;
    let cancelled = false;
    let attempts = 0;
    let timer: number | undefined;
    const refreshCallStatus = async () => {
      try {
        const response = await fetch(`${API_BASE}/incidents/${incident.id}/call-status`);
        if (response.ok && !cancelled) {
          const result = await response.json();
          const browserStatus = result.browser_call_status ?? "not_started";
          setCallStatus(browserStatus);
          if (["declined", "ended", "completed", "failed"].includes(browserStatus) && timer !== undefined) clearInterval(timer);
        }
      } catch {
        // Keep the last server-confirmed call state visible if the API is offline.
      }
    };
    void refreshCallStatus();
    timer = window.setInterval(() => {
      attempts += 1;
      if (attempts >= 24) {
        clearInterval(timer);
        return;
      }
      void refreshCallStatus();
    }, 5000);
    return () => {
      cancelled = true;
      if (timer !== undefined) clearInterval(timer);
    };
  }, [incident?.id]);

  async function startCamera() {
    if (cameraRequestRef.current || cameraActive) return;
    cameraRequestRef.current = true;
    setCameraBusy(true);
    setCameraError("");
    if (!navigator.mediaDevices?.getUserMedia) {
      setCameraError("This browser cannot open a camera. Try a current browser over HTTPS or localhost.");
      cameraRequestRef.current = false;
      setCameraBusy(false);
      return;
    }
    try {
      streamRef.current?.getTracks().forEach((track) => track.stop());
      const stream = await navigator.mediaDevices.getUserMedia({
        audio: false,
        video: { facingMode: { ideal: "environment" }, width: { ideal: 1280 } },
      });
      streamRef.current = stream;
      setCameraActive(true);
    } catch (cause) {
      const name = cause instanceof Error ? cause.name : "";
      setCameraError(
        name === "NotAllowedError"
          ? "Camera permission was denied. Allow camera access in your browser settings and try again."
          : "No camera is available right now. You can continue without a photo.",
      );
      setCameraActive(false);
    } finally {
      cameraRequestRef.current = false;
      setCameraBusy(false);
    }
  }

  function capturePhoto() {
    const video = videoRef.current;
    if (!video || !video.videoWidth) {
      setCameraError("Wait for the camera preview, then try taking the photo again.");
      return;
    }
    const canvas = document.createElement("canvas");
    canvas.width = video.videoWidth;
    canvas.height = video.videoHeight;
    canvas.getContext("2d")?.drawImage(video, 0, 0);
    const capturedPhoto = canvas.toDataURL("image/jpeg", 0.82);
    setPhoto(capturedPhoto);
    requestKeyRef.current = null;
    requestBodyRef.current = null;
    streamRef.current?.getTracks().forEach((track) => track.stop());
    streamRef.current = null;
    setCameraActive(false);
    void requestLocation();
    void continueToReview(capturedPhoto);
  }

  function retakePhoto() {
    setStep(1);
    setPhoto(null);
    setSummary("");
    setAnalysisStatus("idle");
    setAnalysisMessage("");
    requestKeyRef.current = null;
    requestBodyRef.current = null;
    setLocation(null);
    setLocationMessage("Location will be captured again after the next photo.");
    setReadableAddress(null);
    setAddressLookupStatus("idle");
    setAddressLookupMessage("");
    void startCamera();
  }

  function requestLocation() {
    setLocationMessage("Asking your browser for GPS permission…");
    if (!navigator.geolocation) {
      setLocationMessage("Location is not available in this browser. You can still submit without GPS.");
      return;
    }
    setLocationBusy(true);
    navigator.geolocation.getCurrentPosition(
      (position) => {
        const coords = { latitude: position.coords.latitude, longitude: position.coords.longitude };
        setLocation(coords);
        setLocationMessage("GPS captured. Finding a readable area name automatically…");
        setReadableAddress(null);
        setAddressLookupStatus("loading");
        setAddressLookupMessage("");
        setLocationBusy(false);
        void lookupReadableAddress(coords);
      },
      (cause) => {
        setLocation(null);
        setReadableAddress(null);
        setAddressLookupStatus("idle");
        setAddressLookupMessage("");
        const message = cause.code === cause.PERMISSION_DENIED
          ? "Location permission is blocked. Allow Location for localhost in your browser settings, then tap Try again."
          : cause.code === cause.POSITION_UNAVAILABLE
            ? "This browser could not determine your location. Try opening this page in Chrome, allow Location for localhost, and retry."
            : "The GPS request timed out. Try again, preferably near a window or outdoors.";
        setLocationMessage(`${message} You can still submit without GPS.`);
        setLocationBusy(false);
      },
      // On a Mac there is no GPS receiver; let the browser use its available
      // Wi-Fi/network location provider instead of waiting for high accuracy.
      { enableHighAccuracy: false, timeout: 30000, maximumAge: 60000 },
    );
  }

  async function lookupReadableAddress(coords: { latitude: number; longitude: number }) {
    setAddressLookupStatus("loading");
    setAddressLookupMessage("Looking up your area…");
    setReadableAddress(null);
    const params = new URLSearchParams({
      latitude: String(coords.latitude),
      longitude: String(coords.longitude),
      localityLanguage: "en",
    });
    const controller = new AbortController();
    const timeout = window.setTimeout(() => controller.abort(), 10000);
    try {
      // BigDataCloud requires this free endpoint to be called directly by the
      // device using its current, consented geolocation.
      const response = await fetch(`https://api.bigdatacloud.net/data/reverse-geocode-client?${params}`, { signal: controller.signal });
      if (!response.ok) throw new Error(`Address lookup unavailable (${response.status}).`);
      const result = await response.json() as {
        locality?: string;
        city?: string;
        principalSubdivision?: string;
        countryName?: string;
        postcode?: string;
      };
      const localityAndCity = [result.locality, result.city].filter((value): value is string => Boolean(value?.trim()));
      const distinctPlaces = [...new Set(localityAndCity)];
      const parts = [
        ...distinctPlaces,
        result.principalSubdivision,
        result.countryName,
        result.postcode ? `PIN ${result.postcode}` : undefined,
      ].filter((value): value is string => Boolean(value?.trim()));
      if (parts.length === 0) throw new Error("No readable area name was found. Your GPS coordinates can still be submitted.");
      setReadableAddress(parts.join(", ").slice(0, 500));
      setAddressLookupStatus("ready");
      setAddressLookupMessage("Readable area name found. GPS coordinates are also included.");
    } catch (cause) {
      setAddressLookupStatus("unavailable");
      setAddressLookupMessage(cause instanceof Error
        ? `${cause.message} Your GPS coordinates can still be submitted.`
        : "Address lookup failed. Your GPS coordinates can still be submitted.");
    } finally {
      window.clearTimeout(timeout);
    }
  }

  async function continueToReview(photoForAnalysis = photo) {
    if (!photoForAnalysis) return;
    setError("");
    setStep(2);
    setAnalysisStatus("loading");
    setAnalysisMessage("Analyzing the photo locally on this Mac…");
    try {
      const photoBlob = await (await fetch(photoForAnalysis)).blob();
      const form = new FormData();
      form.append("photo", photoBlob, "incident.jpg");
      const response = await fetch(`${API_BASE}/incidents/analyze-photo`, {
        method: "POST",
        body: form,
      });
      const result = await response.json().catch(() => ({}));
      if (!response.ok) throw new Error(typeof result.detail === "string" ? result.detail : `Analysis unavailable (${response.status}).`);
      if (typeof result.summary !== "string" || !result.summary.trim()) throw new Error("The local model returned no summary.");
      setSummary(result.summary.trim());
      setAnalysisStatus("ready");
      setAnalysisMessage(`Local AI draft · ${result.model ?? "vision model"}. Please check and edit it before submitting.`);
    } catch (cause) {
      setAnalysisStatus("unavailable");
      setAnalysisMessage(cause instanceof TypeError
        ? "Could not connect to the backend. Make sure it is running, then try again."
        : cause instanceof Error ? cause.message : "Local image analysis is unavailable.");
    }
  }

  async function submitReport(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    setError("");
    setBusy(true);
    const payload = {
      category,
      ai_summary: summary.trim(),
      confidence: null,
      needs_human_review: true,
      latitude: location?.latitude ?? null,
      longitude: location?.longitude ?? null,
      address: readableAddress,
      witness_answers: {},
      image_reference: null,
    };
    const requestBody = JSON.stringify(payload);
    if (!requestKeyRef.current || (requestBodyRef.current && requestBodyRef.current !== requestBody)) {
      requestKeyRef.current = crypto.randomUUID();
    }
    requestBodyRef.current = requestBody;
    const idempotencyKey = requestKeyRef.current ?? crypto.randomUUID();
    requestKeyRef.current = idempotencyKey;
    try {
      const headers: Record<string, string> = {
        "Idempotency-Key": idempotencyKey,
      };
      let body: BodyInit;
      let endpoint = `${API_BASE}/incidents`;
      if (photo) {
        const photoBlob = await (await fetch(photo)).blob();
        const form = new FormData();
        form.append("report_json", JSON.stringify(payload));
        form.append("photo", photoBlob, "incident.jpg");
        body = form;
        endpoint = `${API_BASE}/incidents/with-photo`;
      } else {
        headers["Content-Type"] = "application/json";
        body = requestBody;
      }
      const response = await fetch(endpoint, {
        method: "POST",
        headers,
        body,
      });
      const result = await response.json().catch(() => ({}));
      if (!response.ok) {
        const detail = result.detail;
        const message = typeof detail === "string"
          ? detail
          : Array.isArray(detail)
            ? detail.map((item: { loc?: unknown[]; msg?: string }) => `${item.loc?.slice(1).join(" → ") || "Field"}: ${item.msg || "invalid value"}`).join("; ")
            : `Could not submit the report (${response.status}).`;
        throw new Error(message);
      }
      setIncident(result as Incident);
      setCallStatus("preparing");
      requestKeyRef.current = null;
      requestBodyRef.current = null;
    } catch (cause) {
      setError(cause instanceof TypeError ? "Could not connect to the backend. Check that it is running, then retry." : cause instanceof Error ? cause.message : "Network error. Check the connection and retry.");
    } finally {
      setBusy(false);
    }
  }

  function startAnotherReport() {
    setIncident(null);
    setCallStatus("not_started");
    setError("");
    setPhoto(null);
    setStep(1);
    setAnalysisStatus("idle");
    setAnalysisMessage("");
    setLocation(null);
    setLocationMessage("Location has not been shared.");
    setReadableAddress(null);
    setAddressLookupStatus("idle");
    setAddressLookupMessage("");
    setSummary("");
    requestKeyRef.current = null;
    requestBodyRef.current = null;
  }

  return (
    <main className="citizen-shell">
      <header className="topbar">
        <a className="brand" href="#top" aria-label="Namma Rakshane home">
          <span className="brand-mark" aria-hidden="true">NR</span>
          <span><strong>Namma Rakshane</strong><small>ನಮ್ಮ ಸುರಕ್ಷತೆ ನಮ್ಮ ಆದ್ಯತೆ</small></span>
        </a>
        {!recipientMode && <nav className="desktop-citizen-nav" aria-label="Main navigation">
          {([["report", "Report"], ["live", "Live feed"], ["status", "My status"], ["help", "Helplines"]] as const).map(([section, label]) => <button type="button" key={section} className={citizenSection === section ? "active" : ""} onClick={() => setCitizenSection(section)}>{label}</button>)}
        </nav>}
        <div className="emergency-actions">
          {DEMO_CONTACT ? <a className="emergency-link" href={`tel:${DEMO_CONTACT}`} aria-label="Call configured demo contact">Call demo contact <span aria-hidden="true">↗</span></a> : <span className="emergency-link" aria-live="polite">Demo number not configured</span>}
        </div>
      </header>

      {citizenSection === "report" && <section className="hero" id="top">
        <div className="hero-copy">
          <span className="eyebrow"><span className="live-dot" /> QUICK INCIDENT REPORT</span>
          <h1>{incident ? <>Report sent.</> : step === 1 ? <>Step 1: Take a photo.</> : <>Step 2: Review<br /><em>and submit.</em></>}</h1>
          <p>{incident ? "Your report is saved for human review." : step === 1 ? "Take one clear photo of what happened." : "Check the photo, location, and visual summary before sending."}</p>
        </div>
      </section>}

      {citizenSection === "live" && !recipientMode ? (
        <section className="citizen-reports" aria-labelledby="reports-title">
          <div className="reports-heading"><div><span className="eyebrow"><span className="live-dot" /> COMMUNITY REPORTS</span><h1 id="reports-title">Live incident feed.</h1><p>Live reports submitted to this backend. A report is not a verified dispatch.</p></div><button type="button" className="button button-secondary reports-refresh" onClick={() => setReportsReload((value) => value + 1)}>Refresh</button></div>
          <div className="feed-filters" aria-label="Filter incidents">
            {([{ value: "all", label: "All incidents" }, { value: "road_accident", label: "Road accident" }, { value: "fire_smoke", label: "Fire" }, { value: "uncertain", label: "Not sure" }] as const).map(({ value, label }) => <button type="button" key={value} className={feedFilter === value ? "selected" : ""} onClick={() => setFeedFilter(value)}>{label}</button>)}
          </div>
          <div className="notice notice-info feed-privacy">Community feed omits exact coordinates, witness answers, and uploaded photos.</div>
          {reportsBusy && <div className="reports-state" role="status">Loading saved reports…</div>}
          {reportsError && <div className="reports-state reports-error" role="alert">{reportsError}<button className="text-button" onClick={() => setReportsReload((value) => value + 1)}>Try again</button></div>}
          {!reportsBusy && !reportsError && visibleReports.length === 0 && <div className="reports-state">{savedReports.length ? "No reports in this filter." : "No reports have been submitted yet."}</div>}
          <div className="citizen-report-list">
            {visibleReports.map((report) => <button type="button" className={`citizen-report-card ${selectedSavedReport?.id === report.id ? "is-selected" : ""}`} key={report.id} onClick={() => setSelectedSavedReport(selectedSavedReport?.id === report.id ? null : report)}>
              <span className="report-card-top"><strong>{readableCategory(report.category)}</strong><span className={`report-status status-${report.status}`}>{readableStatus(report.status)}</span></span>
              <span className="report-card-summary">{report.ai_summary}</span>
              <span className="report-card-meta"><span>{report.address || "Area not shared"}</span><time dateTime={report.created_at}>{new Date(report.created_at).toLocaleString(undefined, { dateStyle: "medium", timeStyle: "short" })}</time></span>
              {selectedSavedReport?.id === report.id && <span className="report-card-detail"><span>Review status: {readableStatus(report.status)}</span><span>{report.needs_human_review ? "Queued for human review" : "Human review not flagged"}</span><span>Open My Status and enter your report ID from the receipt for private tracking details.</span></span>}
            </button>)}
          </div>
        </section>
      ) : null}

      {citizenSection === "status" && !recipientMode && <section className="citizen-reports" aria-labelledby="status-title">
        <div className="reports-heading"><div><span className="eyebrow"><span className="live-dot" /> REPORT TRACKING</span><h1 id="status-title">My status.</h1><p>Enter the report ID from your receipt to check the latest saved status.</p></div></div>
        <form className="status-search" onSubmit={lookUpReport}><label className="field-label" htmlFor="report-id-search">Report ID</label><input id="report-id-search" value={statusSearch} onChange={(event) => setStatusSearch(event.target.value)} placeholder="Paste report ID" required /><button className="button button-submit" type="submit" disabled={statusBusy}>{statusBusy ? "Checking…" : "Check status"}</button></form>
        {statusError && <div className="reports-state reports-error" role="alert">{statusError}</div>}
        {statusIncident && <div className="status-result" aria-live="polite">
          <div className="status-result-head"><div><span className="side-kicker">REPORT RECEIVED</span><h2>{readableCategory(statusIncident.category)}</h2></div><span className={`report-status status-${statusIncident.status}`}>{readableStatus(statusIncident.status)}</span></div>
          <p>{statusIncident.ai_summary}</p>
          <div className="status-facts">
            <span><strong>Submitted</strong>{new Date(statusIncident.created_at).toLocaleString(undefined, { dateStyle: "medium", timeStyle: "short" })}</span>
            <span><strong>Location</strong>{statusIncident.address || "GPS area unavailable"}</span>
            <span><strong>Review</strong>{statusIncident.needs_human_review ? "Human review required" : "Not flagged for human review"}</span>
            <span><strong>Call</strong>{statusCallLabel}</span>
          </div>
          <ol className="status-timeline">
            <li className="done"><strong>Report submitted</strong><span>Saved to the Namma Rakshane backend.</span></li>
            <li className={statusReviewDone ? "done" : "pending"}><strong>Human review</strong><span>{statusIncident.status === "new" ? "Waiting for review; no responder assignment is available." : `Current report status: ${readableStatus(statusIncident.status)}.`}</span></li>
            <li className={statusResolved ? "done" : "pending"}><strong>Resolution</strong><span>{statusResolved ? "Marked resolved in the backend." : "Not marked resolved."}</span></li>
          </ol>
          <div className="notice notice-warm">Call answered/completed does not confirm that an authority or responder acknowledged this report.</div>
        </div>}
      </section>}

      {citizenSection === "help" && !recipientMode && <section className="citizen-reports" aria-labelledby="help-title">
        <div className="reports-heading"><div><span className="eyebrow"><span className="live-dot" /> HELP & SAFETY</span><h1 id="help-title">Helplines.</h1><p>For urgent help, use a direct phone call. Submitting a report here does not contact emergency services.</p></div></div>
        <div className="helpline-list">{officialHelplines.map((line) => <article className="helpline-card" key={line.number}><div className="helpline-symbol" aria-hidden="true">♡</div><div className="helpline-copy"><strong>{line.number}</strong><span>{line.title}</span><p>{line.text}</p></div><a className="button button-primary" href={`tel:${line.number}`}>Call</a></article>)}
          {DEMO_CONTACT && <article className="helpline-card demo-helpline"><div className="helpline-symbol" aria-hidden="true">☎</div><div className="helpline-copy"><strong>Demo contact</strong><span>{DEMO_CONTACT}</span><p>Configured prototype recipient. Not an official emergency service.</p></div><a className="button button-secondary" href={`tel:${DEMO_CONTACT}`}>Call</a></article>}
        </div>
        <div className="notice notice-warm">If there is immediate danger, call 112 directly. The prototype cannot dispatch police, fire, ambulance, or responders.</div>
      </section>}

      {citizenSection === "report" && (incident ? (
        <section className="success-card" aria-live="polite">
          <div className="success-icon" aria-hidden="true">✓</div>
          <p className="eyebrow">REPORT RECEIVED</p>
          <h2>Thank you for sharing.</h2>
          <p>Your report was saved for review. No official emergency service was contacted.</p>
          <div className="receipt-grid">
            <div><span>Report ID</span><strong className="receipt-id">{incident.id}</strong></div>
            <div><span>Reported category</span><strong>{readableCategory(incident.category)}</strong></div>
            <div><span>Review status</span><strong className="capitalize">{readableStatus(incident.status)}</strong></div>
            <div><span>Demo call</span><strong>{callLabels[callStatus] ?? "Status unavailable"}</strong></div>
          </div>
          <div className="notice notice-warm"><strong>Prototype notice.</strong> Your report details and GPS were sent to this backend{incident.image_reference ? "; the photo was also uploaded and stored with the report" : ""}. No official emergency service was contacted.</div>
          <div className="success-actions">{DEMO_CONTACT && <a className="button button-emergency" href={`tel:${DEMO_CONTACT}`}>Call demo contact</a>}<button className="button button-secondary" onClick={startAnotherReport}>Create another report</button></div>
        </section>
      ) : (
        <form className="report-layout" onSubmit={submitReport}>
          <div className="form-column">
            {step === 1 ? <>
              <section className="form-card">
                <div className="section-heading"><span className="step-number">01</span><div><h2>Take a photo</h2><p>After the photo, the browser requests your GPS. If allowed, the app automatically sends your coordinates and phone IP to BigDataCloud to find a locality or city name (not a street address).</p></div></div>
                <div className="camera-stage">
                  {photo ? <img className="photo-preview" src={photo} alt="Preview of the photo captured with your camera" /> : cameraActive ? <video ref={videoRef} className="camera-video" autoPlay playsInline muted aria-label="Live camera preview" /> : <div className="camera-placeholder"><span className="camera-symbol" aria-hidden="true">◎</span><strong>{cameraBusy ? "Opening the camera…" : cameraError ? "Camera unavailable" : "Camera opening"}</strong><span>{cameraBusy ? "Allow camera access if your browser asks." : cameraError ? "Use the retry button below after allowing camera access." : "Allow camera access if your browser asks."}</span></div>}
                </div>
                {cameraError && <p className="inline-error" role="alert">{cameraError}</p>}
                <div className="camera-actions">
                  {!photo && !cameraActive && cameraError && <button type="button" className="button button-secondary" onClick={() => void startCamera()}>Try camera again</button>}
                  {cameraActive && <button type="button" className="button button-primary" onClick={capturePhoto}>Take photo</button>}
                  {photo && <button type="button" className="button button-secondary" onClick={retakePhoto}>Retake photo</button>}
                </div>
                <div className="notice notice-info anonymous-note"><strong>Anonymous by default.</strong> This report form does not ask for your name or phone number.</div>
              </section>
              {error && <div className="error-banner" role="alert"><strong>Could not continue.</strong><span>{error}</span></div>}
              <p className="submit-hint">After you take the photo, the app opens the review screen and looks up your location.</p>
            </> : <>
              <section className="form-card review-card">
                <div className="section-heading"><span className="step-number">02</span><div><h2>Review this report</h2><p>Check the location and visual summary before sending.</p></div></div>
                {photo && <img className="review-photo" src={photo} alt="Your incident photo" />}
                <div className="location-panel">
                  <div className="location-pin" aria-hidden="true">⌖</div>
                  <div className="location-copy" aria-live="polite"><strong>{location ? "GPS location captured" : locationBusy ? "Getting your location…" : "Location unavailable"}</strong><span>{location ? `${location.latitude.toFixed(5)}, ${location.longitude.toFixed(5)}` : locationMessage}</span></div>
                  <button type="button" className="button button-secondary location-button" disabled={locationBusy} onClick={requestLocation}>{locationBusy ? "Finding…" : location ? "Refresh GPS" : "Try again"}</button>
                </div>
                {location && <div className="notice notice-warm compact-notice address-lookup">
                  <strong>Automatic readable area lookup.</strong> To find your area name, this app sends your GPS coordinates and phone IP address directly to <a href="https://www.bigdatacloud.com/docs/free-api/free-reverse-geocode-to-city-api" target="_blank" rel="noreferrer">BigDataCloud</a>. It returns a locality/city name, not a street address; the provider says it may aggregate coordinate/IP pairs to improve its IP location data.
                  {readableAddress && <p className="address-result"><strong>Area:</strong> {readableAddress}</p>}
                  {addressLookupMessage && <p className="address-result" aria-live="polite">{addressLookupMessage}</p>}
                  {addressLookupStatus === "unavailable" && location && <button type="button" className="button button-secondary address-lookup-button" disabled={locationBusy} onClick={() => void lookupReadableAddress(location)}>Retry area lookup</button>}
                </div>}
                <label className="field-label review-summary-label" htmlFor="summary">Visual summary</label>
                <div className={`notice analysis-notice ${analysisStatus === "ready" ? "notice-info" : "notice-warm"}`} aria-live="polite"><strong>{analysisStatus === "loading" ? "Analyzing photo on this Mac…" : analysisStatus === "ready" ? "Local image analysis complete." : "Local image analysis unavailable."}</strong> {analysisMessage || "No AI-generated summary is available yet."}</div>
                <textarea id="summary" required minLength={1} maxLength={1000} rows={4} placeholder={analysisStatus === "unavailable" ? "You can describe what you see, or install/start the local model and retry." : "The local model’s draft will appear here."} value={summary} onChange={(event) => setSummary(event.target.value)} />
                {analysisStatus === "unavailable" && <button type="button" className="text-button analysis-retry" onClick={() => void continueToReview()}>Retry local image analysis</button>}
              </section>
              {error && <div className="error-banner" role="alert"><strong>Report not submitted.</strong><span>{error}</span><span>Your photo and summary are still here. Check the connection and retry.</span></div>}
              <div className="review-actions"><button type="button" className="button button-secondary" onClick={() => setStep(1)}>Back</button><button className="button button-submit" type="submit" disabled={busy || locationBusy || (Boolean(location) && addressLookupStatus === "loading") || !summary.trim()}>{busy || locationBusy || (Boolean(location) && addressLookupStatus === "loading") ? <><span className="spinner" /> {locationBusy ? "Getting GPS…" : addressLookupStatus === "loading" ? "Finding area…" : "Sending report…"}</> : <>Submit report <span aria-hidden="true">→</span></>}</button></div>
              <p className="submit-hint">Step 2 of 2 · Your photo and GPS are sent to this backend. A person must review the report.</p>
            </>}
          </div>
        </form>
      ))}

      {!recipientMode && <nav className="citizen-bottom-nav" aria-label="Main navigation">
        {([["report", "Report", "△"], ["live", "Live Feed", "◉"], ["status", "My Status", "⌁"], ["help", "Helplines", "☎"]] as const).map(([section, label, icon]) => <button type="button" key={section} className={citizenSection === section ? "active" : ""} onClick={() => setCitizenSection(section)}><span aria-hidden="true">{icon}</span><small>{label}</small></button>)}
      </nav>}
      <footer className="page-footer"><span>© Namma Rakshane · Community safety prototype</span><span>Reports are stored by this backend for human review.</span></footer>
      {recipientMode && <RecipientCall />}
    </main>
  );
}

export default App;
