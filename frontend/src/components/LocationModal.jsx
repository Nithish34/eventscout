import { useState } from "react";
import { geocodeLocationApi, geocodeNominatimBrowser } from "../services/api";
import { geocodeTomTom, hasTomTomKey } from "../services/tomtom";
import { matchKnownPlace } from "../utils/geo";

export default function LocationModal({
  open,
  dataMode,
  presetCities,
  knownPlaces,
  statusText,
  onStatusChange,
  onClose,
  onRequestGps,
  onDetectIp,
  onSelectLocation,
}) {
  const [query, setQuery] = useState("");
  const [submitting, setSubmitting] = useState(false);

  const handleSubmit = async (e) => {
    e.preventDefault();
    const trimmed = query.trim();
    if (trimmed.length < 2) return;

    setSubmitting(true);
    onStatusChange(`Looking up “${trimmed}”…`);
    try {
      let resolved = null;
      if (dataMode === "api") {
        resolved = await geocodeLocationApi(trimmed);
      } else {
        resolved = matchKnownPlace(trimmed, knownPlaces || {});
        if (!resolved && hasTomTomKey()) {
          resolved = await geocodeTomTom(trimmed).catch(() => null);
        }
        if (!resolved) {
          resolved = await geocodeNominatimBrowser(trimmed);
        }
      }
      if (!resolved) {
        throw new Error(`Could not locate “${trimmed}”. Try a city or town name.`);
      }
      onSelectLocation(
        {
          label: resolved.display_name,
          lat: Number(resolved.latitude),
          lng: Number(resolved.longitude),
          kind: "manual",
        },
        true
      );
      setQuery("");
      onClose();
    } catch (err) {
      onStatusChange(err.message || "Could not locate that place.");
    } finally {
      setSubmitting(false);
    }
  };

  return (
    <>
      <div className="backdrop" id="location-backdrop" hidden={!open} onClick={onClose} />
      <div
        className="modal"
        id="location-modal"
        role="dialog"
        aria-modal="true"
        aria-labelledby="location-modal-title"
        hidden={!open}
      >
        <div className="modal-header">
          <h2 id="location-modal-title">Set your location</h2>
          <button
            type="button"
            className="icon-close"
            id="close-location-btn"
            aria-label="Close location picker"
            onClick={onClose}
          >
            ×
          </button>
        </div>
        <p className="modal-desc">
          Used only to compute distance and highlight the nearest in-person or hybrid event.
        </p>

        <div className="location-quick-actions">
          <button
            type="button"
            className="btn btn-primary"
            id="modal-gps-btn"
            onClick={() => onRequestGps(true)}
          >
            <svg
              width="15"
              height="15"
              viewBox="0 0 24 24"
              fill="none"
              stroke="currentColor"
              strokeWidth="2"
              aria-hidden="true"
            >
              <circle cx="12" cy="12" r="7" />
              <circle cx="12" cy="12" r="2" fill="currentColor" />
              <line x1="12" y1="2" x2="12" y2="5" />
              <line x1="12" y1="19" x2="12" y2="22" />
              <line x1="2" y1="12" x2="5" y2="12" />
              <line x1="19" y1="12" x2="22" y2="12" />
            </svg>
            Use My Current GPS
          </button>
          <button
            type="button"
            className="btn btn-secondary"
            id="modal-ip-btn"
            onClick={onDetectIp}
          >
            Estimate via IP
          </button>
        </div>

        <p className="location-status" id="location-modal-status" role="status" aria-live="polite">
          {statusText}
        </p>

        <form id="location-search-form" className="location-search-form" onSubmit={handleSubmit}>
          <input
            type="text"
            id="location-search-input"
            value={query}
            placeholder="City or campus (e.g., Coimbatore, IIT Madras)"
            aria-label="Search city"
            required
            onChange={(e) => setQuery(e.target.value)}
          />
          <button type="submit" className="btn btn-secondary" disabled={submitting}>
            {submitting ? "…" : "Set"}
          </button>
        </form>

        <div className="preset-label">Popular cities</div>
        <div className="preset-cities" id="preset-cities">
          {(presetCities || []).map((city) => (
            <button
              key={city.name}
              type="button"
              className="preset-chip"
              onClick={() => {
                onSelectLocation(
                  {
                    label: city.name,
                    lat: Number(city.lat),
                    lng: Number(city.lng),
                    kind: "manual",
                  },
                  true
                );
                onClose();
              }}
            >
              {city.name}
            </button>
          ))}
        </div>
      </div>
    </>
  );
}
