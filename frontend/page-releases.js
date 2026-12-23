/* =========================================================
   AM Discovery — New Releases and All Albums pages
   ========================================================= */

"use strict";

// ---------------------------------------------------------------------------
// Artist release grid (chronological or grouped by type)
// ---------------------------------------------------------------------------
function renderArtistReleaseGrid(releases, container) {
  container.innerHTML = "";
  let filtered = state.artistTypeFilter
    ? releases.filter(r => r.release_type === state.artistTypeFilter)
    : releases;
  if (state.artistSeedFilter) {
    filtered = filtered.filter(r => r.mb_seed_status === "needs_seeding" && !r.hidden_from_seeding);
  }

  if (!filtered.length) {
    container.innerHTML = `<div class="empty-state"><div class="empty-icon">🎵</div><div class="empty-title">No releases</div></div>`;
    return;
  }

  if (state.artistViewMode === "grouped") {
    const groups = {};
    filtered.forEach(r => {
      const key = r.release_type || "__other";
      if (!groups[key]) groups[key] = [];
      groups[key].push(r);
    });
    const orderedKeys = [
      ...RELEASE_TYPE_ORDER.filter(k => groups[k]),
      ...Object.keys(groups).filter(k => !RELEASE_TYPE_ORDER.includes(k) && k !== "__other"),
      ...(groups["__other"] ? ["__other"] : []),
    ];
    orderedKeys.forEach(key => {
      const items = groups[key];
      const section = el("div", "release-section");
      const label = key === "__other" ? "Other" : (RELEASE_TYPE_LABELS[key] || key);
      const header = el("div", "release-section-header");
      header.innerHTML = `${label} <span class="release-section-count">${items.length}</span>`;
      section.appendChild(header);
      section.appendChild(albumGrid(items));
      container.appendChild(section);
    });
  } else {
    container.appendChild(albumGrid(filtered));
  }
}

// ---------------------------------------------------------------------------
// Filter rows shared by New Releases and All Albums
// ---------------------------------------------------------------------------
// Region row, ending with a "Watched" on/off button.
function regionFilterRow(storefront, watchedOnly, watchedTitle, { onStorefront, onWatched }) {
  const row = storefrontFilterRow("Region", storefront, onStorefront);
  const watched = el("button", `sf-filter-btn watched-toggle${watchedOnly ? " active" : ""}`, "Watched");
  watched.title = watchedTitle;
  watched.addEventListener("click", () => onWatched(!watchedOnly));
  row.querySelector(".sf-filter-bar").appendChild(watched);
  return row;
}

function releaseSortRow(sort, onPick) {
  return filterRow("Sort", [["release_date", "Release Date"], ["first_seen", "First Seen"]], sort, code => {
    ReleasesPrefs.setSort(code);
    onPick(code);
  });
}

// ---------------------------------------------------------------------------
// Page: New Releases
// ---------------------------------------------------------------------------
async function renderNewReleases(main, page = 1, query = "", storefront = "", watchedOnly = false, sort = state.currentSort) {
  state.currentPage = page;
  state.currentQuery = query;
  state.currentStorefront = storefront;
  state.currentWatchedOnly = watchedOnly;
  state.currentSort = sort;

  // Re-render with some settings changed; anything but paging goes back to page 1.
  const show = changes => {
    const s = { page: 1, query, storefront, watchedOnly, sort, ...changes };
    return renderNewReleases(main, s.page, s.query, s.storefront, s.watchedOnly, s.sort);
  };

  // Load config once
  if (state.configuredStorefronts === null || state.discoveryStorefronts === null) {
    try {
      const cfg = await API.get("/api/system/config");
      state.configuredStorefronts = cfg.check_storefronts || [];
      state.discoveryStorefronts = cfg.check_storefronts || [];
    } catch {
      state.configuredStorefronts = [];
      state.discoveryStorefronts = [];
    }
  }

  const sfSubtitle = state.discoveryStorefronts.length
    ? "Latest albums discovered across " + state.discoveryStorefronts.map(s => s.toUpperCase()).join(" · ")
    : "Latest albums discovered";

  // Skeleton
  main.innerHTML = "";
  const wrap = el("div", "page-enter");
  wrap.appendChild(buildHeader("🎵 New Releases", sfSubtitle));

  const { controls, filters, input } = buildListControls("Search title or artist…", query);
  input.id = "releases-search";
  bindListSearch(main, input, q => show({ query: q }));
  filters.appendChild(regionFilterRow(storefront, watchedOnly, "Show only releases from watched artists", {
    onStorefront: code => show({ storefront: code }),
    onWatched: on => show({ watchedOnly: on }),
  }));
  filters.appendChild(releaseSortRow(sort, code => show({ sort: code })));
  wrap.appendChild(controls);

  const gridWrap = el("div");
  gridWrap.appendChild(skeletonGrid(12));
  wrap.appendChild(gridWrap);
  main.appendChild(wrap);

  // Fetch
  await loadWatchedIds();
  let data;
  try {
    const qp = new URLSearchParams({ page, per_page: state.perPage, view: "new" });
    if (watchedOnly) qp.set("watched", "true");
    if (query) qp.set("q", query);
    if (storefront) qp.set("storefront", storefront);
    if (sort !== "release_date") qp.set("sort", sort);
    data = await API.get(`/api/releases?${qp}`);
  } catch {
    gridWrap.innerHTML = `<div class="empty-state"><div class="empty-icon">⚠️</div><div class="empty-title">Could not load releases</div><div class="empty-desc">Is the server running?</div></div>`;
    return;
  }

  gridWrap.innerHTML = "";

  if (!data.items.length) {
    gridWrap.innerHTML = `<div class="empty-state"><div class="empty-icon">🔍</div><div class="empty-title">No results</div><div class="empty-desc">${query ? `No matches for "${escapeHtml(query)}"` : "Run a refresh to fetch new releases"}</div></div>`;
    return;
  }

  gridWrap.appendChild(albumGrid(data.items));

  // Pagination
  const totalPages = Math.ceil(data.total / state.perPage);
  if (totalPages > 1) {
    gridWrap.appendChild(buildPagination(page, totalPages, p => show({ page: p })));
  }
}

// ---------------------------------------------------------------------------
// Page: All Albums
// ---------------------------------------------------------------------------
async function renderAllReleases(main, page = 1, query = "", storefront = "", watchedOnly = false, typeFilter = "", sort = state.currentSort) {
  state.currentSort = sort;
  // Remember where the user is so route() can put them back here (see app.js)
  state.allReleasesPage = page;
  state.allReleasesQuery = query;
  state.allReleasesStorefront = storefront;
  state.allReleasesWatchedOnly = watchedOnly;
  state.allReleasesTypeFilter = typeFilter;

  // Re-render with some settings changed; anything but paging goes back to page 1.
  const show = changes => {
    const s = { page: 1, query, storefront, watchedOnly, typeFilter, sort, ...changes };
    return renderAllReleases(main, s.page, s.query, s.storefront, s.watchedOnly, s.typeFilter, s.sort);
  };

  main.innerHTML = "";
  const wrap = el("div", "page-enter");
  wrap.appendChild(buildHeader("📀 All Albums", "Every album in your local database"));

  const { controls, filters, input } = buildListControls("Search title or artist…", query);
  bindListSearch(main, input, q => show({ query: q }));
  wrap.appendChild(controls);

  if (state.configuredStorefronts === null) {
    try {
      const cfg = await API.get("/api/system/config");
      state.configuredStorefronts = cfg.check_storefronts || [];
    } catch {
      state.configuredStorefronts = [];
    }
  }

  filters.appendChild(regionFilterRow(storefront, watchedOnly, "Show only albums from watched artists", {
    onStorefront: code => show({ storefront: code }),
    onWatched: on => show({ watchedOnly: on }),
  }));
  const types = [["", "All"], ...RELEASE_TYPE_ORDER.map(k => [k, RELEASE_TYPE_LABELS[k]])];
  filters.appendChild(filterRow("Type", types, typeFilter, code => show({ typeFilter: code })));
  filters.appendChild(releaseSortRow(sort, code => show({ sort: code })));

  const gridWrap = el("div");
  gridWrap.appendChild(skeletonGrid(12));
  wrap.appendChild(gridWrap);
  main.appendChild(wrap);

  await loadWatchedIds();
  let data;
  try {
    const qp = new URLSearchParams({ page, per_page: state.perPage });
    if (watchedOnly) qp.set("watched", "true");
    if (query) qp.set("q", query);
    if (storefront) qp.set("storefront", storefront);
    if (typeFilter) qp.set("release_type", typeFilter);
    if (sort !== "release_date") qp.set("sort", sort);
    data = await API.get(`/api/releases?${qp}`);
  } catch {
    gridWrap.innerHTML = `<div class="empty-state"><div class="empty-icon">⚠️</div><div class="empty-title">Could not load</div></div>`;
    return;
  }

  gridWrap.innerHTML = "";
  if (!data.items.length) {
    gridWrap.innerHTML = `<div class="empty-state"><div class="empty-icon">📀</div><div class="empty-title">No albums yet</div><div class="empty-desc">Go to <a href="#/watchlist" style="color:var(--accent)">Artist Watchlist</a>, search for an artist, and fetch their releases from the artist page</div></div>`;
    return;
  }

  gridWrap.appendChild(albumGrid(data.items));

  const totalPages = Math.ceil(data.total / state.perPage);
  if (totalPages > 1) {
    gridWrap.appendChild(buildPagination(page, totalPages, p => show({ page: p })));
  }
}
