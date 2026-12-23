/* =========================================================
   AM Discovery — UI components, artwork, storefronts, cards
   ========================================================= */

"use strict";

function formatBadges(formats) {
  if (!formats || !formats.length) return null;
  const wrap = el("div", "format-badges");
  for (const key of formats) {
    const label = FORMAT_LABELS[key];
    if (!label) continue;
    const span = el("span", `format-badge ${key}`, label);
    wrap.appendChild(span);
  }
  return wrap.childElementCount ? wrap : null;
}

function artworkEl(artworkUrl, cls) {
  if (artworkUrl) {
    const img = el("img", cls || "album-artwork");
    img.src = artworkUrl;
    img.alt = "";
    img.loading = "lazy";
    img.onerror = () => { img.replaceWith(placeholderEl(cls)); };
    return img;
  }
  return placeholderEl(cls);
}

// Artist picture, or the first letter of the name when there is no artwork or it
// doesn't load. The image gets the class `<cls>-img`.
function avatarEl(cls, name, artworkUrl, { lazy = true } = {}) {
  const avatar = el("div", cls);
  const showInitial = () => { avatar.textContent = (name || "?")[0].toUpperCase(); };
  if (!artworkUrl) {
    showInitial();
    return avatar;
  }
  const img = el("img", `${cls}-img`);
  img.src = artworkUrl;
  img.alt = "";
  if (lazy) img.loading = "lazy";
  img.onerror = showInitial;
  avatar.appendChild(img);
  return avatar;
}

function placeholderEl(cls) {
  const d = el("div",
    cls === "album-artwork"       ? "album-artwork-placeholder" :
    cls === "modal-artwork"       ? "modal-artwork-placeholder" :
    cls === "modal-artwork-thumb" ? "modal-artwork-thumb-placeholder" :
    "album-artwork-placeholder"
  );
  d.textContent = "♫";
  return d;
}

// Storefronts with hardcoded CSS colors — all others get a palette color
const SF_CSS_KNOWN = new Set(["hk", "jp", "my", "tw", "sg"]);
const SF_PALETTE = [
  { bg: "rgba(180,100,255,0.2)", fg: "#b464ff" }, // purple
  { bg: "rgba(255,140,0,0.2)",   fg: "#ff8c00" }, // orange
  { bg: "rgba(0,200,200,0.2)",   fg: "#00c8c8" }, // cyan
  { bg: "rgba(255,100,180,0.2)", fg: "#ff64b4" }, // pink
  { bg: "rgba(100,220,150,0.2)", fg: "#64dc96" }, // mint
  { bg: "rgba(255,180,100,0.2)", fg: "#ffb464" }, // peach
  { bg: "rgba(150,100,255,0.2)", fg: "#9664ff" }, // violet
  { bg: "rgba(0,180,255,0.2)",   fg: "#00b4ff" }, // sky
  { bg: "rgba(255,60,60,0.2)",   fg: "#ff3c3c" }, // red
  { bg: "rgba(180,220,60,0.2)",  fg: "#b4dc3c" }, // lime
  { bg: "rgba(255,120,180,0.2)", fg: "#ff78b4" }, // rose
  { bg: "rgba(60,180,255,0.2)",  fg: "#3cb4ff" }, // azure
];

function sfPaletteColor(sf) {
  const code = sf.toLowerCase();
  let hash = 0;
  for (let i = 0; i < code.length; i++) hash = (hash * 31 + code.charCodeAt(i)) & 0xffff;
  return SF_PALETTE[hash % SF_PALETTE.length];
}

// Returns an inline style string for storefronts not covered by CSS
function sfChipInlineStyle(sf) {
  if (SF_CSS_KNOWN.has(sf.toLowerCase())) return "";
  const { bg, fg } = sfPaletteColor(sf);
  return `background:${bg};color:${fg};`;
}

// Applies dynamic palette color to a chip element if needed
function applysfChipColor(el, sf) {
  const style = sfChipInlineStyle(sf);
  if (style) el.style.cssText += style;
}

// Applies palette color to a meta-src-btn for unknown storefronts (active state only)
function applyMetaSrcBtnColor(btn, sf, isActive) {
  if (SF_CSS_KNOWN.has(sf.toLowerCase()) || !isActive) return;
  const { bg, fg } = sfPaletteColor(sf);
  btn.style.color = fg;
  btn.style.background = bg;
  btn.style.borderColor = bg.replace("0.2)", "0.4)");
}

// Foreground colour of a storefront chip — mirrors the hardcoded `.sf-chip.<code>`
// classes in style.css, else the hashed palette. For tinting things that aren't
// chips (e.g. a storefront's differing tracklist rows).
const SF_CSS_FG = { hk: "#ff3c82", jp: "#ff503c", my: "#3cc864", tw: "#6496ff", sg: "#ffc83c" };
function sfColor(sf) {
  const code = sf.toLowerCase();
  return SF_CSS_FG[code] || sfPaletteColor(code).fg;
}

// The watched artist's preferred storefront gets a dashed ring (style.css
// `.sf-preferred`) wherever a storefront chip/button for it appears.
const SF_PREFERRED_TITLE = "Watched artist's preferred storefront";
function markPreferredSf(node, sf, preferredSf) {
  if (!preferredSf || !sf || sf.toLowerCase() !== preferredSf.toLowerCase()) return node;
  node.classList.add("sf-preferred");
  node.title = node.title ? `${node.title} · ${SF_PREFERRED_TITLE}` : SF_PREFERRED_TITLE;
  return node;
}

// Returns full <span class="sf-chip ..."> HTML for use in innerHTML, with optional extra style.
// Pass `preferredSf` to ring the chip when it is the watched artist's preferred storefront.
function sfChipHtml(sf, extraStyle = "", preferredSf = null) {
  const inlineStyle = sfChipInlineStyle(sf) + extraStyle;
  const styleAttr = inlineStyle ? ` style="${inlineStyle}"` : "";
  const isPref = preferredSf && sf.toLowerCase() === preferredSf.toLowerCase();
  const prefAttrs = isPref ? ` title="${SF_PREFERRED_TITLE}"` : "";
  return `<span class="sf-chip ${sf.toLowerCase()}${isPref ? " sf-preferred" : ""}"${styleAttr}${prefAttrs}>${sf.toUpperCase()}</span>`;
}

// Build a Harmony seed URL for an album in a given storefront.
// Shared by the album modal and the admin page; the host is the user's
// HarmonyPrefs choice (cookie), defaulting to HARMONY_DEFAULT_HOST.
function buildHarmonyUrl(storeAdamId, storefront, upc, regions) {
  const amUrl = `https://music.apple.com/${storefront}/album/${storeAdamId}`;
  const params = new URLSearchParams({ url: amUrl });
  params.set("gtin", upc || "");
  params.set("region", (regions || []).map(s => s.toUpperCase()).join(","));
  params.set("category", "preferred");
  return `${HarmonyPrefs.getHost()}/release?${params.toString()}`;
}

function sfChips(storefronts, preferredSf = null) {
  const div = el("div", "sf-chips");
  (storefronts || []).forEach(sf => {
    const c = el("span", `sf-chip ${sf.toLowerCase()}`);
    applysfChipColor(c, sf);
    c.textContent = sf.toUpperCase();
    markPreferredSf(c, sf, preferredSf);
    div.appendChild(c);
  });
  return div;
}

function skeletonGrid(n = 12) {
  const grid = el("div", "loading-grid");
  for (let i = 0; i < n; i++) {
    const card = el("div", "skeleton-card");
    card.innerHTML = `<div class="skeleton-art"></div><div class="skeleton-line"></div><div class="skeleton-line short"></div>`;
    grid.appendChild(card);
  }
  return grid;
}

// ---------------------------------------------------------------------------
// Utility components
// ---------------------------------------------------------------------------
function buildHeader(title, subtitle) {
  const header = el("div", "page-header");
  const h = el("h1", "page-title", title);
  header.appendChild(h);
  if (subtitle) {
    header.appendChild(el("p", "page-subtitle", subtitle));
  }
  return header;
}

function buildPagination(current, total, onPage) {
  const wrap = el("div", "pagination");

  const scrollTop = () => window.scrollTo(0, 0);

  const prev = el("button", "page-btn page-prev", "← Prev");
  prev.title = "Previous page (← key)";
  prev.disabled = current <= 1;
  prev.addEventListener("click", () => { scrollTop(); onPage(current - 1); });
  wrap.appendChild(prev);

  // Show up to 5 page buttons
  const start = Math.max(1, current - 2);
  const end = Math.min(total, start + 4);
  for (let p = start; p <= end; p++) {
    const btn = el("button", `page-btn${p === current ? " active" : ""}`, String(p));
    btn.addEventListener("click", () => { scrollTop(); onPage(p); });
    wrap.appendChild(btn);
  }

  const info = el("span", "page-info", `Page ${current} of ${total}`);
  wrap.appendChild(info);

  const next = el("button", "page-btn page-next", "Next →");
  next.title = "Next page (→ key)";
  next.disabled = current >= total;
  next.addEventListener("click", () => { scrollTop(); onPage(current + 1); });
  wrap.appendChild(next);

  return wrap;
}

// Top of a list page: filter rows on the left, search box on the right.
function buildListControls(placeholder, query = "") {
  const controls = el("div", "page-controls");
  const filters = el("div", "page-controls-filters");
  const search = el("div", "page-controls-search");
  const input = el("input", "search-input");
  input.type = "text";
  input.placeholder = placeholder;
  input.value = query;
  search.appendChild(input);
  controls.appendChild(filters);
  controls.appendChild(search);
  return { controls, filters, input };
}

// A labelled row of filter or sort buttons. `options` is [[code, text], …]; the
// one whose code is `active` is highlighted, and a click calls `onPick(code)`.
// `btnCls(code)` gives each button's class.
function filterRow(label, options, active, onPick, { barCls = "type-filter-bar", btnCls = () => "type-filter-btn" } = {}) {
  const bar = el("div", barCls);
  options.forEach(([code, text]) => {
    const btn = el("button", btnCls(code) + (code === active ? " active" : ""), text);
    btn.addEventListener("click", () => onPick(code));
    bar.appendChild(btn);
  });
  const row = el("div", "filter-row");
  row.appendChild(el("span", "filter-row-label", label));
  row.appendChild(bar);
  return row;
}

// filterRow with "All" plus every configured storefront.
function storefrontFilterRow(label, active, onPick) {
  const options = [["", "All"], ...(state.configuredStorefronts || []).map(sf => [sf.toLowerCase(), sf.toUpperCase()])];
  return filterRow(label, options, active, onPick, {
    barCls: "sf-filter-bar",
    btnCls: code => "sf-filter-btn" + (code ? ` ${code}` : ""),
  });
}

// Letter an artist is listed under in an A–Z index: "#" for anything but A–Z.
function indexLetter(name) {
  const first = (name || "?")[0].toUpperCase();
  return /[A-Z]/.test(first) ? first : "#";
}

// A–Z index for a paginated alphabetical list. `entries` is [letter, page] for
// every item, in list order; letters without items are disabled and those on
// `currentPage` are highlighted. A click calls onJump(letter, its first page).
function alphaIndexEl(entries, currentPage, onJump) {
  const firstPage = {};
  const lastPage = {};
  entries.forEach(([letter, page]) => {
    firstPage[letter] ??= page;
    lastPage[letter] = page;
  });
  const index = el("div", "alpha-index");
  [..."#ABCDEFGHIJKLMNOPQRSTUVWXYZ"].forEach(letter => {
    const btn = el("button", "alpha-index-btn", letter);
    if (letter in firstPage) {
      btn.classList.add("has-artists");
      if (currentPage >= firstPage[letter] && currentPage <= lastPage[letter]) btn.classList.add("current");
      btn.addEventListener("click", () => onJump(letter, firstPage[letter]));
    } else {
      btn.disabled = true;
    }
    index.appendChild(btn);
  });
  return index;
}

// Search box of a list page. `run(query)` re-renders the page, which replaces
// the box itself, so focus, caret and the exact text are carried over to the new
// one and typing isn't interrupted. Text still being composed in an IME (Chinese,
// Japanese, …) isn't searched yet: replacing the box would cancel it.
function bindListSearch(main, input, run) {
  const page = _activeRoute;
  const search = debounce(e => {
    if (e.isComposing || _activeRoute !== page) return;  // still composing / left the page
    const typing = document.activeElement === input;
    const { value, selectionStart, selectionEnd } = input;
    run(value.trim());
    const next = typing && main.querySelector(".page-controls-search .search-input");
    if (!next) return;
    next.value = value;
    next.focus();
    next.setSelectionRange(selectionStart, selectionEnd);
  }, 350);
  input.addEventListener("input", search);
  input.addEventListener("compositionend", search);
}

// ← / → page through whichever paginated list is on screen, by clicking its
// Prev / Next button. While a page is loading there is no pagination in the
// DOM (or the button is disabled), so extra presses are simply ignored.
// Left alone: modified keys (Alt+← is browser Back), held-down repeats, text
// fields and selects (arrows move the caret / option), and an open modal
// or artwork lightbox.
function handlePaginationKey(e) {
  if (e.key !== "ArrowLeft" && e.key !== "ArrowRight") return;
  if (e.defaultPrevented || e.repeat || e.altKey || e.ctrlKey || e.metaKey || e.shiftKey) return;
  if (e.target.closest?.("input:not([type=checkbox]), textarea, select, [contenteditable]")) return;
  if ($("modal-overlay").style.display !== "none" || document.querySelector(".image-lightbox")) return;
  const btn = $("main-content").querySelector(e.key === "ArrowLeft" ? ".page-prev" : ".page-next");
  if (!btn || btn.disabled) return;
  e.preventDefault();
  btn.click();
}

// ---------------------------------------------------------------------------
// Internal hash-route link
// ---------------------------------------------------------------------------
// A real <a href="#/..."> so the browser's own gestures work — ⌘/Ctrl-click
// opens a background tab, middle-click too, Shift-click a new window, and the
// context menu offers "Open link in new tab". A plain left-click is handled
// in-app instead so `onNav` (artist hint, closing a modal) still runs first.
//
// Clicks are always stopped from bubbling: these links usually sit inside a
// clickable card, and a ⌘-click that also popped the album modal would be
// worse than no new tab at all.
function routeLink(hash, cls, text, onNav) {
  const a = el("a", cls, text);
  a.href = hash;
  const stop = e => e.stopPropagation();
  a.addEventListener("mousedown", stop);
  a.addEventListener("auxclick", stop);
  a.addEventListener("click", e => {
    e.stopPropagation();
    if (isModifiedClick(e)) return;  // leave new-tab/window/download to the browser
    e.preventDefault();
    if (onNav) onNav();
    location.hash = hash;
  });
  return a;
}

// ---------------------------------------------------------------------------
// Artist links helper — renders multiple linked artist names or falls back
// to a single artist name/link when artists_json is not available.
// ---------------------------------------------------------------------------
function makeArtistLinks(album, cls, onNav) {
  const artists = album.artists_json;
  if (Array.isArray(artists) && artists.length) {
    const wrap = el("span", cls);
    wrap.classList.add("multi");
    artists.forEach((a, i) => {
      if (i > 0) wrap.appendChild(document.createTextNode(", "));
      if (a.id) {
        wrap.appendChild(routeLink(`#/artist/${a.id}`, "artist-link", a.name || "—", () => {
          state.artistHint = { id: String(a.id), name: a.name, url: a.url, artwork_url: a.artwork_url, genre: a.genre };
          if (onNav) onNav();
        }));
      } else {
        wrap.appendChild(el("span", "artist-link", a.name || "—"));
      }
    });
    wrap.title = album.artist || "";
    return wrap;
  }

  const wrap = album.artist_id
    ? routeLink(`#/artist/${album.artist_id}`, cls, album.artist || "—", onNav)
    : el("span", cls, album.artist || "—");
  wrap.title = album.artist || "";
  return wrap;
}

// ---------------------------------------------------------------------------
// Album card
// ---------------------------------------------------------------------------
function albumCard(album) {
  const card = el("div", `album-card${album.watched ? " watched" : ""}`);
  card.dataset.id = album.store_adam_id;

  if (album.watched) {
    const badge = el("span", "watched-badge", "⭐");
    card.appendChild(badge);
  }

  const artWrap = el("div", "album-art-wrap");
  artWrap.appendChild(artworkEl(album.artwork_url, "album-artwork"));
  if (album.mb_seed_status === "needs_seeding" && !album.hidden_from_seeding) {
    const seed = el("span", "seed-badge", "🌱");
    seed.title = "Missing from MusicBrainz — needs seeding";
    artWrap.appendChild(seed);
  }
  if (album.track_count) {
    const mvCount = album.music_video_count || 0;
    const songCount = album.track_count - mvCount;
    const chipLabel = mvCount > 0 ? `${songCount}+${mvCount}` : `${album.track_count}`;
    const tc = el("span", "track-count-chip", chipLabel);
    artWrap.appendChild(tc);
  }
  card.appendChild(artWrap);

  const info = el("div", "album-info");

  const title = el("div", "album-title", album.title || "—");
  title.title = album.title || "";
  info.appendChild(title);

  info.appendChild(makeArtistLinks(album, "album-artist"));

  if (album.genre) {
    const genre = el("div", "release-date", album.genre);
    genre.style.color = "var(--text-dim)";
    info.appendChild(genre);
  }

  const meta = el("div", "album-meta");
  const dateEl = el("span", `release-date${isFutureDate(album.release_date) ? " future" : ""}`, formatDate(album.release_date));
  meta.appendChild(dateEl);

  if (album.release_type) {
    const TYPE_SHORT = {
      "main-albums":        "Album",
      "compilation-albums": "Comp.",
      "live-albums":        "Live",
      "singles-eps":        "Single/EP",
    };
    const chip = el("span", `release-type-chip rt-${album.release_type}`, TYPE_SHORT[album.release_type] || album.release_type);
    meta.appendChild(chip);
  }

  const sf = sfChips(album.storefronts);
  meta.appendChild(sf);
  info.appendChild(meta);
  card.appendChild(info);

  // A real link stretched over the whole tile (see .album-card-link), so a
  // plain click routes to #/album/<id> and Ctrl/⌘/middle-click or "Open in new
  // tab" open the album on its own. The tile stays a <div> because it already
  // holds artist links, and anchors can't nest.
  const link = el("a", "album-card-link");
  link.href = albumHash(album.store_adam_id);
  link.setAttribute("aria-label", [album.title, album.artist].filter(Boolean).join(" — ") || "Open album");
  card.appendChild(link);
  // Corner badges stack above the link (they carry tooltips); forward clicks
  // on them so the whole tile still opens the album.
  card.addEventListener("click", e => {
    if (e.target.closest("a")) return;
    link.click();
  });

  return card;
}

function albumGrid(albums) {
  const grid = el("div", "album-grid");
  albums.forEach(album => grid.appendChild(albumCard(album)));
  return grid;
}

// Route for an album's detail modal.
function albumHash(storeAdamId) {
  return `#/album/${encodeURIComponent(storeAdamId)}`;
}

// ---------------------------------------------------------------------------
// Artist card (circular artwork, navigates to in-app artist page)
// ---------------------------------------------------------------------------
function artistCard(artist) {
  const card = artist.id
    ? routeLink(`#/artist/${artist.id}`, "artist-card", null, () => {
        state.artistHint = {
          id: String(artist.id),
          name: artist.name,
          url: artist.url,
          artwork_url: artist.artwork_url,
          genre: artist.genre,
          born_or_formed: artist.born_or_formed,
          origin: artist.origin,
          artist_bio: artist.artist_bio,
          is_group: artist.is_group,
        };
      })
    : el("div", "artist-card");
  if (artist.id) card.dataset.id = artist.id;

  card.appendChild(artworkEl(artist.artwork_url, "album-artwork"));

  const name = el("div", "artist-card-name", artist.name || "—");
  name.title = artist.name || "";
  card.appendChild(name);

  if (artist.genre) {
    card.appendChild(el("div", "artist-card-genre", artist.genre));
  }

  return card;
}
