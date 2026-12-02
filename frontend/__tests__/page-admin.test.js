"use strict";

const ctx = require("./setup-jsdom");

// ---------------------------------------------------------------------------
// Admin page — Artists and Releases tabs
// ---------------------------------------------------------------------------

describe("Admin page", () => {
  let main;

  beforeEach(() => {
    main = ctx.appWindow.document.createElement("div");
    ctx.appWindow.document.body.appendChild(main);
    ctx.appWindow.fetch.mockClear();
    // Pre-seed config state so ensureAdminConfig skips the config fetch,
    // keeping the fetch sequence deterministic for each test.
    ctx.appWindow.__test_state.configuredStorefronts = ["tw", "hk"];
    ctx.appWindow.__test_state.discoveryStorefronts = ["tw", "hk"];
    ctx.appWindow.__test_state.homeStorefront = "my";
    ctx.appWindow.__test_state.adminGroupByArtist = false;
    ctx.appWindow.__test_state.adminReleaseSort = "release_date";
    ctx.appWindow.__test_state.adminReleaseCountry = "";
    ctx.appWindow.__test_state.adminReleasePage = 1;
  });

  afterEach(() => {
    main.remove();
  });

  function mockOnce(payload, ok = true) {
    ctx.appWindow.fetch.mockResolvedValueOnce({ ok, json: () => Promise.resolve(payload) });
  }

  // --- buildHarmonyUrl -----------------------------------------------------
  test("buildHarmonyUrl produces a Harmony release URL with all params", () => {
    const url = ctx.appWindow.__test_buildHarmonyUrl("A1", "tw", "12345", ["tw", "hk"]);
    expect(url).toContain("https://harmony.pulsewidth.org.uk/release?");
    expect(url).toContain(encodeURIComponent("https://music.apple.com/tw/album/A1"));
    expect(url).toContain("gtin=12345");
    expect(url).toContain("region=TW%2CHK");
    expect(url).toContain("category=preferred");
    expect(url).not.toContain("musicbrainz=");
  });

  test("buildHarmonyUrl uses the host saved in HarmonyPrefs", () => {
    ctx.appWindow.__test_HarmonyPrefs.setHost("https://harmony.mybrainz.dev");
    try {
      const url = ctx.appWindow.__test_buildHarmonyUrl("A1", "tw", "12345", ["tw"]);
      expect(url.startsWith("https://harmony.mybrainz.dev/release?")).toBe(true);
    } finally {
      ctx.appWindow.__test_HarmonyPrefs.reset();
    }
  });

  test("buildHarmonyUrl tolerates a missing UPC", () => {
    const url = ctx.appWindow.__test_buildHarmonyUrl("A1", "tw", null, []);
    expect(url).toContain("gtin=");
  });

  // --- Artists tab ---------------------------------------------------------
  test("renders unlinked artist with a suggestion and action buttons", async () => {
    mockOnce({
      total: 1,
      items: [
        {
          artist_id: "ART1",
          name: "Jay Chou",
          alt_name: null,
          preferred_source: "tw",
          am_url: "https://music.apple.com/tw/artist/ART1",
          am_discovery_url: "#/artist/ART1",
          suggestion_status: "pending",
          suggested_mbid: "mbid-1",
          suggested_name: "Jay Chou",
          score: 99,
          suggested_type: "Person",
          suggested_area: "Taiwan",
          suggested_disambiguation: "Taiwanese singer",
          mb_url: "https://musicbrainz.org/artist/mbid-1",
          candidates: [{ id: "mbid-1" }],
        },
      ],
    });
    await ctx.appWindow.__test_renderAdminArtists(main);

    expect(main.textContent).toContain("Jay Chou");
    const approve = Array.from(main.querySelectorAll("button")).find(b => b.textContent === "Approve");
    expect(approve).toBeTruthy();
    const mbLink = Array.from(main.querySelectorAll("a")).find(a => a.href.includes("musicbrainz.org/artist/mbid-1"));
    expect(mbLink).toBeTruthy();
    // Type / area / disambiguation are shown to help identify the match.
    expect(main.querySelector(".admin-suggestion-tag").textContent).toBe("Person · Taiwan");
    expect(main.querySelector(".admin-suggestion-disambig").textContent).toBe("Taiwanese singer");
    // Manual entry input present
    expect(main.querySelector(".admin-mbid-input")).toBeTruthy();
  });

  test("renders the artist avatar image when artwork_url is present", async () => {
    mockOnce({
      total: 1,
      items: [
        {
          artist_id: "ART1", name: "Jay", alt_name: null, preferred_source: "tw",
          artwork_url: "http://img.example/a.jpg", am_url: "x", am_discovery_url: "#/artist/ART1",
          suggestion_status: null, suggested_mbid: null, suggested_name: null, score: null,
          mb_url: null, candidates: [],
        },
      ],
    });
    await ctx.appWindow.__test_renderAdminArtists(main);
    const img = main.querySelector(".admin-artist-avatar-img");
    expect(img).toBeTruthy();
    expect(img.src).toContain("http://img.example/a.jpg");
  });

  test("falls back to the artist initial when no artwork_url", async () => {
    mockOnce({
      total: 1,
      items: [
        {
          artist_id: "ART1", name: "Jay", alt_name: null, preferred_source: "tw",
          artwork_url: null, am_url: "x", am_discovery_url: "#/artist/ART1",
          suggestion_status: null, suggested_mbid: null, suggested_name: null, score: null,
          mb_url: null, candidates: [],
        },
      ],
    });
    await ctx.appWindow.__test_renderAdminArtists(main);
    expect(main.querySelector(".admin-artist-avatar").textContent).toBe("J");
  });

  test("empty artists list shows the all-linked message", async () => {
    mockOnce({ total: 0, items: [] });
    await ctx.appWindow.__test_renderAdminArtists(main);
    expect(main.textContent).toContain("Every watched artist is linked");
  });

  test("Approve posts to the approve endpoint with the suggested MBID", async () => {
    mockOnce({
      total: 1,
      items: [
        {
          artist_id: "ART1", name: "Jay", alt_name: null, preferred_source: "tw",
          am_url: "x", am_discovery_url: "#/artist/ART1", suggestion_status: "pending",
          suggested_mbid: "mbid-1", suggested_name: "Jay", score: 99,
          mb_url: "https://musicbrainz.org/artist/mbid-1", candidates: [],
        },
      ],
    });
    await ctx.appWindow.__test_renderAdminArtists(main);

    mockOnce({ ok: true });      // approve POST
    mockOnce({ total: 0, items: [] }); // re-render GET
    const approve = Array.from(main.querySelectorAll("button")).find(b => b.textContent === "Approve");
    approve.click();
    await new Promise(r => setTimeout(r, 0));

    const approveCall = ctx.appWindow.fetch.mock.calls.find(c => String(c[0]).includes("/approve"));
    expect(approveCall).toBeTruthy();
    expect(JSON.parse(approveCall[1].body)).toEqual({ musicbrainz_id: "mbid-1" });
  });

  test("Search all button triggers the bulk search endpoint", async () => {
    mockOnce({
      total: 1,
      items: [
        {
          artist_id: "ART1", name: "Jay", alt_name: null, preferred_source: null,
          am_url: "x", am_discovery_url: "#/artist/ART1", suggestion_status: null,
          suggested_mbid: null, suggested_name: null, score: null, mb_url: null, candidates: [],
        },
      ],
    });
    await ctx.appWindow.__test_renderAdminArtists(main);

    // Queue: POST search-all, then first status poll (not running -> re-render), then re-render GET.
    mockOnce({ running: true, total: 1, done: 0 });
    mockOnce({ running: false, total: 1, done: 1, found: 1 });
    mockOnce({ total: 0, items: [] });
    const btn = Array.from(main.querySelectorAll("button")).find(b => b.textContent.includes("Search all"));
    expect(btn).toBeTruthy();
    btn.click();
    await new Promise(r => setTimeout(r, 0));

    const postCall = ctx.appWindow.fetch.mock.calls.find(
      c => String(c[0]).includes("/search-all") && c[1] && c[1].method === "POST"
    );
    expect(postCall).toBeTruthy();
  });

  test("Search all is disabled when every artist already has a suggestion", async () => {
    mockOnce({
      total: 1,
      items: [
        {
          artist_id: "ART1", name: "Jay", alt_name: null, preferred_source: "tw",
          am_url: "x", am_discovery_url: "#/artist/ART1", suggestion_status: "pending",
          suggested_mbid: "mbid-1", suggested_name: "Jay", score: 99,
          mb_url: "https://musicbrainz.org/artist/mbid-1", candidates: [],
        },
      ],
    });
    await ctx.appWindow.__test_renderAdminArtists(main);
    const btn = Array.from(main.querySelectorAll("button")).find(b => b.textContent.includes("Search all"));
    expect(btn.disabled).toBe(true);
  });

  test("approving reloads in place and restores scroll instead of jumping to top", async () => {
    mockOnce({
      total: 1,
      items: [
        {
          artist_id: "ART1", name: "Jay", alt_name: null, preferred_source: "tw",
          am_url: "x", am_discovery_url: "#/artist/ART1", suggestion_status: "pending",
          suggested_mbid: "mbid-1", suggested_name: "Jay", score: 99,
          mb_url: "https://musicbrainz.org/artist/mbid-1", candidates: [],
        },
      ],
    });
    await ctx.appWindow.__test_renderAdminArtists(main);
    ctx.appWindow.scrollTo.mockClear();

    mockOnce({ ok: true });            // approve POST
    mockOnce({ total: 0, items: [] }); // in-place reload GET
    Array.from(main.querySelectorAll("button")).find(b => b.textContent === "Approve").click();
    await new Promise(r => setTimeout(r, 20));

    // restoreScroll() runs on the preserveScroll reload path.
    expect(ctx.appWindow.scrollTo).toHaveBeenCalled();
  });

  test("artist without suggestion shows a Look up button", async () => {
    mockOnce({
      total: 1,
      items: [
        {
          artist_id: "ART1", name: "Jay", alt_name: null, preferred_source: null,
          am_url: "x", am_discovery_url: "#/artist/ART1", suggestion_status: null,
          suggested_mbid: null, suggested_name: null, score: null, mb_url: null, candidates: [],
        },
      ],
    });
    await ctx.appWindow.__test_renderAdminArtists(main);
    const lookup = Array.from(main.querySelectorAll("button")).find(b => b.textContent.includes("Look up"));
    expect(lookup).toBeTruthy();
  });

  // --- Releases tab --------------------------------------------------------
  test("renders a release card with cover, Harmony link, and Hide button", async () => {
    mockOnce({
      total: 1,
      items: [
        {
          store_adam_id: "A1", title: "Greatest Works", artist_name: "Jay Chou",
          release_date: "2020-01-01", release_type: "Album", preferred_source: "tw",
          artist_musicbrainz_id: "artist-mbid", upc: "111", artwork_url: "http://img/x.jpg",
          storefronts: ["tw"],
        },
      ],
    });
    await ctx.appWindow.__test_renderAdminReleases(main);

    expect(main.textContent).toContain("Greatest Works");
    const harmony = Array.from(main.querySelectorAll("a")).find(a => a.href.includes("harmony.pulsewidth.org.uk"));
    expect(harmony).toBeTruthy();
    expect(harmony.href).toContain(encodeURIComponent("https://music.apple.com/tw/album/A1"));
    const hide = Array.from(main.querySelectorAll("button")).find(b => b.textContent === "Hide");
    expect(hide).toBeTruthy();
  });

  test("release card artist name navigates to the in-app artist page", async () => {
    mockOnce({
      total: 1,
      items: [
        {
          store_adam_id: "A1", title: "Album", artist_name: "Jay Chou", artist: "Jay Chou",
          artist_id: "ART1", release_date: "2020-01-01", release_type: "Album",
          preferred_source: "tw", artist_musicbrainz_id: null, upc: "1",
          artwork_url: null, storefronts: ["tw"],
        },
      ],
    });
    await ctx.appWindow.__test_renderAdminReleases(main);

    const artist = main.querySelector(".admin-release-artist");
    expect(artist).toBeTruthy();
    expect(artist.textContent).toBe("Jay Chou");
    ctx.appWindow.location.hash = "";
    artist.click();
    expect(ctx.appWindow.location.hash).toBe("#/artist/ART1");
  });

  test("release card links each credited artist when multiple are present", async () => {
    mockOnce({
      total: 1,
      items: [
        {
          store_adam_id: "A1", title: "Album", artist_name: "Jay Chou", artist: "Jay Chou",
          artist_id: "ART1",
          artists_json: [
            { id: "ART1", name: "Jay Chou" },
            { id: "ART2", name: "Lang Lang" },
          ],
          release_date: "2020-01-01", release_type: "Album", preferred_source: "tw",
          artist_musicbrainz_id: null, upc: "1", artwork_url: null, storefronts: ["tw"],
        },
      ],
    });
    await ctx.appWindow.__test_renderAdminReleases(main);

    const links = main.querySelectorAll(".admin-release-artist .artist-link");
    expect(links.length).toBe(2);
    ctx.appWindow.location.hash = "";
    links[1].click();
    expect(ctx.appWindow.location.hash).toBe("#/artist/ART2");
  });

  test("Hide posts to the hide endpoint", async () => {
    mockOnce({
      total: 1,
      items: [
        {
          store_adam_id: "A1", title: "Album", artist_name: "Jay", release_date: "2020-01-01",
          release_type: "Album", preferred_source: "tw", artist_musicbrainz_id: null, upc: "111",
          artwork_url: null, storefronts: ["tw"],
        },
      ],
    });
    await ctx.appWindow.__test_renderAdminReleases(main);

    mockOnce({ ok: true });            // hide POST
    mockOnce({ total: 0, items: [] }); // re-render GET
    const hide = Array.from(main.querySelectorAll("button")).find(b => b.textContent === "Hide");
    hide.click();
    await new Promise(r => setTimeout(r, 0));

    const hideCall = ctx.appWindow.fetch.mock.calls.find(c => String(c[0]).includes("/A1/hide"));
    expect(hideCall).toBeTruthy();
    expect(hideCall[1].method).toBe("POST");
  });

  test("release card shows a track-count chip", async () => {
    mockOnce({
      total: 1,
      items: [
        {
          store_adam_id: "A1", title: "Album", artist_name: "Jay", release_date: "2020-01-01",
          release_type: "Album", preferred_source: "tw", artist_musicbrainz_id: null, upc: "1",
          artwork_url: null, storefronts: ["tw"], track_count: 12,
        },
      ],
    });
    await ctx.appWindow.__test_renderAdminReleases(main);
    const chip = main.querySelector(".track-count-chip");
    expect(chip).toBeTruthy();
    expect(chip.textContent).toBe("12");
  });

  test("track-count chip splits songs and music videos", async () => {
    mockOnce({
      total: 1,
      items: [
        {
          store_adam_id: "A1", title: "Album", artist_name: "Jay", release_date: "2020-01-01",
          release_type: "Album", preferred_source: "tw", artist_musicbrainz_id: null, upc: "1",
          artwork_url: null, storefronts: ["tw"], track_count: 12, music_video_count: 2,
        },
      ],
    });
    await ctx.appWindow.__test_renderAdminReleases(main);
    expect(main.querySelector(".track-count-chip").textContent).toBe("10+2");
  });

  test("release grid reuses .album-grid for size parity with other pages", async () => {
    mockOnce({
      total: 1,
      items: [
        {
          store_adam_id: "A1", title: "Album", artist_name: "Jay", release_date: "2020-01-01",
          release_type: "Album", preferred_source: "tw", artist_musicbrainz_id: null, upc: "1",
          artwork_url: null, storefronts: ["tw"], track_count: 5,
        },
      ],
    });
    await ctx.appWindow.__test_renderAdminReleases(main);
    expect(main.querySelector(".album-grid.admin-release-grid")).toBeTruthy();
  });

  test("empty releases list shows the nothing-pending message", async () => {
    mockOnce({ total: 0, items: [] });
    await ctx.appWindow.__test_renderAdminReleases(main);
    expect(main.textContent).toContain("No releases pending");
  });

  test("release count is shown above the grid", async () => {
    mockOnce({
      total: 2,
      items: [
        { store_adam_id: "A1", title: "One", artist_name: "Jay", release_date: "2020-01-01", release_type: "Album", preferred_source: "tw", artist_musicbrainz_id: null, upc: "1", artwork_url: null, storefronts: ["tw"] },
        { store_adam_id: "A2", title: "Two", artist_name: "Jay", release_date: "2021-01-01", release_type: "EP", preferred_source: "tw", artist_musicbrainz_id: null, upc: "2", artwork_url: null, storefronts: ["tw"] },
      ],
    });
    await ctx.appWindow.__test_renderAdminReleases(main);
    expect(main.textContent).toContain("2 releases missing from MusicBrainz");
  });

  test("group-by-artist renders a group header with the artist name", async () => {
    ctx.appWindow.__test_state.adminGroupByArtist = true;
    mockOnce({
      total: 1,
      items: [
        { store_adam_id: "A1", title: "One", artist_name: "Jay Chou", release_date: "2020-01-01", release_type: "Album", preferred_source: "tw", artist_musicbrainz_id: "m", upc: "1", artwork_url: null, storefronts: ["tw"] },
      ],
    });
    await ctx.appWindow.__test_renderAdminReleases(main);
    expect(main.querySelector(".admin-group-header")).toBeTruthy();
    expect(main.querySelector(".admin-group-name").textContent).toBe("Jay Chou");
    ctx.appWindow.__test_state.adminGroupByArtist = false;
  });

  test("group-by-artist header links to the AM Discovery artist page", async () => {
    ctx.appWindow.__test_state.adminGroupByArtist = true;
    mockOnce({
      total: 1,
      items: [
        { store_adam_id: "A1", artist_id: "artist-1", title: "One", artist_name: "Jay Chou", release_date: "2020-01-01", release_type: "Album", preferred_source: "tw", artist_musicbrainz_id: "m", upc: "1", artwork_url: null, storefronts: ["tw"] },
      ],
    });
    await ctx.appWindow.__test_renderAdminReleases(main);
    const header = main.querySelector(".admin-group-header");
    const discLink = Array.from(header.querySelectorAll("a.admin-link")).find(a => a.getAttribute("href") === "#/artist/artist-1");
    expect(discLink).toBeTruthy();
    expect(discLink.textContent).toContain("AM Discovery");
    ctx.appWindow.__test_state.adminGroupByArtist = false;
  });

  // --- Default tab ---------------------------------------------------------
  test("Admin page opens on the Releases tab by default", async () => {
    ctx.appWindow.__test_state.adminTab = "releases";
    mockOnce({ total: 0, items: [] }); // releases fetch for the default tab
    await ctx.appWindow.__test_renderAdmin(main, null);
    const tabs = Array.from(main.querySelectorAll(".admin-tab"));
    expect(tabs[0].textContent).toBe("Releases");
    const active = main.querySelector(".admin-tab.active");
    expect(active.textContent).toBe("Releases");
  });

  // --- Country filter ------------------------------------------------------
  test("country filter bar renders a pill per configured storefront", async () => {
    mockOnce({ total: 0, items: [] });
    await ctx.appWindow.__test_renderAdminReleases(main);
    const labels = Array.from(main.querySelectorAll(".sf-filter-btn")).map(b => b.textContent);
    expect(labels).toEqual(["All", "TW", "HK"]);
  });

  test("selecting a country filters releases by preferred source", async () => {
    // Filtering happens server-side now — the mocked response already reflects
    // what the server would return for country=hk.
    ctx.appWindow.__test_state.adminReleaseCountry = "hk";
    mockOnce({
      total: 1,
      items: [
        { store_adam_id: "A2", title: "HK Two", artist_name: "Eason", release_date: "2021-01-01", release_type: "Album", preferred_source: "hk", artist_musicbrainz_id: null, upc: "2", artwork_url: null, storefronts: ["hk"] },
      ],
    });
    await ctx.appWindow.__test_renderAdminReleases(main);
    expect(main.textContent).toContain("HK Two");
    expect(main.textContent).not.toContain("TW One");
    expect(main.textContent).toContain("1 release missing from MusicBrainz");

    const call = ctx.appWindow.fetch.mock.calls[ctx.appWindow.fetch.mock.calls.length - 1];
    expect(String(call[0])).toContain("country=hk");
    ctx.appWindow.__test_state.adminReleaseCountry = "";
  });

  // --- Alpha index (group by artist) ---------------------------------------
  test("group-by-artist shows an A–Z index for multiple artists", async () => {
    ctx.appWindow.__test_state.adminGroupByArtist = true;
    mockOnce({
      total: 2,
      items: [
        { store_adam_id: "A1", title: "One", artist_name: "Jay Chou", release_date: "2020-01-01", release_type: "Album", preferred_source: "tw", artist_musicbrainz_id: null, upc: "1", artwork_url: null, storefronts: ["tw"] },
        { store_adam_id: "A2", title: "Two", artist_name: "Eason Chan", release_date: "2021-01-01", release_type: "Album", preferred_source: "tw", artist_musicbrainz_id: null, upc: "2", artwork_url: null, storefronts: ["tw"] },
      ],
    });
    await ctx.appWindow.__test_renderAdminReleases(main);
    const idx = main.querySelector(".alpha-index");
    expect(idx).toBeTruthy();
    // Letters E and J have groups; they should be clickable.
    const active = Array.from(idx.querySelectorAll(".alpha-index-btn.has-artists")).map(b => b.textContent).sort();
    expect(active).toEqual(["E", "J"]);
    ctx.appWindow.__test_state.adminGroupByArtist = false;
  });

  test("group-by-artist A–Z index jumps to the page holding that letter, not just scrolls the current page", async () => {
    ctx.appWindow.__test_state.adminGroupByArtist = true;
    // 40 Eason releases + 45 Jay releases (85 total) — with a 48-per-page cap,
    // grouping keeps whole artists together, so Eason fills page 1 alone and
    // Jay lands entirely on page 2.
    const items = [
      ...Array.from({ length: 40 }, (_, i) => ({
        store_adam_id: `E${i}`, artist_id: "eason", title: `Eason Album ${i}`, artist_name: "Eason Chan",
        release_date: "2020-01-01", release_type: "Album", preferred_source: "tw",
        artist_musicbrainz_id: null, upc: `e${i}`, artwork_url: null, storefronts: ["tw"],
      })),
      ...Array.from({ length: 45 }, (_, i) => ({
        store_adam_id: `J${i}`, artist_id: "jay", title: `Jay Album ${i}`, artist_name: "Jay Chou",
        release_date: "2020-01-01", release_type: "Album", preferred_source: "tw",
        artist_musicbrainz_id: null, upc: `j${i}`, artwork_url: null, storefronts: ["tw"],
      })),
    ];
    // Grouped mode fetches the full filtered set (looping the paginated
    // endpoint) on every render, so reuse the same response for repeat calls.
    ctx.appWindow.fetch.mockImplementation((url) => {
      if (String(url).startsWith("/api/admin/releases")) {
        return Promise.resolve({ ok: true, json: () => Promise.resolve({ items, total: items.length }) });
      }
      return Promise.resolve({ ok: true, json: () => Promise.resolve({}) });
    });

    await ctx.appWindow.__test_renderAdminReleases(main);
    expect(main.querySelector(".admin-group-name").textContent).toBe("Eason Chan");
    expect(main.textContent).not.toContain("Jay Chou");

    const jBtn = Array.from(main.querySelectorAll(".alpha-index-btn")).find(b => b.textContent === "J");
    expect(jBtn.classList.contains("has-artists")).toBe(true);
    jBtn.click();
    await new Promise(r => setTimeout(r, 100));

    expect(main.querySelector(".admin-group-name").textContent).toBe("Jay Chou");
    expect(main.textContent).not.toContain("Eason Chan");

    ctx.appWindow.__test_state.adminGroupByArtist = false;
    ctx.appWindow.fetch.mockImplementation(() =>
      Promise.resolve({ ok: true, json: () => Promise.resolve({ items: [], total: 0 }) })
    );
  });

  // --- Pagination ------------------------------------------------------------
  test("no pagination controls when everything fits on one page", async () => {
    mockOnce({
      total: 1,
      items: [
        { store_adam_id: "A1", title: "One", artist_name: "Jay", release_date: "2020-01-01", release_type: "Album", preferred_source: "tw", artist_musicbrainz_id: null, upc: "1", artwork_url: null, storefronts: ["tw"] },
      ],
    });
    await ctx.appWindow.__test_renderAdminReleases(main);
    expect(main.querySelector(".pagination")).toBeFalsy();
  });

  test("pagination renders when total exceeds one page and requests the right page/per_page", async () => {
    mockOnce({
      total: 100,
      items: [
        { store_adam_id: "A1", title: "One", artist_name: "Jay", release_date: "2020-01-01", release_type: "Album", preferred_source: "tw", artist_musicbrainz_id: null, upc: "1", artwork_url: null, storefronts: ["tw"] },
      ],
    });
    await ctx.appWindow.__test_renderAdminReleases(main);
    const pagination = main.querySelector(".pagination");
    expect(pagination).toBeTruthy();
    expect(pagination.textContent).toContain("Page 1 of 3");

    const call = ctx.appWindow.fetch.mock.calls[ctx.appWindow.fetch.mock.calls.length - 1];
    expect(String(call[0])).toContain("page=1");
    expect(String(call[0])).toContain("per_page=48");
  });

  test("clicking Next requests the next page and remembers it in state", async () => {
    mockOnce({
      total: 100,
      items: [
        { store_adam_id: "A1", title: "One", artist_name: "Jay", release_date: "2020-01-01", release_type: "Album", preferred_source: "tw", artist_musicbrainz_id: null, upc: "1", artwork_url: null, storefronts: ["tw"] },
      ],
    });
    await ctx.appWindow.__test_renderAdminReleases(main);

    mockOnce({
      total: 100,
      items: [
        { store_adam_id: "A2", title: "Two", artist_name: "Jay", release_date: "2020-01-01", release_type: "Album", preferred_source: "tw", artist_musicbrainz_id: null, upc: "2", artwork_url: null, storefronts: ["tw"] },
      ],
    });
    const nextBtn = Array.from(main.querySelectorAll(".page-btn")).find(b => b.textContent.includes("Next"));
    nextBtn.click();
    await new Promise(r => setTimeout(r, 0));

    expect(main.textContent).toContain("Two");
    expect(ctx.appWindow.__test_state.adminReleasePage).toBe(2);
    const call = ctx.appWindow.fetch.mock.calls[ctx.appWindow.fetch.mock.calls.length - 1];
    expect(String(call[0])).toContain("page=2");
  });

  test("changing sort resets back to page 1", async () => {
    ctx.appWindow.__test_state.adminReleasePage = 3;
    mockOnce({
      total: 100,
      items: [
        { store_adam_id: "A1", title: "One", artist_name: "Jay", release_date: "2020-01-01", release_type: "Album", preferred_source: "tw", artist_musicbrainz_id: null, upc: "1", artwork_url: null, storefronts: ["tw"] },
      ],
    });
    await ctx.appWindow.__test_renderAdminReleases(main);

    mockOnce({ total: 0, items: [] });
    const artistSortBtn = Array.from(main.querySelectorAll(".admin-pill")).find(b => b.textContent === "Artist");
    artistSortBtn.click();
    await new Promise(r => setTimeout(r, 0));

    expect(ctx.appWindow.__test_state.adminReleasePage).toBe(1);
    const call = ctx.appWindow.fetch.mock.calls[ctx.appWindow.fetch.mock.calls.length - 1];
    expect(String(call[0])).toContain("page=1");
    expect(String(call[0])).toContain("sort=artist");
  });

  test("empty country-filtered page shows a country-specific message", async () => {
    ctx.appWindow.__test_state.adminReleaseCountry = "hk";
    mockOnce({ total: 0, items: [] });
    await ctx.appWindow.__test_renderAdminReleases(main);
    expect(main.textContent).toContain("No releases pending for HK");
    ctx.appWindow.__test_state.adminReleaseCountry = "";
  });

  // --- mb_scan_enabled feature flag ------------------------------------------
  describe("mb_scan_enabled feature flag", () => {
    afterEach(() => {
      ctx.appWindow.__test_state.mbScanEnabled = true;
      ctx.appWindow.location.hash = "";
    });

    test("renderAdmin redirects to home and skips rendering when disabled", async () => {
      ctx.appWindow.__test_state.mbScanEnabled = false;
      ctx.appWindow.location.hash = "#/admin";
      await ctx.appWindow.__test_renderAdmin(main, null);
      expect(ctx.appWindow.location.hash).toBe("#/");
      expect(main.querySelector(".admin-tabs")).toBeFalsy();
      expect(ctx.appWindow.fetch).not.toHaveBeenCalled();
    });

    test("renderAdmin renders normally when enabled", async () => {
      ctx.appWindow.__test_state.mbScanEnabled = true;
      mockOnce({ total: 0, items: [] });
      await ctx.appWindow.__test_renderAdmin(main, null);
      expect(main.querySelector(".admin-tabs")).toBeTruthy();
    });

    test("applyMbScanFeatureFlag hides the nav-admin link when disabled", async () => {
      mockOnce({ mb_scan_enabled: false });
      await ctx.appWindow.__test_applyMbScanFeatureFlag();
      expect(ctx.appWindow.__test_state.mbScanEnabled).toBe(false);
      expect(ctx.appWindow.__test_dollar("nav-admin").style.display).toBe("none");
    });

    test("applyMbScanFeatureFlag shows the nav-admin link when enabled", async () => {
      ctx.appWindow.__test_dollar("nav-admin").style.display = "none";
      mockOnce({ mb_scan_enabled: true });
      await ctx.appWindow.__test_applyMbScanFeatureFlag();
      expect(ctx.appWindow.__test_state.mbScanEnabled).toBe(true);
      expect(ctx.appWindow.__test_dollar("nav-admin").style.display).toBe("");
    });
  });
});
