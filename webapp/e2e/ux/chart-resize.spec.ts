import { expect, test, type Page } from "@playwright/test";
import { DEMO_URL, SLACK, waitForApp, type PageSpec } from "./support";

// A chart that is initialised wide and then narrowed. `overflow.spec.ts` opens
// each route at 390px, where every canvas is born at its final width, so it
// cannot see a grid track whose min size is the canvas: the track refuses to
// shrink, the container keeps its old width, the ResizeObserver never fires,
// and the page scrolls sideways. This suite loads wide first and narrows after.

const ROUTES: readonly (PageSpec & { minCharts: number })[] = [
  {
    path: "/insights",
    name: "insights",
    marker: "gpt-5.5",
    inChartText: true,
    minCharts: 6,
  },
  { path: "/provider/ollama", name: "ollama", marker: "Ollama", minCharts: 2 },
];

/**
 * The EChart root is the canvas's grandparent (ECharts wraps the canvas in a
 * div of its own). Not every chart carries a role, so find them by canvas.
 */
const CANVASES = "canvas";

const HEIGHT = 900;

async function chartWidths(page: Page): Promise<number[]> {
  return page
    .locator(CANVASES)
    .evaluateAll((els) =>
      els.map((el) =>
        Math.round(
          (el.parentElement?.parentElement ?? el).getBoundingClientRect().width,
        ),
      ),
    );
}

for (const route of ROUTES) {
  test(`charts shrink when ${route.name} is narrowed from 820px to 500px`, async ({
    page,
  }) => {
    await page.setViewportSize({ width: 820, height: HEIGHT });
    await page.goto(`${DEMO_URL}${route.path}`);
    await waitForApp(page, route);

    const before = await chartWidths(page);
    expect(
      before.length,
      "the page draws too few charts to mean anything",
    ).toBeGreaterThanOrEqual(route.minCharts);

    await page.setViewportSize({ width: 500, height: HEIGHT });
    await expect
      .poll(async () => (await chartWidths(page)).every((w) => w < 500), {
        message: "a chart is still as wide as the narrowed viewport",
      })
      .toBe(true);

    const after = await chartWidths(page);
    expect(after).toHaveLength(before.length);
    after.forEach((w, i) =>
      expect(w, `chart ${i} did not narrow`).toBeLessThan(before[i]),
    );
    const scroll = await page.evaluate(() => ({
      scrollWidth: document.documentElement.scrollWidth,
      innerWidth: window.innerWidth,
    }));
    expect(scroll.scrollWidth, "the page scrolls sideways").toBeLessThanOrEqual(
      scroll.innerWidth + SLACK,
    );
  });

  // The visual check relayouts with a one-pixel nudge, so every chart has to
  // follow even that.
  for (const width of [390, 820]) {
    test(`a 1px narrower viewport narrows every chart on ${route.name} at ${width}px`, async ({
      page,
    }) => {
      await page.setViewportSize({ width, height: HEIGHT });
      await page.goto(`${DEMO_URL}${route.path}`);
      await waitForApp(page, route);

      const before = await chartWidths(page);
      expect(before.length).toBeGreaterThanOrEqual(route.minCharts);

      await page.setViewportSize({ width: width - 1, height: HEIGHT });
      await expect
        .poll(async () =>
          (await chartWidths(page)).every((w, i) => w < before[i]),
        )
        .toBe(true);
    });
  }
}
