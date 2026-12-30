// App hooks for visual-kit (CONTRACT.md "visual/scenes.json"). They run inside the visual-kit image and reach the
// demo over HTTP only. Runway has no login, and its theme follows the browser's colour scheme, so all that is
// left from the capture script this replaced is the readiness logic: wait for the skeletons, dismiss the setup
// banners a demo always shows, and let the charts finish drawing.

// A scene's click steps leave the clicked control (a tab, say) focused, and the app's focus ring is painted on it. A
// user's mouse click does not show that ring, so drop focus again after every click. Added to the context, so it
// also covers the loop recording, whose steps run after settle().
//
// The charts are ECharts canvases: a legend or axis is laid out from text widths measured the moment the chart
// first renders. If the web font (Inter, JetBrains Mono) is still loading then, the widths are the fallback
// font's, the layout is never redone, and the shot differs from run to run. The charts render when the first
// API answers, so hold every fetch until the fonts are in.
//
// A full-page screenshot makes Chromium lay the page out in a viewport about 1 px wide for a moment, after settle()
// has checked the charts. Every chart followed (its ResizeObserver calls resize()), and when the capture came before
// it had recovered, the shot showed it squeezed into a sliver at the left edge (#1566, and `provider-ollama` on
// #1774). No real window is that narrow, so observer callbacks are skipped while it lasts: they run again when
// the viewport is back, and a chart that never shrank has nothing to recover from.
export async function beforeScene({ context, scene }) {
  if (scene.name === "settings-system-load-error") {
    await context.route("**/api/v1/system/app-config", (route) =>
      route.fulfill({ status: 500, json: { detail: "Database is locked" } }),
    );
  }
  if (scene.name === "history-paged") {
    // The demo never fills a second page of quota windows, so report more than one to draw the pager.
    await context.route("**/api/v1/usage/history/windows*", async (route) => {
      const response = await route.fetch();
      const data = await response.json();
      await route.fulfill({ response, json: { ...data, total: 120 } });
    });
  }
  if (scene.name === "fleet-unassigned-usage") {
    // Pending events in the demo database would show up on other pages too (data health, credentials), so only this
    // scene gets them: one row with a provider to assign, one from a Hermes upstream nobody can set up.
    const group = (provider_id, session_id, event_ids, model) => ({
      provider_id,
      sidecar_id: "demo-mbp",
      session_id,
      event_ids,
      event_count: event_ids.length,
      first_ts: "2026-10-15T08:10:00Z",
      last_ts: "2026-10-15T09:25:00Z",
      model_ids: [model],
    });
    await context.route("**/api/v1/fleet/events/pending/sessions*", (route) =>
      route.fulfill({
        json: {
          items: [
            group("anthropic", "demo-session-a1", [1, 2, 3], "claude-sonnet-4-5"),
            group("hermes", "demo-session-h1", [4, 5], "hermes-4-405b"),
          ],
          total_events: 5,
          matching_events: 5,
          total_groups: 2,
          sidecars: ["demo-mbp"],
          providers: ["anthropic", "hermes"],
          offset: 0,
          limit: 100,
        },
      }),
    );
  }
  if (scene.name === "fleet-safari-access" || scene.name === "fleet-safari-access-stale") {
    await context.route("**/api/v1/fleet/sidecars", async (route) => {
      const response = await route.fetch();
      const data = await response.json();
      const mac = data.sidecars.find((sidecar) => sidecar.os_platform?.startsWith("Darwin/"));
      mac.safari_access = {
        state: "full_disk_access_missing",
        checked_at: scene.name === "fleet-safari-access-stale"
          ? "2026-10-15T08:00:00Z"
          : "2026-10-15T10:00:00Z",
      };
      await route.fulfill({ response, json: data });
    });
  }
  if (scene.name === "dashboard-used-up") {
    // OpenCode's monthly limit covers the whole account, so it is blocked. Antigravity's Frontier pool is used up
    // too, but its Gemini pool is not: it has to stay a card. Six windows also fill its row of mini bars.
    const pool = (service_name, variant, window_type, pct_used, reset_at) => ({
      provider_id: "antigravity",
      account_id: "dev@example.com",
      account_label: "dev@example.com",
      service_name, variant, window_type, pct_used, reset_at,
      model_id: "",
      quota_pool_id: variant,
      unit_type: "percent",
      tier: "pro",
      updated_at: "2026-10-15T10:00:00Z",
    });
    const antigravity = [
      pool("Frontier", "frontier", "weekly", 100, "2026-10-16T03:11:00Z"),
      pool("Gemini", "gemini", "weekly", 64, "2026-10-18T08:00:00Z"),
      pool("Frontier", "frontier", "session", 42, "2026-10-15T12:15:00Z"),
      pool("Gemini", "gemini", "session", 35, "2026-10-15T12:15:00Z"),
      pool("Argon", "argon", "weekly", 28, "2026-10-18T08:00:00Z"),
      pool("Argon", "argon", "session", 12, "2026-10-15T12:15:00Z"),
    ];
    await context.route("**/api/v1/usage/fleet", async (route) => {
      const response = await route.fetch();
      const data = await response.json();
      const monthly = data.fleet.find((entry) => entry.provider_id === "opencode").critical_gauge;
      Object.assign(monthly, { used_value: monthly.limit_value, pct_used: 100, health: "critical" });
      data.fleet.push({
        provider_id: "antigravity",
        account_id: "dev@example.com",
        critical_gauge: antigravity[0],
        secondary_limits: antigravity.slice(1),
      });
      await route.fulfill({ response, json: data });
    });
    await context.route("**/api/v1/usage/forecast*", async (route) => {
      const response = await route.fetch();
      const data = await response.json();
      const monthly = data.forecasts.find((f) => f.provider_id === "opencode" && f.window_type === "monthly");
      Object.assign(monthly, { status: "exhausted", now_pct: 100, projected_pct: 100 });
      const landing = [100, 97, 68, 52, 41, 19];
      antigravity.forEach((card, i) => {
        data.forecasts.push({
          provider_id: card.provider_id,
          account_id: card.account_id,
          window_type: card.window_type,
          variant: card.variant,
          model_id: "",
          status: i === 0 ? "exhausted" : landing[i] >= 80 ? "warn" : "ok",
          now_pct: card.pct_used,
          projected_pct: landing[i],
          reset_at: card.reset_at,
          glide_pct: card.window_type === "weekly" ? 58 : 55,
        });
      });
      await route.fulfill({ response, json: data });
    });
  }
  await context.addInitScript(() => {
    const MIN_REAL_VIEWPORT = 200;
    const RealResizeObserver = window.ResizeObserver;
    window.ResizeObserver = class extends RealResizeObserver {
      constructor(callback) {
        super((entries, observer) => {
          if (window.innerWidth >= MIN_REAL_VIEWPORT) callback.call(observer, entries, observer);
        });
      }
    };

    document.addEventListener(
      "click",
      () => requestAnimationFrame(() => document.activeElement?.blur?.()),
      true,
    );

    const sample = "AaBb0123456789 .,:%$~+-\u00b7";
    const faces = ['16px "Inter Variable"', '16px "JetBrains Mono Variable"'];
    const fontsLoaded = () =>
      Promise.all(faces.map((face) => document.fonts.load(face, sample))).then(
        () => document.fonts.ready,
      );
    const realFetch = window.fetch.bind(window);
    // settle() reads the count of requests still out, so it can tell when every query has answered.
    window.__visualInflight = 0;
    window.fetch = async (...args) => {
      window.__visualInflight += 1;
      try {
        await fontsLoaded();
        return await realFetch(...args);
      } finally {
        window.__visualInflight -= 1;
      }
    };
  });
}

export async function settle({ page, scene }) {
  // Skeletons (and the chart placeholders) shimmer until their query resolves. A busy host can leave them up
  // past network idle, so wait them out instead of shooting a half-loaded page.
  await page
    .waitForFunction(() => !document.querySelector(".animate-shimmer"), null, {
      timeout: 60_000,
      polling: 250,
    })
    .catch(() => {
      throw new Error(`${scene.name}: skeletons still shimmering after 60s`);
    });

  // Home banners nag about setup (no alert webhook in a demo): dismiss them the way a user would, so they do not
  // sit on top of every capture. A banner appears only once the query behind it answers, and no skeleton waits
  // for those queries, so dismiss once the page has no request left out -- and look again after the page has
  // settled, in case one answered late: a banner that shows up after the dismiss pass would otherwise land in
  // the shot on some runs and not on others.
  const dismiss = page.getByRole("button", { name: /dismiss/i });
  for (let pass = 0; ; pass++) {
    await page
      .waitForFunction(
        () =>
          new Promise((resolve) => {
            // Idle for 500 ms in a row, not just at one instant: a query's answer can start the next request.
            const start = performance.now();
            const tick = () => {
              if (window.__visualInflight > 0) return resolve(false);
              if (performance.now() - start >= 500) return resolve(true);
              setTimeout(tick, 50);
            };
            tick();
          }),
        null,
        { timeout: 30_000, polling: 100 },
      )
      .catch(() => {
        throw new Error(`${scene.name}: API requests still in flight after 30s`);
      });
    for (const close of await dismiss.all()) {
      // A dismiss button that is disabled (its request still pending) would only sit out the action timeout.
      if (await close.isEnabled().catch(() => false)) await close.click().catch(() => {});
    }
    await page.evaluate(() => document.fonts.ready);

    // Charts below the fold start drawing only once they are scrolled into view, and a full-page shot would catch
    // them mid-animation (or not drawn at all). Scroll the whole page once, then back to the top, so they have
    // all started before the page is judged steady.
    await page.evaluate(async () => {
      const step = Math.max(window.innerHeight / 2, 200);
      for (let y = 0; y < document.documentElement.scrollHeight; y += step) {
        window.scrollTo(0, y);
        await new Promise((resolve) => setTimeout(resolve, 200));
      }
      window.scrollTo(0, 0);
    });

    // Chart entrance animations are JS-driven, so reduced motion does not stop them, and a dismissed banner moves
    // the page: wait until every element has held its box for 1.5 s.
    await page
      .evaluate(async () => {
        const boxes = () =>
          [...document.querySelectorAll("body *")]
            .map((e) => {
              const r = e.getBoundingClientRect();
              return [r.x, r.y, r.width, r.height].map((n) => n.toFixed(2)).join(",");
            })
            .join("|");
        let last = boxes();
        let steady = 0;
        for (let i = 0; i < 80; i++) {
          await new Promise((resolve) => setTimeout(resolve, 250));
          const now = boxes();
          steady = now === last ? steady + 1 : 0;
          if (steady >= 6) return;
          last = now;
        }
        throw new Error("the page keeps moving");
      })
      .catch((err) => {
        throw new Error(`${scene.name}: ${err.message.split("\n")[0]}`);
      });

    if ((await dismiss.count()) === 0) break;
    if (pass >= 2) {
      // Either a banner keeps appearing after it was dismissed, or one would not close (its button disabled, or
      // the click failed).
      throw new Error(`${scene.name}: a dismiss button is still present after 3 passes`);
    }
  }

  // A chart that is laid out for a near-zero width although its canvas is wide holds still, so the steadiness checks
  // accept it. The known way to get there is the screenshot itself, and beforeScene() stops that one; this covers a
  // chart that is already broken before the shot. Make every chart lay out again: narrow the viewport by 1 px and
  // restore it, giving the charts' ResizeObserver a frame to call resize() after each change. Then inspect every wide
  // chart canvas: if no drawn pixel appears past the leftmost 25% of its width, relayout again (up to 3 retries) and
  // fail loudly naming the scene if it is still degenerate.
  const viewport = page.viewportSize();
  const nextFrames = () =>
    page.evaluate(() => new Promise((resolve) => requestAnimationFrame(() => requestAnimationFrame(resolve))));
  const relayout = async () => {
    try {
      await page.setViewportSize({ width: viewport.width - 1, height: viewport.height });
      await nextFrames();
    } finally {
      await page.setViewportSize(viewport);
    }
    await nextFrames();
  };

  // The charts are ECharts canvases, animated by the library itself: their drawing is invisible to the box check
  // above. Wait until every canvas has held the same pixels for 1.5 s.
  const waitForCanvasesSteady = () =>
    page
      .evaluate(async () => {
        const pixels = () =>
          [...document.querySelectorAll("canvas")]
            .map((c) => {
              const data = c.toDataURL();
              let hash = 5381;
              for (let i = 0; i < data.length; i += 7) hash = ((hash << 5) + hash + data.charCodeAt(i)) | 0;
              return `${c.width}x${c.height}:${data.length}:${hash}`;
            })
            .join("|");
        let last = pixels();
        let steady = 0;
        for (let i = 0; i < 80; i++) {
          await new Promise((resolve) => setTimeout(resolve, 250));
          const now = pixels();
          steady = now === last ? steady + 1 : 0;
          if (steady >= 6) return;
          last = now;
        }
        throw new Error("a chart keeps redrawing");
      })
      .catch((err) => {
        throw new Error(`${scene.name}: ${err.message.split("\n")[0]}`);
      });

  const findDegenerateCharts = () =>
    page.evaluate(() => {
      const MIN_WIDTH = 200;
      const MIN_HEIGHT = 80;
      const MIN_INK_RATIO = 0.25;
      // ECharts stacks multiple <canvas> layers (zlevel) inside one chart container when components like visualMap
      // are present: the overlay layer holds only its small legend/ramp bar even on a healthy chart. Group by chart
      // container so we judge the composite chart rather than a single overlay layer.
      const groups = new Map();
      const canvases = [...document.querySelectorAll("canvas")];
      for (let i = 0; i < canvases.length; i++) {
        const c = canvases[i];
        const rect = c.getBoundingClientRect();
        if (rect.width < MIN_WIDTH || rect.height < MIN_HEIGHT || c.width === 0 || c.height === 0) continue;
        if (getComputedStyle(c).visibility === "hidden") continue;
        const ctx = c.getContext("2d");
        if (!ctx) continue;
        const host = c.closest('[role="img"]') || c.parentElement || c;
        let group = groups.get(host);
        if (!group) {
          group = {
            label: host.getAttribute?.("aria-label") || `chart #${groups.size}`,
            width: 0,
            height: 0,
            maxInkX: -1,
          };
          groups.set(host, group);
        }
        const { width, height } = c;
        group.width = Math.max(group.width, width);
        group.height = Math.max(group.height, height);
        const data = ctx.getImageData(0, 0, width, height).data;
        // ECharts canvases are normally transparent (ink = alpha > 10). Treat a canvas as opaque only if all four
        // corners are opaque, so a single stray pixel on one corner cannot misclassify the whole canvas.
        const corners = [0, (width - 1) * 4, ((height - 1) * width) * 4, ((height - 1) * width + width - 1) * 4];
        const transparent = corners.some((idx) => data[idx + 3] <= 10);
        const bgIdx = corners[1];
        const br = data[bgIdx];
        const bg = data[bgIdx + 1];
        const bb = data[bgIdx + 2];
        const isInk = (idx) =>
          transparent
            ? data[idx + 3] > 10
            : Math.abs(data[idx] - br) > 8 ||
              Math.abs(data[idx + 1] - bg) > 8 ||
              Math.abs(data[idx + 2] - bb) > 8;
        let layerMaxInkX = -1;
        for (let x = width - 1; x >= 0 && layerMaxInkX === -1; x--) {
          for (let y = 0; y < height; y++) {
            if (isInk((y * width + x) * 4)) {
              layerMaxInkX = x;
              break;
            }
          }
        }
        if (layerMaxInkX > group.maxInkX) group.maxInkX = layerMaxInkX;
      }
      const bad = [];
      for (const group of groups.values()) {
        if (group.maxInkX < Math.floor(group.width * MIN_INK_RATIO)) {
          bad.push(`${group.label} (${group.width}x${group.height}, maxInkX=${group.maxInkX})`);
        }
      }
      return bad;
    });

  const MAX_RELAYOUT_RETRIES = 3;
  await relayout();
  await waitForCanvasesSteady();
  let degenerate = await findDegenerateCharts();
  for (let retry = 0; degenerate.length > 0 && retry < MAX_RELAYOUT_RETRIES; retry++) {
    await relayout();
    await waitForCanvasesSteady();
    degenerate = await findDegenerateCharts();
  }
  if (degenerate.length > 0) {
    throw new Error(
      `${scene.name}: degenerate chart canvas after ${MAX_RELAYOUT_RETRIES} relayout retries (${degenerate.join(", ")})`,
    );
  }
}
