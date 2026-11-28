import { useCallback, useEffect, useMemo, useState } from "react";
import IncidentMap from "./IncidentMap";
import { CALL_STATUS_LABELS, CATEGORY_LABELS, type CallStatus, type Incident, type IncidentStatus } from "./types";

const API_BASE = (import.meta.env.VITE_API_BASE_URL || "http://127.0.0.1:8000/api/v1").replace(/\/$/, "");
const statusOptions: IncidentStatus[] = ["new", "reviewing", "resolved", "closed"];

function formatDate(value: string) {
  const date = new Date(value);
  return Number.isNaN(date.getTime())
    ? "Time unavailable"
    : new Intl.DateTimeFormat("en-IN", { dateStyle: "medium", timeStyle: "short" }).format(date);
}

function shortId(value: string) {
  return value.slice(0, 8).toUpperCase();
}

function App() {
  const [incidents, setIncidents] = useState<Incident[]>([]);
  const [selectedId, setSelectedId] = useState<string | null>(null);
  const [loading, setLoading] = useState(true);
  const [refreshing, setRefreshing] = useState(false);
  const [error, setError] = useState("");
  const [apiOnline, setApiOnline] = useState<boolean | null>(null);
  const [filter, setFilter] = useState<"all" | IncidentStatus>("all");
  const [savingStatus, setSavingStatus] = useState(false);
  const [actionError, setActionError] = useState("");
  const [humanAcknowledged, setHumanAcknowledged] = useState(false);

  const refresh = useCallback(async (quiet = false) => {
    if (!quiet) setLoading(true);
    else setRefreshing(true);
    try {
      const response = await fetch(`${API_BASE}/incidents`);
      if (!response.ok) throw new Error(`Incident service returned ${response.status}.`);
      const data = await response.json();
      if (!Array.isArray(data)) throw new Error("Incident service returned an unexpected response.");
      setIncidents(data as Incident[]);
      setError("");
      setApiOnline(true);
      setSelectedId((current) => (current && data.some((item: Incident) => item.id === current) ? current : data[0]?.id ?? null));
    } catch (cause) {
      setApiOnline(false);
      setError(cause instanceof Error ? cause.message : "Could not reach the backend.");
    } finally {
      setLoading(false);
      setRefreshing(false);
    }
  }, []);

  useEffect(() => {
    void refresh();
    const timer = window.setInterval(() => void refresh(true), 15000);
    return () => clearInterval(timer);
  }, [refresh]);

  const selected = incidents.find((incident) => incident.id === selectedId) ?? null;
  const visibleIncidents = useMemo(
    () => incidents.filter((incident) => filter === "all" || incident.status === filter),
    [incidents, filter],
  );

  useEffect(() => {
    if (!selected) {
      setHumanAcknowledged(false);
      return;
    }
    let cancelled = false;
    fetch(`${API_BASE}/incidents/${selected.id}/call-status`)
      .then((response) => response.ok ? response.json() : null)
      .then((result) => {
        if (!cancelled) setHumanAcknowledged(result?.human_acknowledged === true);
      })
      .catch(() => {
        if (!cancelled) setHumanAcknowledged(false);
      });
    return () => { cancelled = true; };
  }, [selected?.id, selected?.call_status]);

  async function updateStatus(status: IncidentStatus) {
    if (!selected) return;
    setActionError("");
    setSavingStatus(true);
    try {
      const response = await fetch(`${API_BASE}/incidents/${selected.id}/status`, {
        method: "PATCH",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ status }),
      });
      const result = await response.json().catch(() => ({}));
      if (!response.ok) throw new Error(typeof result.detail === "string" ? result.detail : `Status update failed (${response.status}).`);
      setIncidents((current) => current.map((item) => item.id === result.id ? result as Incident : item));
    } catch (cause) {
      setActionError(cause instanceof Error ? cause.message : "Could not update this report.");
    } finally {
      setSavingStatus(false);
    }
  }

  const needsReview = incidents.filter((item) => item.needs_human_review).length;
  const mappedCount = incidents.filter((item) => item.latitude !== null && item.longitude !== null).length;
  const duplicateCount = incidents.filter((item) => item.duplicate_review.is_candidate).length;

  return (
    <main className="dashboard-shell">
      <header className="dashboard-topbar">
        <a className="dash-brand" href="#top"><span className="dash-brand-mark">NR</span><span><strong>Namma Rakshane</strong><small>Operator desk</small></span></a>
        <div className="topbar-right"><div className={`connection-pill ${apiOnline === false ? "connection-down" : ""}`}><span />{apiOnline === null ? "Connecting" : apiOnline ? "Backend connected" : "Backend unavailable"}</div><button className="refresh-button" onClick={() => void refresh()} disabled={refreshing} aria-label="Refresh reports"><span className={refreshing ? "refresh-spin" : ""}>↻</span> Refresh</button><div className="operator-avatar" aria-label="Demo operator">OP</div></div>
      </header>

      <section className="dashboard-heading" id="top">
        <div><div className="dashboard-overline"><span className="green-square" /> LIVE REVIEW QUEUE</div><h1>Incident overview</h1><p>Review community-submitted reports around Bengaluru.</p></div>
        <div className="updated-label"><span className="pulse-dot" /> Refreshes every 15 seconds</div>
      </section>

      <div className="demo-warning"><span className="warning-symbol">!</span><span><strong>Prototype controls.</strong> This dashboard has no user authentication. Status changes are demo-only. It does not dispatch official emergency services.</span></div>

      <section className="metric-row" aria-label="Incident summary">
        <Metric label="Total reports" value={incidents.length} icon="▤" tone="green" />
        <Metric label="Needs human review" value={needsReview} icon="◎" tone="amber" />
        <Metric label="Possible duplicates" value={duplicateCount} icon="⧉" tone="blue" />
        <Metric label="With GPS" value={mappedCount} icon="⌖" tone="violet" />
      </section>

      {error && <div className="backend-alert" role="alert"><strong>Could not load reports.</strong><span>{error}</span><button onClick={() => void refresh()}>Try again</button></div>}

      <section className="workbench">
        <div className="map-column">
          <div className="panel-heading map-heading"><div><span className="panel-label">SITUATION MAP</span><h2>Reports with shared GPS</h2></div><span className="map-count">{mappedCount} mapped</span></div>
          <IncidentMap incidents={incidents} selectedId={selectedId} onSelect={setSelectedId} />
          <div className="map-caption"><span>⌖</span> Reports without coordinates remain in the queue and are not placed at a guessed location.</div>
        </div>

        <aside className="queue-panel">
          <div className="panel-heading queue-heading"><div><span className="panel-label">INCOMING</span><h2>Report queue <span className="queue-count">{incidents.length}</span></h2></div><button className="icon-refresh" title="Refresh reports" onClick={() => void refresh(true)}>↻</button></div>
          <div className="filter-bar" aria-label="Filter reports">
            {(["all", ...statusOptions] as const).map((option) => <button key={option} className={filter === option ? "filter-active" : ""} onClick={() => setFilter(option)}>{option === "all" ? "All" : option}</button>)}
          </div>
          <div className="queue-list" aria-live="polite">
            {loading ? <QueueMessage title="Loading reports" text="Connecting to the local backend…" />
              : visibleIncidents.length === 0 ? <QueueMessage title={incidents.length ? "No reports in this filter" : "Queue is clear"} text={incidents.length ? "Choose another status to see more reports." : "New reports will appear here when citizens submit them."} />
              : visibleIncidents.map((incident) => <IncidentRow key={incident.id} incident={incident} selected={incident.id === selectedId} onClick={() => setSelectedId(incident.id)} />)}
          </div>
        </aside>
      </section>

      {selected && <section className="detail-card" aria-label="Selected incident details">
        <div className="detail-header"><div><span className="panel-label">REPORT DETAILS</span><h2>{CATEGORY_LABELS[selected.category]}</h2><span className="detail-id">#{selected.id}</span></div><div className="detail-badges"><span className={`status-chip status-${selected.status}`}>{selected.status}</span>{selected.needs_human_review && <span className="review-chip">Needs review</span>}</div></div>
        <div className="detail-grid">
          <div className="detail-main">
            {selected.image_reference && <div className="citizen-photo"><div className="description-label"><span>Citizen photo</span><span className="not-ai-pill">Not AI analysis</span></div><img src={`${API_BASE}/incidents/${selected.id}/photo`} alt="Photo submitted with this incident report" /><small>Photo received and stored with this report. No image analysis has run.</small></div>}
            <div className="description-box"><div className="description-label"><span>Citizen description</span><span className="not-ai-pill">Not AI analysis</span></div><p>{selected.ai_summary}</p><small>The API currently stores this as the citizen’s submitted summary. No photo analysis has run.</small></div>
            <div className="detail-section"><h3>Witness observations</h3><div className="witness-grid">{Object.entries(selected.witness_answers ?? {}).map(([key, value]) => <div key={key}><span>{key.replaceAll("_", " ")}</span><strong>{typeof value === "string" || typeof value === "number" ? String(value) || "Not provided" : JSON.stringify(value)}</strong></div>)}</div>{Object.keys(selected.witness_answers ?? {}).length === 0 && <p className="muted-text">No witness answers were included.</p>}</div>
            <div className="detail-section"><h3>Location</h3><div className="location-line"><span>⌖</span><div>{selected.latitude !== null && selected.longitude !== null ? <><strong>{selected.latitude.toFixed(5)}, {selected.longitude.toFixed(5)}</strong><small>{selected.address ? selected.address : "No readable area name attached"}</small></> : <><strong>GPS unavailable</strong><small>This report remains in the queue and is not shown as a map marker.</small></>}</div></div></div>
            {selected.duplicate_review.is_candidate && <div className="duplicate-alert"><span>⧉</span><div><strong>Possible duplicate report</strong><p>Kept in the queue for a person to compare; it has not been hidden or removed.</p><div className="candidate-list">{selected.duplicate_review.candidate_ids.map((id) => <button key={id} onClick={() => setSelectedId(id)}>View #{shortId(id)} ↗</button>)}</div></div></div>}
          </div>
          <div className="detail-side">
            <div className="info-tile"><span>Submitted</span><strong>{formatDate(selected.created_at)}</strong></div>
            <div className="info-tile"><span>Reported category</span><strong>{CATEGORY_LABELS[selected.category]}</strong><small>Citizen-selected · not confirmed</small></div>
            <div className="info-tile"><span>AI confidence</span><strong>{selected.confidence === null ? "Not available" : `${Math.round(selected.confidence * 100)}%`}</strong><small>{selected.confidence === null ? "No AI analysis configured" : "Treat as an uncertain estimate"}</small></div>
            <div className="info-tile call-tile"><span>Kannada demo call</span><strong className={`call-status call-${selected.call_status}`}>{CALL_STATUS_LABELS[selected.call_status as CallStatus] ?? selected.call_status}</strong><small>Human acknowledgement: {humanAcknowledged ? "confirmed" : "not confirmed"}</small><small>Call progress does not mean an authority was contacted.</small></div>
            <div className="status-control"><label htmlFor="status-select">Update report status</label><select id="status-select" value={selected.status} disabled={savingStatus} onChange={(event) => void updateStatus(event.target.value as IncidentStatus)}>{statusOptions.map((status) => <option key={status} value={status}>{status[0].toUpperCase() + status.slice(1)}</option>)}</select>{actionError && <span className="action-error" role="alert">{actionError}</span>}<small>Demo endpoint has no authentication.</small></div>
          </div>
        </div>
      </section>}

      <footer className="dashboard-footer"><span>NAMMA RAKSHANE · OPERATOR PROTOTYPE</span><span>Incident coordinates are approximate and citizen-provided.</span></footer>
    </main>
  );
}

function Metric({ label, value, icon, tone }: { label: string; value: number; icon: string; tone: string }) {
  return <div className="metric-card"><span className={`metric-icon tone-${tone}`} aria-hidden="true">{icon}</span><div><span>{label}</span><strong>{value}</strong></div><i className="metric-arrow" aria-hidden="true">↗</i></div>;
}

function QueueMessage({ title, text }: { title: string; text: string }) {
  return <div className="queue-message"><span className="queue-message-icon">⌕</span><strong>{title}</strong><span>{text}</span></div>;
}

function IncidentRow({ incident, selected, onClick }: { incident: Incident; selected: boolean; onClick: () => void }) {
  return <button className={`incident-row ${selected ? "incident-row-selected" : ""}`} onClick={onClick}>
    <span className={`row-priority ${incident.needs_human_review ? "priority-review" : ""}`} />
    <span className="row-content"><span className="row-top"><strong>{CATEGORY_LABELS[incident.category]}</strong><span className={`mini-status mini-${incident.status}`}>{incident.status}</span></span><span className="row-summary">{incident.ai_summary}</span><span className="row-meta"><span>#{shortId(incident.id)}</span><span>{formatDate(incident.created_at)}</span></span>{incident.duplicate_review.is_candidate && <span className="row-duplicate">Possible duplicate · {incident.duplicate_review.candidate_ids.length} candidate(s)</span>}</span>
    <span className="row-arrow" aria-hidden="true">›</span>
  </button>;
}

export default App;
