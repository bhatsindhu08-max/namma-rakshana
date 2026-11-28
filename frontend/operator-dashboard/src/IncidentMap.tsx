import { useEffect } from "react";
import { MapContainer, Marker, Popup, TileLayer, useMap } from "react-leaflet";
import L from "leaflet";
import "leaflet/dist/leaflet.css";
import { CATEGORY_LABELS, type Incident } from "./types";

const bengaluru: [number, number] = [12.9716, 77.5946];

function FitIncidents({ incidents }: { incidents: Incident[] }) {
  const map = useMap();
  useEffect(() => {
    if (!incidents.length) return;
    const bounds = L.latLngBounds(incidents.map((incident) => [incident.latitude!, incident.longitude!]));
    map.fitBounds(bounds, { padding: [32, 32], maxZoom: incidents.length === 1 ? 13 : 12 });
  }, [incidents, map]);
  return null;
}

function makeMarker(review: boolean) {
  return L.divIcon({
    className: "incident-marker-wrap",
    html: `<span class="incident-marker ${review ? "marker-review" : ""}"><i></i></span>`,
    iconSize: [28, 36],
    iconAnchor: [14, 34],
    popupAnchor: [0, -31],
  });
}

export default function IncidentMap({ incidents, selectedId, onSelect }: {
  incidents: Incident[];
  selectedId: string | null;
  onSelect: (id: string) => void;
}) {
  const mapped = incidents.filter(
    (incident) => typeof incident.latitude === "number" && typeof incident.longitude === "number",
  );

  return (
    <div className="map-frame" aria-label="Map showing reports with GPS coordinates">
      <MapContainer center={bengaluru} zoom={12} scrollWheelZoom className="leaflet-map">
        <TileLayer
          attribution='&copy; <a href="https://www.openstreetmap.org/copyright">OpenStreetMap</a> contributors'
          url="https://{s}.tile.openstreetmap.org/{z}/{x}/{y}.png"
        />
        <FitIncidents incidents={mapped} />
        {mapped.map((incident) => (
          <Marker
            key={incident.id}
            position={[incident.latitude!, incident.longitude!]}
            icon={makeMarker(incident.needs_human_review || incident.duplicate_review.is_candidate)}
            eventHandlers={{ click: () => onSelect(incident.id) }}
          >
            <Popup>
              <div className="map-popup">
                <strong>{CATEGORY_LABELS[incident.category]}</strong>
                <span>{incident.ai_summary}</span>
                <button onClick={() => onSelect(incident.id)}>Review report →</button>
              </div>
            </Popup>
          </Marker>
        ))}
      </MapContainer>
      {mapped.length === 0 && (
        <div className="map-empty" role="status">
          <span className="map-empty-icon">⌖</span>
          <strong>No reports with GPS coordinates</strong>
          <span>Reports with no GPS stay visible in the list.</span>
        </div>
      )}
      <div className="map-legend"><span><i className="legend-dot" /> Report</span><span><i className="legend-dot legend-review" /> Needs review / possible duplicate</span></div>
      {selectedId && <span className="sr-only">Selected report: {selectedId}</span>}
    </div>
  );
}
