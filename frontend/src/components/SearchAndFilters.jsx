import { useEffect, useRef, useState } from "react";
import {
  CATEGORY_KEYS,
  CATEGORY_LABELS,
  MODE_LABELS,
  QUICK_SUGGESTIONS,
  SOURCE_LABELS,
} from "../constants";

export default function SearchAndFilters({
  filters,
  countsByCategory,
  savedOnly,
  savedCount,
  visibleCount,
  onChangeFilter,
  onToggleSavedOnly,
  onRemoveFilter,
  onResetFilters,
}) {
  const [searchInput, setSearchInput] = useState(filters.q || "");
  const [prevFilterQ, setPrevFilterQ] = useState(filters.q || "");
  const [suggestionsOpen, setSuggestionsOpen] = useState(false);
  const [panelOpen, setPanelOpen] = useState(false);
  const searchInputRef = useRef(null);
  const searchBoxRef = useRef(null);
  const debounceRef = useRef(null);

  // Keep input synced when filters.q changes externally (chip removal / reset)
  if ((filters.q || "") !== prevFilterQ) {
    setPrevFilterQ(filters.q || "");
    setSearchInput(filters.q || "");
  }

  // Global "/" shortcut to focus search input
  useEffect(() => {
    const onKeyDown = (e) => {
      if (e.key === "/" && !e.ctrlKey && !e.metaKey && !e.altKey) {
        const tag = (e.target?.tagName || "").toLowerCase();
        if (tag === "input" || tag === "textarea" || tag === "select" || e.target?.isContentEditable) {
          return;
        }
        e.preventDefault();
        searchInputRef.current?.focus();
      }
    };
    document.addEventListener("keydown", onKeyDown);
    return () => document.removeEventListener("keydown", onKeyDown);
  }, []);

  // Close suggestions popover when clicking outside search box
  useEffect(() => {
    const onClickOutside = (e) => {
      if (searchBoxRef.current && !searchBoxRef.current.contains(e.target)) {
        setSuggestionsOpen(false);
      }
    };
    document.addEventListener("mousedown", onClickOutside);
    return () => document.removeEventListener("mousedown", onClickOutside);
  }, []);

  useEffect(() => {
    return () => {
      if (debounceRef.current) clearTimeout(debounceRef.current);
    };
  }, []);

  const handleSearchChange = (value) => {
    setSearchInput(value);
    if (debounceRef.current) clearTimeout(debounceRef.current);
    debounceRef.current = setTimeout(() => {
      onChangeFilter("q", value);
    }, 180);
  };

  const applySuggestion = (query) => {
    if (debounceRef.current) clearTimeout(debounceRef.current);
    setSearchInput(query);
    onChangeFilter("q", query);
    setSuggestionsOpen(false);
  };

  const clearSearch = () => {
    if (debounceRef.current) clearTimeout(debounceRef.current);
    setSearchInput("");
    onChangeFilter("q", "");
    searchInputRef.current?.focus();
  };

  const handleSearchKeyDown = (e) => {
    if (e.key === "Escape") {
      if (suggestionsOpen) {
        setSuggestionsOpen(false);
        e.stopPropagation();
      } else if (searchInput) {
        clearSearch();
        e.stopPropagation();
      } else {
        searchInputRef.current?.blur();
      }
    } else if (e.key === "Enter") {
      if (debounceRef.current) clearTimeout(debounceRef.current);
      onChangeFilter("q", searchInput);
      setSuggestionsOpen(false);
    }
  };

  const isOnlineOnly = filters.mode === "online";
  const hasQuery = Boolean(searchInput.trim() || filters.q.trim());

  let panelFilterCount = 0;
  if (filters.mode !== "all") panelFilterCount += 1;
  if (filters.radius !== "" && !isOnlineOnly) panelFilterCount += 1;
  if (filters.source !== "all") panelFilterCount += 1;
  if (filters.fee !== "all") panelFilterCount += 1;
  if (filters.team !== "all") panelFilterCount += 1;
  if (filters.closingSoon) panelFilterCount += 1;

  const activeChips = [];
  if (filters.q.trim()) activeChips.push({ key: "q", label: `“${filters.q.trim()}”` });
  if (filters.category !== "all") {
    activeChips.push({
      key: "category",
      label: CATEGORY_LABELS[filters.category] || filters.category,
    });
  }
  if (filters.mode !== "all") {
    activeChips.push({
      key: "mode",
      label: MODE_LABELS[filters.mode] || filters.mode,
    });
  }
  if (filters.radius !== "" && !isOnlineOnly) {
    activeChips.push({
      key: "radius",
      label: `Within ${Number(filters.radius).toLocaleString()} km`,
    });
  }
  if (filters.source !== "all") {
    activeChips.push({
      key: "source",
      label: `Source: ${SOURCE_LABELS[filters.source] || filters.source}`,
    });
  }
  if (filters.fee !== "all") {
    activeChips.push({
      key: "fee",
      label: filters.fee === "free" ? "Free" : "Paid",
    });
  }
  if (filters.team !== "all") {
    activeChips.push({
      key: "team",
      label: filters.team === "solo" ? "Solo" : "Team",
    });
  }
  if (filters.closingSoon) {
    activeChips.push({ key: "closingSoon", label: "Closing soon" });
  }
  if (savedOnly) {
    activeChips.push({ key: "savedOnly", label: "Saved only" });
  }

  return (
    <section className="filter-section" aria-label="Filter and search events">
      <div className="search-primary-row">
        <div className="search-box" id="search-box" ref={searchBoxRef}>
          <svg
            className="search-icon"
            width="17"
            height="17"
            viewBox="0 0 24 24"
            fill="none"
            stroke="currentColor"
            strokeWidth="2"
            aria-hidden="true"
          >
            <circle cx="11" cy="11" r="8" />
            <path d="m21 21-4.3-4.3" />
          </svg>
          <input
            ref={searchInputRef}
            type="search"
            id="search-input"
            value={searchInput}
            placeholder="Search hackathons, AI, papers, cities, or sources…"
            aria-label="Search events"
            aria-controls="search-suggestions"
            aria-autocomplete="list"
            autoComplete="off"
            onChange={(e) => handleSearchChange(e.target.value)}
            onFocus={() => setSuggestionsOpen(true)}
            onKeyDown={handleSearchKeyDown}
          />
          <kbd className="search-kbd" id="search-kbd" aria-hidden="true" hidden={hasQuery}>
            /
          </kbd>
          <button
            type="button"
            id="search-clear-btn"
            className="search-clear"
            aria-label="Clear search"
            hidden={!hasQuery}
            onClick={clearSearch}
          >
            ×
          </button>

          <div
            className="search-suggestions"
            id="search-suggestions"
            role="listbox"
            aria-label="Quick search suggestions"
            hidden={!suggestionsOpen}
          >
            <div className="suggestions-label">Try searching</div>
            <div className="suggestions-list" id="suggestions-list">
              {QUICK_SUGGESTIONS.map((item) => (
                <button
                  key={item.query}
                  type="button"
                  className="suggestion-chip"
                  data-query={item.query}
                  onClick={() => applySuggestion(item.query)}
                >
                  {item.label}
                </button>
              ))}
            </div>
          </div>
        </div>

        <div className="primary-actions">
          <label className="select-wrap sort-wrap" htmlFor="sort-select">
            <span className="sr-only">Sort events</span>
            <select
              id="sort-select"
              aria-label="Sort events"
              value={filters.sort}
              onChange={(e) => onChangeFilter("sort", e.target.value)}
            >
              <option value="nearest">Nearest First</option>
              <option value="soonest">Soonest / Deadline</option>
              <option value="popular">Most Popular</option>
              <option value="newest">Recently Collected</option>
            </select>
          </label>

          <button
            type="button"
            className={`toggle-chip filters-trigger ${panelFilterCount > 0 ? "has-active" : ""}`}
            id="toggle-filters-btn"
            aria-expanded={panelOpen}
            aria-controls="filter-panel"
            onClick={() => setPanelOpen((o) => !o)}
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
              <line x1="4" y1="6" x2="20" y2="6" />
              <line x1="7" y1="12" x2="17" y2="12" />
              <line x1="10" y1="18" x2="14" y2="18" />
            </svg>
            <span>Filters</span>
            <span
              className="filter-count-badge"
              id="filters-badge"
              hidden={panelFilterCount === 0}
            >
              {panelFilterCount}
            </span>
          </button>

          <button
            type="button"
            className={`toggle-chip saved-chip ${savedOnly ? "active" : ""}`}
            id="saved-toggle-btn"
            aria-pressed={savedOnly}
            onClick={onToggleSavedOnly}
          >
            <svg
              width="14"
              height="14"
              viewBox="0 0 24 24"
              fill={savedOnly ? "currentColor" : "none"}
              stroke="currentColor"
              strokeWidth="2"
              aria-hidden="true"
            >
              <path d="M19 21l-7-5-7 5V5a2 2 0 0 1 2-2h10a2 2 0 0 1 2 2z" />
            </svg>
            <span className="saved-label">Saved</span>
            <span id="saved-count" className="count-num">
              {savedCount}
            </span>
          </button>
        </div>
      </div>

      {/* Collapsible Labeled Filter Panel */}
      <div
        className="filter-panel"
        id="filter-panel"
        role="region"
        aria-label="Additional filters"
        hidden={!panelOpen}
      >
        <div className="filter-panel-grid">
          <div className="filter-field">
            <label className="field-label" htmlFor="mode-select">
              Attendance Mode
            </label>
            <div className="select-wrap">
              <select
                id="mode-select"
                aria-label="Filter by mode"
                value={filters.mode}
                onChange={(e) => onChangeFilter("mode", e.target.value)}
              >
                <option value="all">All Modes</option>
                <option value="offline">In-Person</option>
                <option value="hybrid">Hybrid</option>
                <option value="online">Online</option>
              </select>
            </div>
          </div>

          <div className="filter-field">
            <label className="field-label" htmlFor="radius-select">
              Distance from You
            </label>
            <div className="select-wrap">
              <select
                id="radius-select"
                aria-label="Filter by radius"
                value={filters.radius}
                disabled={isOnlineOnly}
                onChange={(e) => onChangeFilter("radius", e.target.value)}
              >
                <option value="">Any Distance</option>
                <option value="50">Within 50 km</option>
                <option value="250">Within 250 km</option>
                <option value="600">Within 600 km</option>
                <option value="1500">Within 1,500 km</option>
              </select>
            </div>
            <span className="field-hint" id="radius-hint" hidden={!isOnlineOnly}>
              Not applied to online events
            </span>
          </div>

          <div className="filter-field">
            <label className="field-label" htmlFor="source-select">
              Event Source
            </label>
            <div className="select-wrap">
              <select
                id="source-select"
                className="source-select"
                aria-label="Filter by source"
                value={filters.source}
                onChange={(e) => onChangeFilter("source", e.target.value)}
              >
                <option value="all">All {Object.keys(SOURCE_LABELS).length} Sources</option>
                {Object.entries(SOURCE_LABELS).map(([key, label]) => (
                  <option key={key} value={key}>
                    {label}
                  </option>
                ))}
              </select>
            </div>
          </div>

          <div className="filter-field">
            <label className="field-label" htmlFor="fee-select">
              Registration Fee
            </label>
            <div className="select-wrap">
              <select
                id="fee-select"
                aria-label="Filter by fee"
                value={filters.fee}
                onChange={(e) => onChangeFilter("fee", e.target.value)}
              >
                <option value="all">Any Fee</option>
                <option value="free">Free</option>
                <option value="paid">Paid</option>
              </select>
            </div>
          </div>

          <div className="filter-field">
            <label className="field-label" htmlFor="team-select">
              Team Format
            </label>
            <div className="select-wrap">
              <select
                id="team-select"
                aria-label="Filter by team format"
                value={filters.team}
                onChange={(e) => onChangeFilter("team", e.target.value)}
              >
                <option value="all">Any Format</option>
                <option value="solo">Solo / Individual</option>
                <option value="team">Team</option>
              </select>
            </div>
          </div>

          <div className="filter-field">
            <span className="field-label">Urgency</span>
            <button
              type="button"
              className={`toggle-chip panel-chip ${filters.closingSoon ? "active" : ""}`}
              id="closing-soon-btn"
              aria-pressed={filters.closingSoon}
              onClick={() => onChangeFilter("closingSoon", !filters.closingSoon)}
            >
              Closing Soon (≤ 7d)
            </button>
          </div>
        </div>

        <div className="filter-panel-footer">
          <span className="panel-match-summary" id="panel-match-summary">
            Showing {visibleCount} matching {visibleCount === 1 ? "event" : "events"}
          </span>
          <div className="panel-footer-actions">
            <button
              type="button"
              className="btn-link-muted"
              id="panel-clear-btn"
              onClick={onResetFilters}
            >
              Reset filters
            </button>
            <button
              type="button"
              className="btn btn-secondary btn-sm"
              id="panel-done-btn"
              onClick={() => setPanelOpen(false)}
            >
              Done
            </button>
          </div>
        </div>
      </div>

      {/* Category Tabs with Cross-Filtered Counts */}
      <div className="category-tabs" id="category-tabs" role="tablist" aria-label="Event categories">
        {CATEGORY_KEYS.map((key) => {
          const count = countsByCategory?.[key] ?? 0;
          const active = filters.category === key;
          const isEmpty = key !== "all" && count === 0;
          return (
            <button
              key={key}
              type="button"
              className={`cat-tab ${active ? "active" : ""} ${isEmpty ? "is-empty" : ""}`}
              data-category={key}
              role="tab"
              aria-selected={active}
              onClick={() => onChangeFilter("category", key)}
            >
              {CATEGORY_LABELS[key]}{" "}
              <span className="tab-count" id={`count-${key}`}>
                {count}
              </span>
            </button>
          );
        })}
      </div>

      {/* Removable Active Filter Chips */}
      <div
        className="active-filters-bar"
        id="active-filters-bar"
        aria-label="Active filters"
        hidden={activeChips.length === 0}
      >
        <div className="active-chips-list" id="active-chips-list">
          {activeChips.map((chip) => (
            <span className="active-chip" key={chip.key}>
              <span>{chip.label}</span>
              <button
                type="button"
                className="active-chip-remove"
                data-remove-filter={chip.key}
                aria-label={`Remove ${chip.label} filter`}
                onClick={() => onRemoveFilter(chip.key)}
              >
                ×
              </button>
            </span>
          ))}
        </div>
        <button
          type="button"
          className="reset-btn"
          id="reset-filters-btn"
          hidden={activeChips.length === 0}
          onClick={onResetFilters}
        >
          Clear all
        </button>
      </div>
    </section>
  );
}
