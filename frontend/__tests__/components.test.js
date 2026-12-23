"use strict";

const ctx = require("./setup-jsdom");

// ---------------------------------------------------------------------------
// sfChips
// ---------------------------------------------------------------------------

describe("sfChips", () => {
  test("returns a div element", () => {
    expect(ctx.appWindow.sfChips([]).tagName).toBe("DIV");
  });

  test("has class sf-chips", () => {
    expect(ctx.appWindow.sfChips([]).className).toBe("sf-chips");
  });

  test("creates one chip per storefront", () => {
    expect(ctx.appWindow.sfChips(["us", "jp", "hk"]).children.length).toBe(3);
  });

  test("chip text is uppercased storefront code", () => {
    const chips = ctx.appWindow.sfChips(["us"]);
    expect(chips.children[0].textContent).toBe("US");
  });

  test("chip className includes sf-chip and storefront code", () => {
    const chips = ctx.appWindow.sfChips(["jp"]);
    expect(chips.children[0].className).toContain("sf-chip");
    expect(chips.children[0].className).toContain("jp");
  });

  test("handles empty array — no chips", () => {
    expect(ctx.appWindow.sfChips([]).children.length).toBe(0);
  });

  test("handles null — no chips", () => {
    expect(ctx.appWindow.sfChips(null).children.length).toBe(0);
  });

  test("handles undefined — no chips", () => {
    expect(ctx.appWindow.sfChips(undefined).children.length).toBe(0);
  });

  test("preserves order of storefronts", () => {
    const chips = ctx.appWindow.sfChips(["us", "jp", "hk"]);
    expect(chips.children[0].textContent).toBe("US");
    expect(chips.children[1].textContent).toBe("JP");
    expect(chips.children[2].textContent).toBe("HK");
  });
});

// ---------------------------------------------------------------------------
// sfPaletteColor / sfChipInlineStyle / sfChipHtml / applysfChipColor
// ---------------------------------------------------------------------------

describe("sfPaletteColor", () => {
  test("returns an object with bg and fg", () => {
    const color = ctx.appWindow.sfPaletteColor("us");
    expect(color).toHaveProperty("bg");
    expect(color).toHaveProperty("fg");
  });

  test("same storefront always returns same color (deterministic)", () => {
    expect(ctx.appWindow.sfPaletteColor("kr")).toEqual(ctx.appWindow.sfPaletteColor("kr"));
  });

  test("different storefronts may return different colors", () => {
    const codes = ["us", "kr", "gb", "au", "fr", "de", "cn", "in"];
    const colors = codes.map(c => ctx.appWindow.sfPaletteColor(c).fg);
    const unique = new Set(colors);
    expect(unique.size).toBeGreaterThan(1);
  });
});

describe("sfChipInlineStyle", () => {
  test("returns empty string for known storefronts", () => {
    expect(ctx.appWindow.sfChipInlineStyle("hk")).toBe("");
    expect(ctx.appWindow.sfChipInlineStyle("jp")).toBe("");
    expect(ctx.appWindow.sfChipInlineStyle("my")).toBe("");
    expect(ctx.appWindow.sfChipInlineStyle("tw")).toBe("");
    expect(ctx.appWindow.sfChipInlineStyle("sg")).toBe("");
  });

  test("returns non-empty style string for unknown storefront", () => {
    const style = ctx.appWindow.sfChipInlineStyle("us");
    expect(style.length).toBeGreaterThan(0);
    expect(style).toContain("background:");
    expect(style).toContain("color:");
  });

  test("is case-insensitive — HK treated as known", () => {
    expect(ctx.appWindow.sfChipInlineStyle("HK")).toBe("");
  });
});

describe("sfChipHtml", () => {
  test("known storefront has no inline style attribute", () => {
    const html = ctx.appWindow.sfChipHtml("jp");
    expect(html).not.toContain("style=");
    expect(html).toContain("sf-chip jp");
    expect(html).toContain("JP");
  });

  test("unknown storefront includes inline style", () => {
    const html = ctx.appWindow.sfChipHtml("us");
    expect(html).toContain("style=");
    expect(html).toContain("sf-chip us");
    expect(html).toContain("US");
  });

  test("extra style is merged in", () => {
    const html = ctx.appWindow.sfChipHtml("us", "font-size:10px;");
    expect(html).toContain("font-size:10px;");
  });

  test("extra style applies to known storefronts too", () => {
    const html = ctx.appWindow.sfChipHtml("jp", "vertical-align:middle;");
    expect(html).toContain("style=");
    expect(html).toContain("vertical-align:middle;");
  });
});

describe("applysfChipColor", () => {
  test("does not set style on known storefronts", () => {
    const span = ctx.appWindow.document.createElement("span");
    ctx.appWindow.applysfChipColor(span, "hk");
    expect(span.style.background).toBe("");
  });

  test("sets background and color style on unknown storefronts", () => {
    const span = ctx.appWindow.document.createElement("span");
    ctx.appWindow.applysfChipColor(span, "us");
    expect(span.style.background).not.toBe("");
    expect(span.style.color).not.toBe("");
  });
});

describe("applyMetaSrcBtnColor", () => {
  test("does nothing for known storefront", () => {
    const btn = ctx.appWindow.document.createElement("button");
    ctx.appWindow.applyMetaSrcBtnColor(btn, "jp", true);
    expect(btn.style.color).toBe("");
  });

  test("does nothing when not active", () => {
    const btn = ctx.appWindow.document.createElement("button");
    ctx.appWindow.applyMetaSrcBtnColor(btn, "us", false);
    expect(btn.style.color).toBe("");
  });

  test("sets color, background, and borderColor when active and unknown", () => {
    const btn = ctx.appWindow.document.createElement("button");
    ctx.appWindow.applyMetaSrcBtnColor(btn, "us", true);
    expect(btn.style.color).not.toBe("");
    expect(btn.style.background).not.toBe("");
    expect(btn.style.borderColor).not.toBe("");
  });
});

// ---------------------------------------------------------------------------
// sfChips — unknown storefront gets palette color
// ---------------------------------------------------------------------------

describe("sfChips dynamic color", () => {
  test("unknown storefront chip has inline style applied", () => {
    const chips = ctx.appWindow.sfChips(["us"]);
    const chip = chips.children[0];
    expect(chip.style.background).not.toBe("");
  });

  test("known storefront chip has no inline background style", () => {
    const chips = ctx.appWindow.sfChips(["jp"]);
    const chip = chips.children[0];
    expect(chip.style.background).toBe("");
  });
});

// ---------------------------------------------------------------------------
// skeletonGrid
// ---------------------------------------------------------------------------

describe("skeletonGrid", () => {
  test("returns div with class loading-grid", () => {
    expect(ctx.appWindow.skeletonGrid().className).toBe("loading-grid");
  });

  test("creates 12 skeleton cards by default", () => {
    expect(ctx.appWindow.skeletonGrid().children.length).toBe(12);
  });

  test("creates the specified number of cards", () => {
    expect(ctx.appWindow.skeletonGrid(6).children.length).toBe(6);
  });

  test("creates zero cards when n=0", () => {
    expect(ctx.appWindow.skeletonGrid(0).children.length).toBe(0);
  });

  test("each card has class skeleton-card", () => {
    const grid = ctx.appWindow.skeletonGrid(3);
    for (const card of grid.children) {
      expect(card.className).toBe("skeleton-card");
    }
  });

  test("each card contains skeleton-art child element", () => {
    const grid = ctx.appWindow.skeletonGrid(1);
    expect(grid.children[0].innerHTML).toContain("skeleton-art");
  });

  test("creates 1 card when n=1", () => {
    expect(ctx.appWindow.skeletonGrid(1).children.length).toBe(1);
  });
});

// ---------------------------------------------------------------------------
// formatBadges
// ---------------------------------------------------------------------------

describe("formatBadges", () => {
  test("returns null for null", () => {
    expect(ctx.appWindow.formatBadges(null)).toBeNull();
  });

  test("returns null for undefined", () => {
    expect(ctx.appWindow.formatBadges(undefined)).toBeNull();
  });

  test("returns null for empty array", () => {
    expect(ctx.appWindow.formatBadges([])).toBeNull();
  });

  test("returns null when all formats are unknown", () => {
    expect(ctx.appWindow.formatBadges(["totally-unknown"])).toBeNull();
  });

  test("returns a div element for known format", () => {
    const result = ctx.appWindow.formatBadges(["lossless"]);
    expect(result).not.toBeNull();
    expect(result.tagName).toBe("DIV");
  });

  test("creates one badge per known format", () => {
    const result = ctx.appWindow.formatBadges(["lossless", "atmos"]);
    expect(result.children.length).toBe(2);
  });

  test("lossless badge text is 'Lossless'", () => {
    expect(ctx.appWindow.formatBadges(["lossless"]).children[0].textContent).toBe("Lossless");
  });

  test("lossy-stereo badge text is 'AAC'", () => {
    expect(ctx.appWindow.formatBadges(["lossy-stereo"]).children[0].textContent).toBe("AAC");
  });

  test("hi-res-lossless badge text is 'Hi-Res Lossless'", () => {
    expect(ctx.appWindow.formatBadges(["hi-res-lossless"]).children[0].textContent).toBe("Hi-Res Lossless");
  });

  test("atmos badge text is 'Dolby Atmos'", () => {
    expect(ctx.appWindow.formatBadges(["atmos"]).children[0].textContent).toBe("Dolby Atmos");
  });

  test("spatial badge text is 'Spatial Audio'", () => {
    expect(ctx.appWindow.formatBadges(["spatial"]).children[0].textContent).toBe("Spatial Audio");
  });

  test("adm badge text is 'Apple Digital Masters'", () => {
    expect(ctx.appWindow.formatBadges(["adm"]).children[0].textContent).toBe("Apple Digital Masters");
  });

  test("badge has class containing the format key", () => {
    const result = ctx.appWindow.formatBadges(["atmos"]);
    expect(result.children[0].className).toContain("atmos");
  });

  test("badge has class format-badge", () => {
    const result = ctx.appWindow.formatBadges(["lossless"]);
    expect(result.children[0].className).toContain("format-badge");
  });

  test("skips unknown formats but renders known ones in the same array", () => {
    const result = ctx.appWindow.formatBadges(["unknown", "lossless"]);
    expect(result).not.toBeNull();
    expect(result.children.length).toBe(1);
    expect(result.children[0].textContent).toBe("Lossless");
  });

  test("wrap div has class format-badges", () => {
    const result = ctx.appWindow.formatBadges(["lossless"]);
    expect(result.className).toBe("format-badges");
  });
});

// ---------------------------------------------------------------------------
// placeholderEl
// ---------------------------------------------------------------------------

describe("placeholderEl", () => {
  test("returns a div", () => {
    expect(ctx.appWindow.placeholderEl("album-artwork").tagName).toBe("DIV");
  });

  test("album-artwork class gives album-artwork-placeholder", () => {
    expect(ctx.appWindow.placeholderEl("album-artwork").className).toBe("album-artwork-placeholder");
  });

  test("modal-artwork class gives modal-artwork-placeholder", () => {
    expect(ctx.appWindow.placeholderEl("modal-artwork").className).toBe("modal-artwork-placeholder");
  });

  test("modal-artwork-thumb class gives modal-artwork-thumb-placeholder", () => {
    expect(ctx.appWindow.placeholderEl("modal-artwork-thumb").className).toBe("modal-artwork-thumb-placeholder");
  });

  test("any other class gives album-artwork-placeholder", () => {
    expect(ctx.appWindow.placeholderEl("something-else").className).toBe("album-artwork-placeholder");
  });

  test("text content is musical note", () => {
    expect(ctx.appWindow.placeholderEl("album-artwork").textContent).toBe("♫");
  });
});

// ---------------------------------------------------------------------------
// makeArtistLinks
// ---------------------------------------------------------------------------

describe("makeArtistLinks", () => {
  const makeArtistLinks = (...args) => ctx.appWindow.makeArtistLinks(...args);

  test("falls back to single artist text when artists_json is absent", () => {
    const album = { artist: "Test Artist", artist_id: "A1", artists_json: null };
    const el = makeArtistLinks(album, "album-artist");
    expect(el.className).toBe("album-artist");
    expect(el.textContent).toBe("Test Artist");
  });

  test("falls back to dash when artist is absent and no artists_json", () => {
    const album = { artist: null, artist_id: null, artists_json: null };
    const el = makeArtistLinks(album, "album-artist");
    expect(el.textContent).toBe("—");
  });

  test("renders single artist-link span for single-artist artists_json", () => {
    const album = {
      artist: "Jay Chou",
      artist_id: "300117743",
      artists_json: [{ id: "300117743", name: "Jay Chou", url: "https://music.apple.com/tw/artist/1" }],
    };
    const wrap = makeArtistLinks(album, "album-artist");
    const links = wrap.querySelectorAll(".artist-link");
    expect(links.length).toBe(1);
    expect(links[0].textContent).toBe("Jay Chou");
  });

  test("renders multiple artist-link spans for multi-artist albums", () => {
    const album = {
      artist: "Artist A & Artist B",
      artist_id: "A1",
      artists_json: [
        { id: "A1", name: "Artist A", url: null },
        { id: "A2", name: "Artist B", url: null },
      ],
    };
    const wrap = makeArtistLinks(album, "album-artist");
    const links = wrap.querySelectorAll(".artist-link");
    expect(links.length).toBe(2);
    expect(links[0].textContent).toBe("Artist A");
    expect(links[1].textContent).toBe("Artist B");
  });

  test("separates multiple artists with commas", () => {
    const album = {
      artist: "A & B",
      artist_id: "A1",
      artists_json: [
        { id: "A1", name: "A", url: null },
        { id: "A2", name: "B", url: null },
      ],
    };
    const wrap = makeArtistLinks(album, "album-artist");
    expect(wrap.textContent).toContain(", ");
  });

  test("sets title to combined artist string when using artists_json", () => {
    const album = {
      artist: "A & B",
      artist_id: "A1",
      artists_json: [
        { id: "A1", name: "A", url: null },
        { id: "A2", name: "B", url: null },
      ],
    };
    const wrap = makeArtistLinks(album, "album-artist");
    expect(wrap.title).toBe("A & B");
  });

  test("calls onNav callback when artist-link is clicked in multi-artist mode", () => {
    const album = {
      artist: "A & B",
      artist_id: "A1",
      artists_json: [
        { id: "A1", name: "A", url: null },
        { id: "A2", name: "B", url: null },
      ],
    };
    let called = false;
    const wrap = makeArtistLinks(album, "album-artist", () => { called = true; });
    wrap.querySelectorAll(".artist-link")[0].click();
    expect(called).toBe(true);
  });

  test("sets state.artistHint with full artist data when artist-link is clicked", () => {
    const album = {
      artist: "A & B",
      artist_id: "A1",
      artists_json: [
        { id: "A1", name: "Artist A", url: "https://music.apple.com/tw/artist/1", artwork_url: "https://example.com/a.jpg", genre: "Pop" },
        { id: "A2", name: "Artist B", url: "https://music.apple.com/tw/artist/2", artwork_url: "https://example.com/b.jpg", genre: "Rock" },
      ],
    };
    const wrap = makeArtistLinks(album, "album-artist");
    wrap.querySelectorAll(".artist-link")[1].click();
    const hint = ctx.appWindow.__test_state.artistHint;
    expect(hint.id).toBe("A2");
    expect(hint.name).toBe("Artist B");
    expect(hint.artwork_url).toBe("https://example.com/b.jpg");
    expect(hint.genre).toBe("Rock");
  });
});

// ---------------------------------------------------------------------------
// artistHint id type coercion (regression: Watch button from watchlist search)
// ---------------------------------------------------------------------------

describe("artistHint id type coercion", () => {
  test("String(numericId) matches string artistId from URL", () => {
    const numericId = 300117743;
    const hintId = String(numericId);
    const artistIdFromUrl = "300117743";
    expect(hintId === artistIdFromUrl).toBe(true);
  });

  test("numeric id does not match string artistId from URL (pre-fix behaviour)", () => {
    const numericId = 300117743;
    const artistIdFromUrl = "300117743";
    expect(numericId === artistIdFromUrl).toBe(false);
  });
});

// ---------------------------------------------------------------------------
// innerHTML += vs insertAdjacentHTML (regression: buttons lose listeners)
// ---------------------------------------------------------------------------

describe("insertAdjacentHTML preserves existing event listeners", () => {
  test("innerHTML += destroys existing event listeners", () => {
    const doc = ctx.appWindow.document;
    const div = doc.createElement("div");
    const btn = doc.createElement("button");
    let clicked = false;
    btn.addEventListener("click", () => { clicked = true; });
    div.appendChild(btn);

    // Simulate the buggy pattern
    div.innerHTML += "<span>appended</span>";

    // The button node was replaced — listener is gone
    div.querySelector("button").click();
    expect(clicked).toBe(false);
  });

  test("insertAdjacentHTML preserves existing event listeners", () => {
    const doc = ctx.appWindow.document;
    const div = doc.createElement("div");
    const btn = doc.createElement("button");
    let clicked = false;
    btn.addEventListener("click", () => { clicked = true; });
    div.appendChild(btn);

    // The fixed pattern
    div.insertAdjacentHTML("beforeend", "<span>appended</span>");

    // The button node is untouched — listener still works
    div.querySelector("button").click();
    expect(clicked).toBe(true);
  });
});

// ---------------------------------------------------------------------------
// albumCard — track-count chip
// ---------------------------------------------------------------------------

describe("albumCard track-count chip", () => {
  const baseAlbum = {
    store_adam_id: "123",
    title: "Test Album",
    artwork_url: null,
    artists: [{ id: "A1", name: "Artist", url: null }],
    release_date: "2024-01-01",
    storefronts: [],
    watched: false,
  };

  test("shows track-count chip when track_count is present", () => {
    const card = ctx.appWindow.albumCard({ ...baseAlbum, track_count: 10 });
    const chip = card.querySelector(".track-count-chip");
    expect(chip).not.toBeNull();
    expect(chip.textContent).toBe("10");
  });

  test("does not show track-count chip when track_count is absent", () => {
    const card = ctx.appWindow.albumCard({ ...baseAlbum });
    expect(card.querySelector(".track-count-chip")).toBeNull();
  });

  test("does not show track-count chip when track_count is 0", () => {
    const card = ctx.appWindow.albumCard({ ...baseAlbum, track_count: 0 });
    expect(card.querySelector(".track-count-chip")).toBeNull();
  });

  test("chip is inside album-art-wrap", () => {
    const card = ctx.appWindow.albumCard({ ...baseAlbum, track_count: 5 });
    const wrap = card.querySelector(".album-art-wrap");
    expect(wrap).not.toBeNull();
    expect(wrap.querySelector(".track-count-chip")).not.toBeNull();
  });

  test("artwork is inside album-art-wrap", () => {
    const card = ctx.appWindow.albumCard({ ...baseAlbum, track_count: 3 });
    const wrap = card.querySelector(".album-art-wrap");
    // placeholder used when artwork_url is null
    expect(wrap.querySelector(".album-artwork-placeholder")).not.toBeNull();
  });

  test("shows X+Y chip when music_video_count > 0", () => {
    const card = ctx.appWindow.albumCard({ ...baseAlbum, track_count: 2, music_video_count: 1 });
    const chip = card.querySelector(".track-count-chip");
    expect(chip).not.toBeNull();
    expect(chip.textContent).toBe("1+1");
  });

  test("shows plain count when music_video_count is 0", () => {
    const card = ctx.appWindow.albumCard({ ...baseAlbum, track_count: 10, music_video_count: 0 });
    const chip = card.querySelector(".track-count-chip");
    expect(chip).not.toBeNull();
    expect(chip.textContent).toBe("10");
  });

  test("shows plain count when music_video_count is absent", () => {
    const card = ctx.appWindow.albumCard({ ...baseAlbum, track_count: 5 });
    const chip = card.querySelector(".track-count-chip");
    expect(chip).not.toBeNull();
    expect(chip.textContent).toBe("5");
  });
});

// ---------------------------------------------------------------------------
// albumCard — seed (MusicBrainz needs-seeding) badge
// ---------------------------------------------------------------------------

describe("albumCard seed badge", () => {
  const baseAlbum = {
    store_adam_id: "123",
    title: "Test Album",
    artwork_url: null,
    artists: [{ id: "A1", name: "Artist", url: null }],
    release_date: "2024-01-01",
    storefronts: [],
    watched: false,
  };

  test("shows seed badge when mb_seed_status is needs_seeding", () => {
    const card = ctx.appWindow.albumCard({ ...baseAlbum, mb_seed_status: "needs_seeding" });
    const badge = card.querySelector(".seed-badge");
    expect(badge).not.toBeNull();
    expect(badge.textContent).toBe("🌱");
  });

  test("seed badge is inside album-art-wrap", () => {
    const card = ctx.appWindow.albumCard({ ...baseAlbum, mb_seed_status: "needs_seeding" });
    const wrap = card.querySelector(".album-art-wrap");
    expect(wrap.querySelector(".seed-badge")).not.toBeNull();
  });

  test("does not show seed badge when mb_seed_status is absent", () => {
    const card = ctx.appWindow.albumCard({ ...baseAlbum });
    expect(card.querySelector(".seed-badge")).toBeNull();
  });

  test("does not show seed badge for other mb_seed_status values", () => {
    const card = ctx.appWindow.albumCard({ ...baseAlbum, mb_seed_status: "present" });
    expect(card.querySelector(".seed-badge")).toBeNull();
  });

  test("does not show seed badge when release is hidden from seeding", () => {
    const card = ctx.appWindow.albumCard({
      ...baseAlbum,
      mb_seed_status: "needs_seeding",
      hidden_from_seeding: 1,
    });
    expect(card.querySelector(".seed-badge")).toBeNull();
  });
});

// ---------------------------------------------------------------------------
// buildPagination scroll-to-top
// ---------------------------------------------------------------------------

describe("buildPagination scroll-to-top", () => {
  let windowScrollCalls;

  beforeEach(() => {
    windowScrollCalls = [];
    ctx.appWindow.scrollTo = (...args) => windowScrollCalls.push(args);
  });

  test("scrolls window to top when a page button is clicked", () => {
    const onPage = jest.fn();
    const pagination = ctx.appWindow.__test_buildPagination(2, 5, onPage);

    // Click the first numbered page button (start = max(1, 2-2) = 1)
    const pageBtn = pagination.querySelector(".page-btn:not([disabled])");
    pageBtn.click();

    expect(windowScrollCalls.length).toBeGreaterThan(0);
    expect(windowScrollCalls[0]).toEqual([0, 0]);
    expect(onPage).toHaveBeenCalled();
  });

  test("scrolls window to top when Prev button is clicked", () => {
    const onPage = jest.fn();
    const pagination = ctx.appWindow.__test_buildPagination(3, 5, onPage);

    const prevBtn = pagination.querySelector(".page-btn");
    prevBtn.click();

    expect(windowScrollCalls.length).toBeGreaterThan(0);
    expect(windowScrollCalls[0]).toEqual([0, 0]);
    expect(onPage).toHaveBeenCalledWith(2);
  });

  test("scrolls window to top when Next button is clicked", () => {
    const onPage = jest.fn();
    const pagination = ctx.appWindow.__test_buildPagination(2, 5, onPage);

    const buttons = pagination.querySelectorAll(".page-btn");
    const nextBtn = buttons[buttons.length - 1];
    nextBtn.click();

    expect(windowScrollCalls.length).toBeGreaterThan(0);
    expect(windowScrollCalls[0]).toEqual([0, 0]);
    expect(onPage).toHaveBeenCalledWith(3);
  });
});

// ---------------------------------------------------------------------------
// artistCard
// ---------------------------------------------------------------------------

describe("artistCard", () => {
  test("renders artist name and genre", () => {
    const card = ctx.appWindow.__test_artistCard({
      id: "ART1",
      name: "Test Artist",
      genre: "Pop",
      artwork_url: "https://example.com/a.jpg",
    });
    expect(card.className).toContain("artist-card");
    expect(card.querySelector(".artist-card-name").textContent).toBe("Test Artist");
    expect(card.querySelector(".artist-card-genre").textContent).toBe("Pop");
  });

  test("omits genre element when no genre supplied", () => {
    const card = ctx.appWindow.__test_artistCard({ id: "ART1", name: "Solo" });
    expect(card.querySelector(".artist-card-genre")).toBeNull();
  });

  test("sets data-id for lookup", () => {
    const card = ctx.appWindow.__test_artistCard({ id: "ART42", name: "X" });
    expect(card.dataset.id).toBe("ART42");
  });

  test("click navigates via hash to in-app artist page", () => {
    const card = ctx.appWindow.__test_artistCard({ id: "ART99", name: "Nav" });
    ctx.appWindow.location.hash = "#/";
    card.click();
    expect(ctx.appWindow.location.hash).toBe("#/artist/ART99");
  });

  test("falls back to dash when name is missing", () => {
    const card = ctx.appWindow.__test_artistCard({ id: "ART1" });
    expect(card.querySelector(".artist-card-name").textContent).toBe("—");
  });

  test("click sets state.artistHint with carried-through artist fields", () => {
    ctx.appWindow.__test_state.artistHint = null;
    const card = ctx.appWindow.__test_artistCard({
      id: "ART77",
      name: "Hint Artist",
      url: "https://music.apple.com/us/artist/77",
      artwork_url: "https://example.com/77.jpg",
      genre: "Indie",
      born_or_formed: "Formed 2018",
      origin: "Austin, Texas",
      artist_bio: "Bio text",
      is_group: true,
    });
    card.click();
    const hint = ctx.appWindow.__test_state.artistHint;
    expect(hint.id).toBe("ART77");
    expect(hint.name).toBe("Hint Artist");
    expect(hint.genre).toBe("Indie");
    expect(hint.born_or_formed).toBe("Formed 2018");
    expect(hint.origin).toBe("Austin, Texas");
    expect(hint.is_group).toBe(true);
  });
});

// ---------------------------------------------------------------------------
// routeLink — ⌘/Ctrl-click must open a new tab
// ---------------------------------------------------------------------------
// Artist names used to be <span>s with a click handler, so the browser had no
// link to open and ⌘-click silently did nothing (or popped the album modal).
// ---------------------------------------------------------------------------

describe("routeLink — new-tab gestures", () => {
  const routeLink = (...args) => ctx.appWindow.routeLink(...args);

  const clickWith = (node, init) => {
    const ev = new ctx.appWindow.MouseEvent("click", { bubbles: true, cancelable: true, ...init });
    node.dispatchEvent(ev);
    return ev;
  };

  test("renders a real anchor pointing at the in-app hash route", () => {
    const a = routeLink("#/artist/A1", "artist-link", "Artist A");
    expect(a.tagName).toBe("A");
    expect(a.getAttribute("href")).toBe("#/artist/A1");
    expect(a.textContent).toBe("Artist A");
    expect(a.className).toBe("artist-link");
  });

  test("plain click is handled in-app: default prevented, onNav run, hash set", () => {
    let navs = 0;
    const a = routeLink("#/artist/A1", "artist-link", "Artist A", () => { navs++; });
    ctx.appWindow.location.hash = "#/all";
    const ev = clickWith(a, {});
    expect(ev.defaultPrevented).toBe(true);
    expect(navs).toBe(1);
    expect(ctx.appWindow.location.hash).toBe("#/artist/A1");
  });

  test.each([
    ["meta (⌘)", { metaKey: true }],
    ["ctrl", { ctrlKey: true }],
    ["shift", { shiftKey: true }],
    ["middle-click", { button: 1 }],
  ])("%s click is left to the browser — default not prevented, no in-app nav", (_label, init) => {
    let navs = 0;
    const a = routeLink("#/artist/A1", "artist-link", "Artist A", () => { navs++; });
    const ev = clickWith(a, init);
    expect(ev.defaultPrevented).toBe(false);
    expect(navs).toBe(0);
  });

  test("clicks never reach the enclosing card, modified or not", () => {
    let cardClicks = 0;
    const card = ctx.appWindow.document.createElement("div");
    card.addEventListener("click", () => { cardClicks++; });
    const a = routeLink("#/artist/A1", "artist-link", "Artist A");
    card.appendChild(a);
    ctx.appWindow.document.body.appendChild(card);

    clickWith(a, {});
    clickWith(a, { metaKey: true });
    expect(cardClicks).toBe(0);

    card.remove();
  });
});

// ---------------------------------------------------------------------------
// Artist names are anchors everywhere they navigate
// ---------------------------------------------------------------------------

describe("artist names are openable in a new tab", () => {
  test("single-artist album card links the artist name", () => {
    const card = ctx.appWindow.__test_albumCard({
      store_adam_id: "1", title: "Album", artist: "Solo", artist_id: "A1", artists_json: null,
    });
    const name = card.querySelector(".album-artist");
    expect(name.tagName).toBe("A");
    expect(name.getAttribute("href")).toBe("#/artist/A1");
  });

  test("album card with no artist_id stays plain text", () => {
    const card = ctx.appWindow.__test_albumCard({
      store_adam_id: "1", title: "Album", artist: "Nobody", artist_id: null, artists_json: null,
    });
    const name = card.querySelector(".album-artist");
    expect(name.tagName).toBe("SPAN");
  });

  test("each name in a multi-artist album card is its own anchor", () => {
    const card = ctx.appWindow.__test_albumCard({
      store_adam_id: "1",
      title: "Album",
      artist: "A & B",
      artist_id: "A1",
      artists_json: [{ id: "A1", name: "A" }, { id: "A2", name: "B" }],
    });
    const links = card.querySelectorAll(".album-artist .artist-link");
    expect(Array.from(links).map(a => a.tagName)).toEqual(["A", "A"]);
    expect(Array.from(links).map(a => a.getAttribute("href"))).toEqual(["#/artist/A1", "#/artist/A2"]);
  });

  test("a listed artist without an id is not linked", () => {
    const wrap = ctx.appWindow.makeArtistLinks(
      { artist: "A & ?", artists_json: [{ id: "A1", name: "A" }, { id: null, name: "?" }] },
      "album-artist",
    );
    const parts = wrap.querySelectorAll(".artist-link");
    expect(parts[0].tagName).toBe("A");
    expect(parts[1].tagName).toBe("SPAN");
  });

  test("artistCard is an anchor to the artist page", () => {
    const card = ctx.appWindow.__test_artistCard({ id: "ART9", name: "Nav" });
    expect(card.tagName).toBe("A");
    expect(card.getAttribute("href")).toBe("#/artist/ART9");
  });

  test("artistCard without an id renders a non-navigating card", () => {
    const card = ctx.appWindow.__test_artistCard({ name: "Unknown" });
    expect(card.tagName).toBe("DIV");
    expect(card.querySelector(".artist-card-name").textContent).toBe("Unknown");
  });
});

// ---------------------------------------------------------------------------
// Preferred storefront marking (watched artist's preferred_source)
// ---------------------------------------------------------------------------

describe("preferred storefront marking", () => {
  test("sfChips rings only the preferred storefront chip", () => {
    const chips = ctx.appWindow.sfChips(["tw", "jp", "my"], "jp");
    const ringed = [...chips.children].filter(c => c.classList.contains("sf-preferred"));
    expect(ringed.map(c => c.textContent)).toEqual(["JP"]);
    expect(ringed[0].title).toBe("Watched artist's preferred storefront");
  });

  test("sfChips without a preferred storefront rings nothing", () => {
    const chips = ctx.appWindow.sfChips(["tw", "jp"]);
    expect(chips.querySelector(".sf-preferred")).toBeNull();
  });

  test("sfChipHtml adds the ring and title only for the preferred storefront", () => {
    expect(ctx.appWindow.sfChipHtml("jp", "", "jp")).toContain("sf-chip jp sf-preferred");
    expect(ctx.appWindow.sfChipHtml("jp", "", "jp")).toContain('title="Watched artist');
    expect(ctx.appWindow.sfChipHtml("tw", "", "jp")).not.toContain("sf-preferred");
    expect(ctx.appWindow.sfChipHtml("tw")).toBe('<span class="sf-chip tw">TW</span>');
  });

  test("markPreferredSf is case-insensitive and keeps an existing title", () => {
    const b = ctx.appWindow.document.createElement("button");
    b.title = "Send";
    ctx.appWindow.markPreferredSf(b, "JP", "jp");
    expect(b.classList.contains("sf-preferred")).toBe(true);
    expect(b.title).toBe("Send · Watched artist's preferred storefront");
  });

  test("markPreferredSf leaves other storefronts alone", () => {
    const b = ctx.appWindow.document.createElement("button");
    ctx.appWindow.markPreferredSf(b, "tw", "jp");
    ctx.appWindow.markPreferredSf(b, "tw", null);
    expect(b.classList.contains("sf-preferred")).toBe(false);
    expect(b.title).toBe("");
  });
});

describe("sfColor", () => {
  test("matches the hardcoded chip colours for known storefronts", () => {
    expect(ctx.appWindow.sfColor("jp")).toBe("#ff503c");
    expect(ctx.appWindow.sfColor("MY")).toBe("#3cc864");
    expect(ctx.appWindow.sfColor("tw")).toBe("#6496ff");
  });

  test("uses the hashed palette for other storefronts", () => {
    expect(ctx.appWindow.sfColor("us")).toBe(ctx.appWindow.sfPaletteColor("us").fg);
  });
});

// ---------------------------------------------------------------------------
// List page controls
// ---------------------------------------------------------------------------

describe("filterRow", () => {
  test("renders a labelled button per option, highlights the active one and reports clicks", () => {
    const onPick = jest.fn();
    const row = ctx.appWindow.filterRow("Status", [["", "All"], ["new", "New"]], "new", onPick, {
      barCls: "cs-filter-bar",
      btnCls: code => "cs-filter-btn" + (code ? ` status-${code}` : ""),
    });
    expect(row.querySelector(".filter-row-label").textContent).toBe("Status");
    const buttons = [...row.querySelectorAll(".cs-filter-bar button")];
    expect(buttons.map(b => [b.textContent, b.className])).toEqual([
      ["All", "cs-filter-btn"],
      ["New", "cs-filter-btn status-new active"],
    ]);
    buttons[0].click();
    expect(onPick).toHaveBeenCalledWith("");
  });

  test("storefrontFilterRow offers All plus the configured storefronts", () => {
    const state = ctx.appWindow.__test_state;
    const saved = state.configuredStorefronts;
    const options = sfs => {
      state.configuredStorefronts = sfs;
      const row = ctx.appWindow.storefrontFilterRow("Region", "jp", () => {});
      return [...row.querySelectorAll(".sf-filter-bar button")].map(b => [b.textContent, b.className]);
    };
    expect(options(["JP", "us"])).toEqual([
      ["All", "sf-filter-btn"],
      ["JP", "sf-filter-btn jp active"],
      ["US", "sf-filter-btn us"],
    ]);
    expect(options(null)).toEqual([["All", "sf-filter-btn"]]);
    state.configuredStorefronts = saved;
  });
});

describe("alphaIndexEl", () => {
  test("enables listed letters, highlights those on the current page and jumps to a letter's first page", () => {
    const onJump = jest.fn();
    const entries = ["9lives", "Abba", "abc", "Air", "Zed"].map((name, i) => [
      ctx.appWindow.indexLetter(name),
      Math.floor(i / 2),
    ]); // pages: [#, A], [A, A], [Z]
    const buttons = [...ctx.appWindow.alphaIndexEl(entries, 1, onJump).children];
    expect(buttons.map(b => b.textContent).join("")).toBe("#ABCDEFGHIJKLMNOPQRSTUVWXYZ");
    expect(buttons.filter(b => !b.disabled).map(b => b.textContent)).toEqual(["#", "A", "Z"]);
    expect(buttons.filter(b => b.classList.contains("current")).map(b => b.textContent)).toEqual(["A"]);
    buttons[1].click();
    expect(onJump).toHaveBeenCalledWith("A", 0);
  });

  test("indexLetter files non-Latin and missing names under #", () => {
    expect(["é", "張", "", null].map(ctx.appWindow.indexLetter)).toEqual(["#", "#", "#", "#"]);
  });
});

describe("avatarEl", () => {
  test("shows the artwork, and the initial when it is missing or fails to load", () => {
    const avatar = ctx.appWindow.avatarEl("artist-avatar", "yoasobi", "https://img/a.jpg");
    const img = avatar.querySelector("img.artist-avatar-img");
    expect(img.src).toBe("https://img/a.jpg");
    expect(avatar.textContent).toBe("");
    img.onerror();
    expect(avatar.innerHTML).toBe("Y");
    expect(ctx.appWindow.avatarEl("artist-avatar", null, null).outerHTML).toBe('<div class="artist-avatar">?</div>');
  });
});
