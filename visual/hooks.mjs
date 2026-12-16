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
export async function beforeScene({ context, scene }) {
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
  await context.addInitScript(() => {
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

  // A chart once came out in a shot laid out for a near-zero width (no bars, no labels, the legend stacked at the
  // left edge) although its canvas was wide. The cause is unknown, and a layout like that holds still, so the
  // steadiness checks accept it. Make every chart lay out again: narrow the viewport by 1 px and restore it, giving
  // the charts' ResizeObserver a frame to call resize() after each change.
  const viewport = page.viewportSize();
  const nextFrames = () =>
    page.evaluate(() => new Promise((resolve) => requestAnimationFrame(() => requestAnimationFrame(resolve))));
  try {
    await page.setViewportSize({ width: viewport.width - 1, height: viewport.height });
    await nextFrames();
  } finally {
    await page.setViewportSize(viewport);
  }
  await nextFrames();

  // The charts are ECharts canvases, animated by the library itself: their drawing is invisible to the box check
  // above. Wait until every canvas has held the same pixels for 1.5 s.
  await page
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
}
