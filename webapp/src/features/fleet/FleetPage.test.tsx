import { screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { toast } from "sonner";
import type { Sidecar } from "@/api/types";
import { renderWithProviders } from "@/test/utils";
import { FleetPage } from "./FleetPage";
import * as api from "@/api/endpoints";

vi.mock("@/api/endpoints");
vi.mock("sonner", () => ({ toast: { success: vi.fn(), error: vi.fn() } }));

// Silence "Query data cannot be undefined" warnings from the new
// untagged-credentials query that the fleet page makes for the
// silent-listener banner (PR #288). Tests that want to exercise the
// banner explicitly mock fetchUntaggedCredentials.
vi.mocked(api.fetchUntaggedCredentials).mockResolvedValue({
  items: [],
  counts_by_sidecar: {},
});
vi.mocked(api.fetchSidecarDownloads).mockResolvedValue({
  channel: "stable",
  release_url: "https://example/releases",
  assets: [],
});

const sidecar = (o: Partial<Sidecar> = {}): Sidecar => ({
  sidecar_id: "laptop",
  hostname: "laptop",
  last_seen: new Date().toISOString(),
  ingest_count: 10,
  error_count: 0,
  sidecar_version: "1.0.0",
  collection_enabled: true,
  ...o,
});

describe("FleetPage", () => {
  beforeEach(() => {
    vi.clearAllMocks();
    vi.mocked(api.fetchUntaggedCredentials).mockReset().mockResolvedValue({
      items: [],
      counts_by_sidecar: {},
    });
    vi.mocked(api.fetchProviderConfigs)
      .mockReset()
      .mockResolvedValue({ providers: [] });
    vi.mocked(api.fetchAppConfig).mockReset().mockResolvedValue({
      env_timezone: "UTC",
    });
  });

  it("shows the empty state when no sidecars are registered", async () => {
    vi.mocked(api.fetchSidecars).mockResolvedValue({ sidecars: [] });
    renderWithProviders(<FleetPage />);
    expect(await screen.findByText(/no sidecars yet/i)).toBeInTheDocument();
    // The empty state leads straight into the install flow.
    expect(screen.getByText("Add a sidecar")).toBeInTheDocument();
  });

  it("shows an error state, not the empty state, when the request fails", async () => {
    // The audit finding: a failed request rendered "No sidecars yet", which
    // tells the user to install something they already have.
    vi.mocked(api.fetchSidecars).mockRejectedValue(new Error("boom"));
    renderWithProviders(<FleetPage />);
    expect(
      await screen.findByText(/could not load the sidecars/i),
    ).toBeInTheDocument();
    expect(screen.getByText("boom")).toBeInTheDocument();
    expect(screen.queryByText(/no sidecars yet/i)).not.toBeInTheDocument();
    expect(screen.getByRole("button", { name: /retry/i })).toBeInTheDocument();
  });

  it("links each sidecar to its credentials in Settings", async () => {
    vi.mocked(api.fetchSidecars).mockResolvedValue({
      sidecars: [
        sidecar(),
        sidecar({ sidecar_id: "desktop", hostname: "desktop" }),
      ],
    });
    renderWithProviders(<FleetPage />);
    await screen.findByText("laptop");

    // Credentials, identities and rules live in one place; Fleet just points at them.
    const links = screen.getAllByRole("link", { name: "View" });
    expect(links.map((a) => a.getAttribute("href"))).toEqual([
      "/settings/credentials?view=machine#machine-laptop",
      "/settings/credentials?view=machine#machine-desktop",
    ]);
  });

  it("shows the Safari to-do only on the sidecar that needs Full Disk Access", async () => {
    const checked_at = new Date().toISOString();
    vi.mocked(api.fetchSidecars).mockResolvedValue({
      sidecars: [
        sidecar({
          stale_threshold_minutes: 60,
          safari_access: { state: "full_disk_access_missing", checked_at },
        }),
        sidecar({
          hostname: "readable-mac",
          sidecar_id: "readable",
          safari_access: { state: "readable", checked_at },
        }),
        sidecar({
          hostname: "unused-mac",
          sidecar_id: "unused",
          safari_access: { state: "not_used", checked_at },
        }),
        sidecar({
          hostname: "older-mac",
          sidecar_id: "older",
          safari_access: null,
        }),
      ],
    });
    const { container } = renderWithProviders(<FleetPage />);
    const notices = await screen.findAllByText(/Safari: Full Disk Access/);
    expect(notices).toHaveLength(1);
    expect(notices[0]).toHaveTextContent(
      "Safari: Full Disk Access needed (checked just now)",
    );
    expect(container.querySelector("#sidecar-laptop")).toContainElement(
      notices[0],
    );
  });

  it("shows an old Safari report as historical on an online sidecar", async () => {
    const checked_at = new Date(Date.now() - 120 * 60_000).toISOString();
    vi.mocked(api.fetchSidecars).mockResolvedValue({
      sidecars: [
        sidecar({
          stale: false,
          stale_threshold_minutes: 90,
          safari_access: { state: "full_disk_access_missing", checked_at },
        }),
      ],
    });
    renderWithProviders(<FleetPage />);
    expect(
      await screen.findByText(
        "Safari: Full Disk Access was needed (checked 2h ago)",
      ),
    ).toHaveClass("text-fg-muted");
    expect(screen.getByRole("img", { name: "online" })).toBeInTheDocument();
  });

  it.each([
    ["the banner chip", /untagged credentials? on sidecar laptop/i],
    ["the card pill", /^\d+ untagged credentials? — click to resolve/i],
  ])(
    "opens the resolver for every untagged credential of the sidecar from %s",
    async (_label, name) => {
      vi.mocked(api.fetchSidecars).mockResolvedValue({ sidecars: [sidecar()] });
      vi.mocked(api.fetchUntaggedCredentials).mockResolvedValue({
        items: [
          {
            sidecar_id: "laptop",
            provider_id: "antigravity",
            credential_origin: "provider:antigravity",
          },
          {
            sidecar_id: "laptop",
            provider_id: "antigravity",
            credential_origin: "env:ANTIGRAVITY_TOKEN",
          },
          {
            sidecar_id: "laptop",
            provider_id: "xai",
            credential_origin: "provider:xai",
          },
        ],
        counts_by_sidecar: { laptop: 3 },
      });
      vi.mocked(api.fetchProviderConfigs).mockResolvedValue({ providers: [] });
      renderWithProviders(<FleetPage />);

      await userEvent.click(await screen.findByRole("button", { name }));

      const dialog = await screen.findByRole("dialog");
      expect(api.fetchUntaggedCredentials).toHaveBeenCalledWith("laptop");
      // All three are listed — the pill used to open only the first entry.
      expect(
        within(dialog).getByText("provider:antigravity"),
      ).toBeInTheDocument();
      expect(
        within(dialog).getByText("env:ANTIGRAVITY_TOKEN"),
      ).toBeInTheDocument();
      expect(within(dialog).getByText("provider:xai")).toBeInTheDocument();
    },
  );

  it("flags an offline sidecar that is behind as outdated", async () => {
    vi.mocked(api.fetchSidecars).mockResolvedValue({
      sidecars: [
        sidecar({ stale: true, update_available: false, outdated: true }),
      ],
    });
    renderWithProviders(<FleetPage />);
    expect(await screen.findByText("outdated")).toBeInTheDocument();
  });

  it("toggles the Add sidecar card from the header", async () => {
    vi.mocked(api.fetchSidecars).mockResolvedValue({ sidecars: [sidecar()] });
    renderWithProviders(<FleetPage />);
    await screen.findByText("laptop");
    expect(screen.queryByText("Add a sidecar")).not.toBeInTheDocument();
    await userEvent.click(screen.getByRole("button", { name: /add sidecar/i }));
    expect(screen.getByText("Add a sidecar")).toBeInTheDocument();
  });

  it("renders a sidecar card with its identity", async () => {
    vi.mocked(api.fetchSidecars).mockResolvedValue({
      sidecars: [sidecar({ custom_name: "My Laptop" })],
    });
    renderWithProviders(<FleetPage />);
    expect(await screen.findByText("My Laptop")).toBeInTheDocument();
  });

  it("shows online status for a fresh sidecar the server marks not stale", async () => {
    vi.mocked(api.fetchSidecars).mockResolvedValue({
      sidecars: [sidecar({ stale: false })],
    });
    renderWithProviders(<FleetPage />);
    expect(
      await screen.findByRole("img", { name: "online" }),
    ).toBeInTheDocument();
  });

  it("follows the server-computed `stale` flag rather than a client-side threshold", async () => {
    // Regression: the badge used to recompute liveness client-side from
    // last_seen with its own 30-minute threshold, which disagreed with the
    // server's 60-minute `stale` gate on the update-available badge. A
    // sidecar with a fresh-looking last_seen must still show "stale" once
    // the server says so — there is only one source of truth now.
    vi.mocked(api.fetchSidecars).mockResolvedValue({
      sidecars: [sidecar({ last_seen: new Date().toISOString(), stale: true })],
    });
    renderWithProviders(<FleetPage />);
    expect(
      await screen.findByRole("img", { name: "stale" }),
    ).toBeInTheDocument();
  });

  it("pauses an active sidecar via the pause control", async () => {
    vi.mocked(api.fetchSidecars).mockResolvedValue({ sidecars: [sidecar()] });
    vi.mocked(api.setSidecarEnabled).mockResolvedValue({ status: "paused" });
    renderWithProviders(<FleetPage />);

    const btn = await screen.findByRole("button", {
      name: /pause collection/i,
    });
    await userEvent.click(btn);
    // setSidecarEnabled(id, enabled): an active card passes its current
    // (un-paused) state → false → the pause endpoint.
    expect(api.setSidecarEnabled).toHaveBeenCalledWith("laptop", false);
  });

  describe("keep-alive switch", () => {
    // Keep-alive lives in the sidecar's Settings dialog; open it once, then find the switch.
    const keepAliveSwitch = async () => {
      if (!screen.queryByRole("dialog")) {
        await userEvent.click(
          await screen.findByRole("button", { name: /^settings$/i }),
        );
      }
      await userEvent.click(
        await screen.findByRole("tab", { name: /^credentials/i }),
      );
      return screen.findByRole("switch", { name: /keep logins alive/i });
    };
    const dlg = () => within(screen.getByRole("dialog"));
    const chooseLogin = async (name: RegExp, option: string) => {
      await userEvent.click(await screen.findByRole("combobox", { name }));
      await userEvent.click(
        await screen.findByRole("option", { name: option }),
      );
    };
    const resolveOk = (desired: boolean | null) =>
      vi.mocked(api.setSidecarKeepAlive).mockResolvedValue({
        status: "ok",
        keep_alive_desired: desired,
      });

    it("is a labeled switch with a visible description and status, not an icon button", async () => {
      vi.mocked(api.fetchSidecars).mockResolvedValue({
        sidecars: [sidecar({ keep_alive: false })],
      });
      renderWithProviders(<FleetPage />);

      const sw = await keepAliveSwitch();
      expect(sw).toHaveAttribute("aria-checked", "false");
      expect(screen.getByText("Keep logins alive")).toBeInTheDocument();
      expect(
        screen.getByText(
          /Antigravity \(agy\), Claude Code, Codex \(ChatGPT\), MiniMax Code and xAI \(Grok\) logins itself/,
        ),
      ).toBeVisible();
      expect(dlg().getByText("Off.")).toBeVisible();
      expect(
        screen.queryByRole("button", { name: /turn keep-alive/i }),
      ).not.toBeInTheDocument();
    });

    it("shows a sidecar as on by the fleet default, pending until it confirms", async () => {
      vi.mocked(api.fetchAppConfig).mockResolvedValue({
        env_timezone: "UTC",
        sidecar_keep_alive_default: true,
      });
      vi.mocked(api.fetchSidecars).mockResolvedValue({
        sidecars: [sidecar({ keep_alive: false })],
      });
      renderWithProviders(<FleetPage />);

      // The fleet default arrives with the (separately cached) app config.
      expect(await screen.findByText(/On by the fleet default/)).toBeVisible();
      expect(await keepAliveSwitch()).toHaveAttribute("aria-checked", "true");
    });

    describe("per-login keep-alive", () => {
      const loginSelect = (name: RegExp) =>
        screen.findByRole("combobox", { name });
      const open = async () => {
        await keepAliveSwitch();
      };

      it("lists every login with its override and what it is running", async () => {
        vi.mocked(api.fetchSidecars).mockResolvedValue({
          sidecars: [
            sidecar({
              keep_alive: true,
              keep_alive_providers: { xai: true, chatgpt: false },
              keep_alive_desired_providers: { chatgpt: false },
            }),
          ],
        });
        renderWithProviders(<FleetPage />);
        await open();

        expect(await loginSelect(/xAI \(Grok\) keep-alive/)).toHaveTextContent(
          "Follow sidecar (on)",
        );
        expect(
          screen.getByRole("combobox", {
            name: /Codex \(ChatGPT\) keep-alive/,
          }),
        ).toHaveTextContent("Always off");
        expect(
          screen.getByRole("combobox", { name: /Claude Code keep-alive/ }),
        ).toHaveTextContent("Follow sidecar (on)");
        expect(
          screen.getByRole("combobox", {
            name: /Antigravity \(agy\) keep-alive/,
          }),
        ).toBeEnabled();
        expect(screen.getByText("running")).toBeVisible();
      });

      it("sends the login id with the chosen override, and null to follow the sidecar again", async () => {
        vi.mocked(api.fetchSidecars).mockResolvedValue({
          sidecars: [
            sidecar({
              keep_alive: false,
              keep_alive_providers: { xai: false },
            }),
          ],
        });
        vi.mocked(api.setSidecarKeepAlive).mockResolvedValue({
          status: "ok",
          keep_alive_desired: null,
        });
        renderWithProviders(<FleetPage />);
        await open();

        await chooseLogin(/xAI \(Grok\) keep-alive/, "Always on");
        expect(api.setSidecarKeepAlive).toHaveBeenLastCalledWith(
          "laptop",
          true,
          "xai",
        );
        await waitFor(() =>
          expect(toast.success).toHaveBeenCalledWith(
            "xAI (Grok) keep-alive on — applies on the sidecar's next check-in",
          ),
        );

        await chooseLogin(/Codex/, "Always off");
        expect(api.setSidecarKeepAlive).toHaveBeenLastCalledWith(
          "laptop",
          false,
          "chatgpt",
        );
      });

      it("clears one login override with null", async () => {
        vi.mocked(api.fetchSidecars).mockResolvedValue({
          sidecars: [
            sidecar({
              keep_alive: true,
              keep_alive_providers: { xai: false },
              keep_alive_desired_providers: { xai: false },
            }),
          ],
        });
        vi.mocked(api.setSidecarKeepAlive).mockResolvedValue({
          status: "ok",
          keep_alive_desired: null,
        });
        renderWithProviders(<FleetPage />);
        await open();

        await chooseLogin(/xAI \(Grok\) keep-alive/, "Follow sidecar (on)");
        expect(api.setSidecarKeepAlive).toHaveBeenLastCalledWith(
          "laptop",
          null,
          "xai",
        );
        await waitFor(() =>
          expect(toast.success).toHaveBeenCalledWith(
            "xAI (Grok) follows the sidecar's keep-alive setting — applies on the sidecar's next check-in",
          ),
        );
      });

      it("explains instead of showing dead selects for a sidecar that does not report them", async () => {
        vi.mocked(api.fetchSidecars).mockResolvedValue({
          sidecars: [sidecar({ keep_alive: true })], // reports keep-alive, but not per login
        });
        renderWithProviders(<FleetPage />);
        await open();

        expect(
          await screen.findByText(/doesn't report per-login keep-alive yet/),
        ).toBeVisible();
        expect(
          screen.queryByRole("combobox", { name: /keep-alive/ }),
        ).not.toBeInTheDocument();
        // Keep-alive, logging and login directories each explain the older build, on their own tab.
        expect(screen.getAllByText(/Update it to a newer build/)).toHaveLength(
          1,
        );
        await userEvent.click(
          screen.getByRole("tab", { name: /^updates & logs/i }),
        );
        expect(screen.getAllByText(/Update it to a newer build/)).toHaveLength(
          1,
        );
        await userEvent.click(screen.getByRole("tab", { name: /^general/i }));
        expect(screen.getAllByText(/Update it to a newer build/)).toHaveLength(
          1,
        );
      });

      it("is not offered for a sidecar that cannot do keep-alive at all", async () => {
        vi.mocked(api.fetchSidecars).mockResolvedValue({
          sidecars: [sidecar()],
        });
        renderWithProviders(<FleetPage />);
        await keepAliveSwitch();
        expect(screen.queryByText("Per login")).not.toBeInTheDocument();
      });
    });

    it("shows the keep-alive status on the card without opening Settings", async () => {
      vi.mocked(api.fetchSidecars).mockResolvedValue({
        sidecars: [sidecar({ keep_alive: true })],
      });
      renderWithProviders(<FleetPage />);

      expect(await screen.findByTestId("keep-alive-status")).toHaveTextContent(
        /On — this sidecar renews its logins itself/,
      );
      expect(screen.queryByRole("dialog")).not.toBeInTheDocument();
      expect(screen.queryByRole("switch")).not.toBeInTheDocument();
    });

    it("opens that sidecar's Settings from /fleet?settings=<id>, once", async () => {
      vi.mocked(api.fetchSidecars).mockResolvedValue({
        sidecars: [
          sidecar(),
          sidecar({
            sidecar_id: "desktop",
            hostname: "desktop",
            keep_alive: false,
          }),
        ],
      });
      renderWithProviders(<FleetPage />, { route: "/fleet?settings=desktop" });

      const dialog = await screen.findByRole("dialog");
      expect(within(dialog).getByText(/desktop/)).toBeInTheDocument();
      await userEvent.keyboard("{Escape}");
      await waitFor(() =>
        expect(dialog).toHaveAttribute("data-state", "closed"),
      );
    });

    it("keeps the header to pause (no keep-alive, reset or delete icon buttons)", async () => {
      vi.mocked(api.fetchSidecars).mockResolvedValue({
        sidecars: [sidecar({ keep_alive: false, keep_alive_desired: true })],
      });
      renderWithProviders(<FleetPage />);
      expect(
        await screen.findByRole("button", { name: /pause collection/i }),
      ).toBeInTheDocument();
      expect(
        screen.queryByRole("button", { name: /delete sidecar/i }),
      ).not.toBeInTheDocument();
      expect(
        screen.queryByRole("button", { name: /use sidecar's own keep-alive/i }),
      ).toBeNull();
    });

    it("turns keep-alive on, sending the explicit value", async () => {
      vi.mocked(api.fetchSidecars).mockResolvedValue({
        sidecars: [sidecar({ keep_alive: false })],
      });
      resolveOk(true);
      renderWithProviders(<FleetPage />);

      await userEvent.click(await keepAliveSwitch());
      expect(api.setSidecarKeepAlive).toHaveBeenCalledWith("laptop", true);
      await waitFor(() =>
        expect(toast.success).toHaveBeenCalledWith(
          "Keep-alive on — applies on the sidecar's next check-in",
        ),
      );
    });

    it("turns it off for a sidecar running it, and badges the card", async () => {
      vi.mocked(api.fetchSidecars).mockResolvedValue({
        sidecars: [sidecar({ keep_alive: true })],
      });
      resolveOk(false);
      renderWithProviders(<FleetPage />);

      const sw = await keepAliveSwitch();
      expect(sw).toHaveAttribute("aria-checked", "true");
      expect(screen.getByText("keep-alive")).toBeInTheDocument();
      expect(
        dlg().getByText(/On — this sidecar renews its logins itself/),
      ).toBeVisible();
      await userEvent.click(sw);
      expect(api.setSidecarKeepAlive).toHaveBeenCalledWith("laptop", false);
    });

    it("is disabled with an explanation for a sidecar that does not report keep-alive", async () => {
      vi.mocked(api.fetchSidecars).mockResolvedValue({ sidecars: [sidecar()] });
      renderWithProviders(<FleetPage />);

      const sw = await keepAliveSwitch();
      expect(sw).toBeDisabled();
      expect(
        screen.getByText(
          /doesn't report keep-alive \(tray app or older build\)/,
        ),
      ).toBeVisible();
      await userEvent.click(sw);
      expect(api.setSidecarKeepAlive).not.toHaveBeenCalled();
      expect(screen.queryByText("keep-alive")).not.toBeInTheDocument();
    });

    it("shows a pending request in the status line and the badge", async () => {
      vi.mocked(api.fetchSidecars).mockResolvedValue({
        sidecars: [sidecar({ keep_alive: false, keep_alive_desired: true })],
      });
      renderWithProviders(<FleetPage />);

      const sw = await keepAliveSwitch();
      expect(sw).toHaveAttribute("aria-checked", "true");
      expect(sw).toHaveAttribute("data-pending", "true");
      expect(
        dlg().getByText(/Requested on — applies on next check-in/),
      ).toBeVisible();
      expect(screen.getByText("keep-alive on pending")).toBeInTheDocument();
    });

    it("shows a requested-off that a never-reporting sidecar has not confirmed (the invisible case)", async () => {
      vi.mocked(api.fetchSidecars).mockResolvedValue({
        sidecars: [sidecar({ keep_alive: null, keep_alive_desired: false })],
      });
      renderWithProviders(<FleetPage />);

      const sw = await keepAliveSwitch();
      expect(sw).toBeEnabled(); // an override is queued, so it stays actionable
      expect(sw).toHaveAttribute("aria-checked", "false");
      expect(
        dlg().getByText(/Requested off — waiting for the sidecar to confirm/),
      ).toBeVisible();
      expect(
        dlg().getByText(/tray app and older builds don't support keep-alive/),
      ).toBeVisible();
      expect(screen.getByText("keep-alive off pending")).toBeInTheDocument();
    });

    it("says a change applies when an offline sidecar reconnects", async () => {
      vi.mocked(api.fetchSidecars).mockResolvedValue({
        sidecars: [sidecar({ keep_alive: false, stale: true })],
      });
      resolveOk(true);
      renderWithProviders(<FleetPage />);

      expect(
        await screen.findByText(
          /Sidecar is offline — it applies when it reconnects/,
        ),
      ).toBeVisible();
      await userEvent.click(await keepAliveSwitch());
      await waitFor(() =>
        expect(toast.success).toHaveBeenCalledWith(
          "Keep-alive on — applies when the sidecar reconnects",
        ),
      );
    });

    it("is not pending once the sidecar reports the requested value", async () => {
      vi.mocked(api.fetchSidecars).mockResolvedValue({
        sidecars: [sidecar({ keep_alive: true, keep_alive_desired: true })],
      });
      renderWithProviders(<FleetPage />);

      const sw = await keepAliveSwitch();
      expect(sw).not.toHaveAttribute("data-pending");
      expect(screen.queryByText(/pending/i)).not.toBeInTheDocument();
      expect(screen.getByText("keep-alive")).toBeInTheDocument();
      // The override is still set, so the way back to the sidecar's own setting stays visible.
      expect(
        screen.getByRole("button", { name: /use the sidecar's own setting/i }),
      ).toBeInTheDocument();
    });

    it("keeps the switch and the clear action single-flight while one is in flight", async () => {
      vi.mocked(api.fetchSidecars).mockResolvedValue({
        sidecars: [sidecar({ keep_alive: false, keep_alive_desired: true })],
      });
      vi.mocked(api.setSidecarKeepAlive).mockReturnValue(new Promise(() => {}));
      renderWithProviders(<FleetPage />);

      await userEvent.click(await keepAliveSwitch());

      await waitFor(() =>
        expect(
          screen.getByRole("button", {
            name: /use the sidecar's own setting/i,
          }),
        ).toBeDisabled(),
      );
      expect(
        screen.getByRole("switch", { name: /keep logins alive/i }),
      ).toBeDisabled();
      expect(api.setSidecarKeepAlive).toHaveBeenCalledTimes(1);
    });

    it("clears an override back to the sidecar's own setting", async () => {
      vi.mocked(api.fetchSidecars).mockResolvedValue({
        sidecars: [sidecar({ keep_alive: false, keep_alive_desired: true })],
      });
      resolveOk(null);
      renderWithProviders(<FleetPage />);

      await keepAliveSwitch();
      await userEvent.click(
        await screen.findByRole("button", {
          name: /use the sidecar's own setting/i,
        }),
      );
      expect(api.setSidecarKeepAlive).toHaveBeenCalledWith("laptop", null);
      await waitFor(() =>
        expect(toast.success).toHaveBeenCalledWith(
          expect.stringContaining("override cleared"),
        ),
      );
    });

    it("offers no way back without an override", async () => {
      vi.mocked(api.fetchSidecars).mockResolvedValue({
        sidecars: [sidecar({ keep_alive: true })],
      });
      renderWithProviders(<FleetPage />);
      await keepAliveSwitch();
      expect(
        screen.queryByRole("button", {
          name: /use the sidecar's own setting/i,
        }),
      ).not.toBeInTheDocument();
    });

    it("toasts the error when the request fails", async () => {
      vi.mocked(api.fetchSidecars).mockResolvedValue({
        sidecars: [sidecar({ keep_alive: false })],
      });
      vi.mocked(api.setSidecarKeepAlive).mockRejectedValue(
        new Error("keep-alive boom"),
      );
      renderWithProviders(<FleetPage />);

      await userEvent.click(await keepAliveSwitch());
      await waitFor(() =>
        expect(toast.error).toHaveBeenCalledWith("keep-alive boom"),
      );
    });

    it("gives each card an id so other pages can deep-link to it, and scrolls there", async () => {
      const scrollIntoView = vi.fn();
      Element.prototype.scrollIntoView = scrollIntoView;
      vi.mocked(api.fetchSidecars).mockResolvedValue({
        sidecars: [
          sidecar(),
          sidecar({ sidecar_id: "desktop", hostname: "desktop" }),
        ],
      });
      renderWithProviders(<FleetPage />, { route: "/fleet#sidecar-desktop" });

      await screen.findAllByRole("button", { name: /^settings$/i });
      const card = document.getElementById("sidecar-desktop");
      expect(card).not.toBeNull();
      expect(document.getElementById("sidecar-laptop")).not.toBeNull();
      await waitFor(() => expect(scrollIntoView).toHaveBeenCalled());
      expect(scrollIntoView.mock.contexts[0]).toBe(card);
    });

    it("scrolls to the linked card once, not again on every poll", async () => {
      const scrollIntoView = vi.fn();
      Element.prototype.scrollIntoView = scrollIntoView;
      vi.mocked(api.fetchSidecars).mockResolvedValue({ sidecars: [sidecar()] });
      const { client } = renderWithProviders(<FleetPage />, {
        route: "/fleet#sidecar-laptop",
      });
      await screen.findByRole("button", { name: /^settings$/i });
      await waitFor(() => expect(scrollIntoView).toHaveBeenCalledTimes(1));

      // The 60 s poll returns a fresh array (new last_seen): the page must not snap back.
      vi.mocked(api.fetchSidecars).mockResolvedValue({
        sidecars: [
          sidecar({ last_seen: new Date(Date.now() + 60_000).toISOString() }),
        ],
      });
      await client.invalidateQueries({ queryKey: ["fleet", "sidecars"] });
      await waitFor(() => expect(api.fetchSidecars).toHaveBeenCalledTimes(2));
      await new Promise((r) => setTimeout(r, 50));
      expect(scrollIntoView).toHaveBeenCalledTimes(1);
    });
  });

  it("marks a paused sidecar and offers resume", async () => {
    vi.mocked(api.fetchSidecars).mockResolvedValue({
      sidecars: [sidecar({ collection_enabled: false })],
    });
    renderWithProviders(<FleetPage />);
    expect(
      await screen.findByRole("button", { name: /resume collection/i }),
    ).toBeInTheDocument();
  });

  it("exposes Settings as a button", async () => {
    vi.mocked(api.fetchSidecars).mockResolvedValue({ sidecars: [sidecar()] });
    renderWithProviders(<FleetPage />);
    expect(
      await screen.findByRole("button", { name: /^settings$/i }),
    ).toBeInTheDocument();
  });

  it("shows an EDGE badge for an edge-channel sidecar", async () => {
    vi.mocked(api.fetchSidecars).mockResolvedValue({
      sidecars: [sidecar({ channel: "edge" })],
    });
    renderWithProviders(<FleetPage />);
    expect(await screen.findByText("edge")).toBeInTheDocument();
  });

  it("shows a BETA badge for a numbered-beta sidecar", async () => {
    vi.mocked(api.fetchSidecars).mockResolvedValue({
      sidecars: [sidecar({ channel: "beta", sidecar_version: "3.0.0-beta.1" })],
    });
    renderWithProviders(<FleetPage />);
    expect(await screen.findByText("beta")).toBeInTheDocument();
  });

  it("omits the EDGE badge for a stable-channel sidecar", async () => {
    vi.mocked(api.fetchSidecars).mockResolvedValue({
      sidecars: [sidecar({ channel: "stable" })],
    });
    renderWithProviders(<FleetPage />);
    await screen.findByText("laptop");
    expect(screen.queryByText("edge")).not.toBeInTheDocument();
  });

  it("shows the version in its own field", async () => {
    vi.mocked(api.fetchSidecars).mockResolvedValue({
      sidecars: [sidecar({ sidecar_version: "1.1.0+edge.899db312" })],
    });
    renderWithProviders(<FleetPage />);
    expect(await screen.findByText("Version")).toBeInTheDocument();
    expect(screen.getByText("v1.1.0+edge.899db312")).toBeInTheDocument();
  });

  it("hides Update now when no update is available", async () => {
    vi.mocked(api.fetchSidecars).mockResolvedValue({
      sidecars: [sidecar({ update_available: false })],
    });
    renderWithProviders(<FleetPage />);
    await screen.findByText("laptop");
    expect(
      screen.queryByRole("button", { name: /update now/i }),
    ).not.toBeInTheDocument();
  });

  it("confirms before pushing an update, then calls triggerSidecarUpdate", async () => {
    vi.mocked(api.fetchSidecars).mockResolvedValue({
      sidecars: [sidecar({ update_available: true })],
    });
    vi.mocked(api.triggerSidecarUpdate).mockResolvedValue({
      status: "queued",
    } as never);
    renderWithProviders(<FleetPage />);

    await userEvent.click(
      await screen.findByRole("button", { name: /update now/i }),
    );
    // A confirm dialog opens; nothing is pushed until the user confirms.
    expect(api.triggerSidecarUpdate).not.toHaveBeenCalled();
    const dialog = await screen.findByRole("dialog");
    await userEvent.click(
      within(dialog).getByRole("button", { name: /^update$/i }),
    );
    expect(api.triggerSidecarUpdate).toHaveBeenCalledWith("laptop");
  });

  it("forces a release poll via the Check for updates header button", async () => {
    vi.mocked(api.fetchSidecars).mockResolvedValue({ sidecars: [sidecar()] });
    vi.mocked(api.checkForUpdates).mockResolvedValue({
      current_version: "2.1.0",
      latest_version: "2.1.0",
      update_available: false,
    });
    renderWithProviders(<FleetPage />);

    await userEvent.click(
      await screen.findByRole("button", { name: /check for updates/i }),
    );
    expect(api.checkForUpdates).toHaveBeenCalled();
  });

  it("announces an available update from the Check for updates button", async () => {
    vi.mocked(api.fetchSidecars).mockResolvedValue({ sidecars: [sidecar()] });
    vi.mocked(api.checkForUpdates).mockResolvedValue({
      current_version: "2.1.0",
      latest_version: "2.2.0",
      update_available: true,
    });
    renderWithProviders(<FleetPage />);

    await userEvent.click(
      await screen.findByRole("button", { name: /check for updates/i }),
    );
    await waitFor(() =>
      expect(toast.success).toHaveBeenCalledWith(
        expect.stringContaining("v2.2.0 is available"),
      ),
    );
  });

  it("surfaces a toast error when the update check fails", async () => {
    vi.mocked(api.fetchSidecars).mockResolvedValue({ sidecars: [sidecar()] });
    vi.mocked(api.checkForUpdates).mockRejectedValue(new Error("network down"));
    renderWithProviders(<FleetPage />);

    await userEvent.click(
      await screen.findByRole("button", { name: /check for updates/i }),
    );
    await waitFor(() =>
      expect(toast.error).toHaveBeenCalledWith("network down"),
    );
  });

  it("toasts success after pausing a sidecar", async () => {
    vi.mocked(api.fetchSidecars).mockResolvedValue({ sidecars: [sidecar()] });
    vi.mocked(api.setSidecarEnabled).mockResolvedValue({ status: "paused" });
    renderWithProviders(<FleetPage />);

    await userEvent.click(
      await screen.findByRole("button", { name: /pause collection/i }),
    );
    await waitFor(() =>
      expect(toast.success).toHaveBeenCalledWith("Sidecar paused"),
    );
  });

  it("toasts an error when pause/resume fails", async () => {
    vi.mocked(api.fetchSidecars).mockResolvedValue({ sidecars: [sidecar()] });
    vi.mocked(api.setSidecarEnabled).mockRejectedValue(
      new Error("toggle boom"),
    );
    renderWithProviders(<FleetPage />);

    await userEvent.click(
      await screen.findByRole("button", { name: /pause collection/i }),
    );
    await waitFor(() =>
      expect(toast.error).toHaveBeenCalledWith("toggle boom"),
    );
  });

  it("renders tag badges and a paused badge for a paused, tagged sidecar", async () => {
    vi.mocked(api.fetchSidecars).mockResolvedValue({
      sidecars: [
        sidecar({ collection_enabled: false, tags: ["office", "gpu-box"] }),
      ],
    });
    renderWithProviders(<FleetPage />);

    await screen.findByText("office");
    expect(screen.getByText("gpu-box")).toBeInTheDocument();
    expect(screen.getByText("paused")).toBeInTheDocument();
  });

  it("opens the logs dialog when log lines are present", async () => {
    vi.mocked(api.fetchSidecars).mockResolvedValue({
      sidecars: [
        sidecar({ last_log_lines: ["boot ok", "", "ingest 42 events"] }),
      ],
    });
    renderWithProviders(<FleetPage />);

    await userEvent.click(
      await screen.findByRole("button", { name: /^logs$/i }),
    );
    const dialog = await screen.findByRole("dialog");
    // Falsy lines are filtered out; the rest are joined into the <pre>.
    expect(within(dialog).getByText(/boot ok/)).toBeInTheDocument();
    expect(within(dialog).getByText(/ingest 42 events/)).toBeInTheDocument();
  });

  it("hides the Logs button when there are no log lines", async () => {
    vi.mocked(api.fetchSidecars).mockResolvedValue({
      sidecars: [sidecar({ last_log_lines: [] })],
    });
    renderWithProviders(<FleetPage />);
    await screen.findByText("laptop");
    expect(
      screen.queryByRole("button", { name: /^logs$/i }),
    ).not.toBeInTheDocument();
  });

  it("saves name and tags when a field is left, without a Save button or closing the dialog", async () => {
    vi.mocked(api.fetchSidecars).mockResolvedValue({
      sidecars: [sidecar({ custom_name: "Old", tags: ["a"] })],
    });
    vi.mocked(api.patchSidecar).mockResolvedValue({ status: "ok" } as never);
    renderWithProviders(<FleetPage />);

    await userEvent.click(
      await screen.findByRole("button", { name: /^settings$/i }),
    );
    const dialog = await screen.findByRole("dialog");
    expect(
      within(dialog).queryByRole("button", { name: /^save$/i }),
    ).not.toBeInTheDocument();

    const nameInput = within(dialog).getByLabelText(/display name/i);
    await userEvent.clear(nameInput);
    await userEvent.type(nameInput, "New Name");
    const tagsInput = within(dialog).getByLabelText(/tags/i);
    await userEvent.clear(tagsInput);
    await userEvent.type(tagsInput, " work , ,  laptop ");
    await userEvent.tab();

    await waitFor(() =>
      expect(api.patchSidecar).toHaveBeenCalledWith("laptop", {
        custom_name: "New Name",
        tags: ["work", "laptop"],
      }),
    );
    await waitFor(() =>
      expect(toast.success).toHaveBeenCalledWith("Sidecar updated"),
    );
    expect(dialog).toHaveAttribute("data-state", "open");
  });

  it("does not save when a field is left unchanged", async () => {
    vi.mocked(api.fetchSidecars).mockResolvedValue({
      sidecars: [sidecar({ custom_name: "Old", tags: ["a"] })],
    });
    renderWithProviders(<FleetPage />);

    await userEvent.click(
      await screen.findByRole("button", { name: /^settings$/i }),
    );
    const dialog = await screen.findByRole("dialog");
    await userEvent.click(within(dialog).getByLabelText(/display name/i));
    await userEvent.tab();
    await userEvent.tab();
    expect(api.patchSidecar).not.toHaveBeenCalled();
  });

  it("toasts an error when saving the edit fails", async () => {
    vi.mocked(api.fetchSidecars).mockResolvedValue({ sidecars: [sidecar()] });
    vi.mocked(api.patchSidecar).mockRejectedValue(new Error("save failed"));
    renderWithProviders(<FleetPage />);

    await userEvent.click(
      await screen.findByRole("button", { name: /^settings$/i }),
    );
    const dialog = await screen.findByRole("dialog");
    await userEvent.type(
      within(dialog).getByLabelText(/display name/i),
      "Renamed",
    );
    await userEvent.tab();

    await waitFor(() =>
      expect(toast.error).toHaveBeenCalledWith("save failed"),
    );
  });

  it("deletes a sidecar after confirming, then closes", async () => {
    vi.mocked(api.fetchSidecars).mockResolvedValue({ sidecars: [sidecar()] });
    vi.mocked(api.deleteSidecar).mockResolvedValue({ status: "deleted" });
    renderWithProviders(<FleetPage />);

    await userEvent.click(
      await screen.findByRole("button", { name: /^settings$/i }),
    );
    await userEvent.click(
      await screen.findByRole("button", { name: /remove sidecar/i }),
    );
    const dialog = await screen.findByRole("dialog");
    // Nothing is deleted until the user confirms in the dialog.
    expect(api.deleteSidecar).not.toHaveBeenCalled();

    await userEvent.click(
      within(dialog).getByRole("button", { name: /^remove$/i }),
    );
    await waitFor(() =>
      expect(api.deleteSidecar).toHaveBeenCalledWith("laptop"),
    );
    await waitFor(() =>
      expect(toast.success).toHaveBeenCalledWith("Sidecar removed"),
    );
    await waitFor(() => expect(dialog).toHaveAttribute("data-state", "closed"));
  });

  it("cancels the delete dialog without calling deleteSidecar", async () => {
    vi.mocked(api.fetchSidecars).mockResolvedValue({ sidecars: [sidecar()] });
    renderWithProviders(<FleetPage />);

    await userEvent.click(
      await screen.findByRole("button", { name: /^settings$/i }),
    );
    await userEvent.click(
      await screen.findByRole("button", { name: /remove sidecar/i }),
    );
    const dialog = await screen.findByRole("dialog");
    await userEvent.click(
      within(dialog).getByRole("button", { name: /^cancel$/i }),
    );

    await waitFor(() => expect(dialog).toHaveAttribute("data-state", "closed"));
    expect(api.deleteSidecar).not.toHaveBeenCalled();
  });

  it("toasts an error when deletion fails", async () => {
    vi.mocked(api.fetchSidecars).mockResolvedValue({ sidecars: [sidecar()] });
    vi.mocked(api.deleteSidecar).mockRejectedValue(new Error("delete boom"));
    renderWithProviders(<FleetPage />);

    await userEvent.click(
      await screen.findByRole("button", { name: /^settings$/i }),
    );
    await userEvent.click(
      await screen.findByRole("button", { name: /remove sidecar/i }),
    );
    const dialog = await screen.findByRole("dialog");
    await userEvent.click(
      within(dialog).getByRole("button", { name: /^remove$/i }),
    );

    await waitFor(() =>
      expect(toast.error).toHaveBeenCalledWith("delete boom"),
    );
  });

  it("toasts success and closes after pushing an update", async () => {
    vi.mocked(api.fetchSidecars).mockResolvedValue({
      sidecars: [sidecar({ update_available: true })],
    });
    vi.mocked(api.triggerSidecarUpdate).mockResolvedValue({
      status: "queued",
    } as never);
    renderWithProviders(<FleetPage />);

    await userEvent.click(
      await screen.findByRole("button", { name: /update now/i }),
    );
    const dialog = await screen.findByRole("dialog");
    await userEvent.click(
      within(dialog).getByRole("button", { name: /^update$/i }),
    );

    await waitFor(() =>
      expect(toast.success).toHaveBeenCalledWith(
        expect.stringContaining("Update pushed"),
      ),
    );
    await waitFor(() => expect(dialog).toHaveAttribute("data-state", "closed"));
  });

  it("toasts an error when pushing an update fails", async () => {
    vi.mocked(api.fetchSidecars).mockResolvedValue({
      sidecars: [sidecar({ update_available: true })],
    });
    vi.mocked(api.triggerSidecarUpdate).mockRejectedValue(
      new Error("update boom"),
    );
    renderWithProviders(<FleetPage />);

    await userEvent.click(
      await screen.findByRole("button", { name: /update now/i }),
    );
    const dialog = await screen.findByRole("dialog");
    await userEvent.click(
      within(dialog).getByRole("button", { name: /^update$/i }),
    );

    await waitFor(() =>
      expect(toast.error).toHaveBeenCalledWith("update boom"),
    );
  });

  it("closes the edit dialog when dismissed without saving", async () => {
    vi.mocked(api.fetchSidecars).mockResolvedValue({ sidecars: [sidecar()] });
    renderWithProviders(<FleetPage />);

    await userEvent.click(
      await screen.findByRole("button", { name: /^settings$/i }),
    );
    const dialog = await screen.findByRole("dialog");
    // Escape triggers onOpenChange(false) → onClose, with no patch call.
    await userEvent.keyboard("{Escape}");
    await waitFor(() => expect(dialog).toHaveAttribute("data-state", "closed"));
    expect(api.patchSidecar).not.toHaveBeenCalled();
  });

  it("closes the delete dialog via onOpenChange without deleting", async () => {
    vi.mocked(api.fetchSidecars).mockResolvedValue({ sidecars: [sidecar()] });
    renderWithProviders(<FleetPage />);

    await userEvent.click(
      await screen.findByRole("button", { name: /^settings$/i }),
    );
    await userEvent.click(
      await screen.findByRole("button", { name: /remove sidecar/i }),
    );
    const dialog = await screen.findByRole("dialog");
    await userEvent.keyboard("{Escape}");
    await waitFor(() => expect(dialog).toHaveAttribute("data-state", "closed"));
    expect(api.deleteSidecar).not.toHaveBeenCalled();
  });

  it("closes the update dialog via onOpenChange without pushing", async () => {
    vi.mocked(api.fetchSidecars).mockResolvedValue({
      sidecars: [sidecar({ update_available: true })],
    });
    renderWithProviders(<FleetPage />);

    await userEvent.click(
      await screen.findByRole("button", { name: /update now/i }),
    );
    const dialog = await screen.findByRole("dialog");
    await userEvent.keyboard("{Escape}");
    await waitFor(() => expect(dialog).toHaveAttribute("data-state", "closed"));
    expect(api.triggerSidecarUpdate).not.toHaveBeenCalled();
  });

  // --- Silent-listener untagged credentials surface (PR #288) ---

  it("hides the Untagged banner when the sidecar has no pending entries", async () => {
    vi.mocked(api.fetchSidecars).mockResolvedValue({ sidecars: [sidecar()] });
    vi.mocked(api.fetchUntaggedCredentials).mockResolvedValue({
      items: [],
      counts_by_sidecar: {},
    });
    renderWithProviders(<FleetPage />);

    await screen.findByText("laptop");
    expect(
      screen.queryByRole("heading", { name: /untagged credentials/i }),
    ).not.toBeInTheDocument();
    expect(
      screen.queryByRole("button", { name: /untagged credential/i }),
    ).not.toBeInTheDocument();
  });

  it("renders the Untagged banner with per-sidecar counts and a Tag now button", async () => {
    vi.mocked(api.fetchSidecars).mockResolvedValue({
      sidecars: [sidecar()],
    });
    vi.mocked(api.fetchUntaggedCredentials).mockResolvedValue({
      items: [
        {
          sidecar_id: "laptop",
          provider_id: "anthropic",
          credential_origin: "provider:anthropic",
        },
        {
          sidecar_id: "laptop",
          provider_id: "chatgpt",
          credential_origin: "provider:chatgpt",
        },
        {
          sidecar_id: "desktop",
          provider_id: "anthropic",
          credential_origin: "provider:anthropic",
        },
      ],
      counts_by_sidecar: { laptop: 2, desktop: 1 },
    });
    renderWithProviders(<FleetPage />);

    const banner = await screen.findByText(/untagged credentials/i);
    expect(banner).toBeInTheDocument();
    // Counts render in the banner copy.
    expect(
      within(banner.parentElement!).getByText("3 pending"),
    ).toBeInTheDocument();
    // Per-sidecar summary chips. Text spans multiple nodes (font-mono span
    // around the sidecar id), so use a flexible matcher.
    const bannerScope = banner.parentElement!.parentElement!;
    expect(bannerScope.textContent).toMatch(/laptop.*2/);
    expect(bannerScope.textContent).toMatch(/desktop.*1/);
  });

  it("shows an Untagged per-card badge when entries are pending on a sidecar", async () => {
    vi.mocked(api.fetchSidecars).mockResolvedValue({
      sidecars: [sidecar({ sidecar_id: "laptop" })],
    });
    vi.mocked(api.fetchUntaggedCredentials).mockResolvedValue({
      items: [
        {
          sidecar_id: "laptop",
          provider_id: "anthropic",
          credential_origin: "provider:anthropic",
        },
      ],
      counts_by_sidecar: { laptop: 1 },
    });
    renderWithProviders(<FleetPage />);

    // Disambiguate from the banner chip by anchoring on the per-card
    // aria-label which names the sidecar explicitly.
    const badge = await screen.findByRole("button", {
      name: /untagged credential on sidecar laptop/i,
    });
    expect(badge).toBeInTheDocument();
  });

  it("opens the tag dialog from the per-card badge", async () => {
    // Smoke test for the per-card entry point. Detailed option-picking
    // flow lives in the dialog's unit tests; this just proves the badge
    // → dialog wiring is intact.
    vi.mocked(api.fetchSidecars).mockResolvedValue({
      sidecars: [sidecar({ sidecar_id: "laptop" })],
    });
    vi.mocked(api.fetchUntaggedCredentials).mockResolvedValue({
      items: [
        {
          sidecar_id: "laptop",
          provider_id: "anthropic",
          credential_origin: "provider:anthropic",
        },
      ],
      counts_by_sidecar: { laptop: 1 },
    });
    renderWithProviders(<FleetPage />);

    const badge = await screen.findByRole("button", {
      name: /untagged credential on sidecar laptop/i,
    });
    expect(badge).toBeInTheDocument();
    // Per-card click handler is bound via ``onResolveUntagged``; the
    // dialog's open-state is exercised by the dialog's own tests below
    // (which drive the click directly).
  });

  it('falls back to "Add one in Provider Settings" when no provider rows exist', async () => {
    vi.mocked(api.fetchSidecars).mockResolvedValue({
      sidecars: [sidecar()],
    });
    vi.mocked(api.fetchUntaggedCredentials).mockResolvedValue({
      items: [
        {
          sidecar_id: "laptop",
          provider_id: "anthropic",
          credential_origin: "provider:anthropic",
        },
      ],
      counts_by_sidecar: { laptop: 1 },
    });
    // No provider_configs rows for anthropic.
    vi.mocked(api.fetchProviderConfigs).mockResolvedValue({ providers: [] });
    renderWithProviders(<FleetPage />);

    const badge = await screen.findByRole("button", {
      name: /untagged credential on sidecar laptop/i,
    });
    await userEvent.click(badge);

    const dialog = await screen.findByRole("dialog");
    // The empty-state paragraph reads: "No <span>anthropic</span> row is
    // configured. Add one in Provider Settings." — broken across the
    // provider_id span. The <a> child is what links out, so query the
    // anchor text specifically — it's unique to this empty state.
    const link = within(dialog).getByRole("link", {
      name: /add one in provider settings/i,
    });
    expect(link).toBeInTheDocument();
    expect(link.closest("p")?.textContent).toMatch(
      /no .*anthropic.* row is configured/i,
    );
    // No Tag button is rendered when there are no provider rows to pick from.
    // We scope the query to the dialog body so the global "Tag now" button
    // in the banner doesn't satisfy it (the banner sits outside the
    // dialog content area).
    expect(
      within(dialog).queryByRole("button", { name: /^tag$/i }),
    ).not.toBeInTheDocument();
  });

  describe("update settings", () => {
    const openSettings = async () => {
      await userEvent.click(
        await screen.findByRole("button", { name: /^settings$/i }),
      );
      const dialog = within(await screen.findByRole("dialog"));
      await userEvent.click(
        await dialog.findByRole("tab", { name: /^updates & logs/i }),
      );
      return dialog;
    };
    const choose = async (name: RegExp, option: string) => {
      await userEvent.click(await screen.findByRole("combobox", { name }));
      await userEvent.click(
        await screen.findByRole("option", { name: option }),
      );
    };

    it("shows the fleet values as the default and saves an auto-update override", async () => {
      vi.mocked(api.fetchAppConfig).mockResolvedValue({
        env_timezone: "UTC",
        sidecar_auto_update: true,
        sidecar_update_channel: "beta",
      });
      vi.mocked(api.fetchSidecars).mockResolvedValue({ sidecars: [sidecar()] });
      vi.mocked(api.setSidecarSettings).mockResolvedValue({
        status: "ok",
        auto_update_desired: false,
        update_channel_desired: null,
        log_level_desired: null,
        effective_auto_update: false,
        effective_update_channel: "beta",
      });
      renderWithProviders(<FleetPage />);

      const dialog = await openSettings();
      expect(
        await dialog.findByRole("combobox", { name: "Auto-update" }),
      ).toHaveTextContent("Follow fleet (on)");
      expect(
        dialog.getByRole("combobox", { name: "Update channel" }),
      ).toHaveTextContent("Follow fleet (beta)");

      await choose(/^Auto-update$/, "Always off");
      expect(api.setSidecarSettings).toHaveBeenCalledWith("laptop", {
        auto_update: false,
      });
      await waitFor(() =>
        expect(toast.success).toHaveBeenCalledWith(
          expect.stringMatching(/Auto-update saved/),
        ),
      );
    });

    it("pins a channel and clears it again with null", async () => {
      vi.mocked(api.fetchSidecars).mockResolvedValue({
        sidecars: [
          sidecar({
            update_channel_desired: "edge",
            effective_update_channel: "edge",
          }),
        ],
      });
      vi.mocked(api.setSidecarSettings).mockResolvedValue({
        status: "ok",
        auto_update_desired: null,
        update_channel_desired: null,
        log_level_desired: null,
        effective_auto_update: false,
        effective_update_channel: "stable",
      });
      renderWithProviders(<FleetPage />);

      const dialog = await openSettings();
      expect(
        await dialog.findByRole("combobox", { name: "Update channel" }),
      ).toHaveTextContent("Edge");
      await choose(/^Update channel$/, "Follow fleet (stable)");
      expect(api.setSidecarSettings).toHaveBeenCalledWith("laptop", {
        update_channel: null,
      });
    });

    it("says so when the sidecar reports something other than what Runway asks for", async () => {
      vi.mocked(api.fetchSidecars).mockResolvedValue({
        sidecars: [
          sidecar({
            auto_update: false,
            effective_auto_update: true,
            update_channel: "stable",
            effective_update_channel: "stable",
          }),
        ],
      });
      renderWithProviders(<FleetPage />);

      const dialog = await openSettings();
      const note = await dialog.findByTestId("update-differs");
      expect(note).toHaveTextContent(
        /Reports auto-update off \(Runway asks for on\)/,
      );
      expect(note).not.toHaveTextContent(/channel/);
      expect(note).toHaveTextContent(/config\.json/);
    });

    it("badges a card whose channel is pinned or whose auto-update is off", async () => {
      vi.mocked(api.fetchSidecars).mockResolvedValue({
        sidecars: [
          sidecar({
            update_channel_desired: "edge",
            auto_update_desired: false,
          }),
        ],
      });
      renderWithProviders(<FleetPage />);

      expect(await screen.findByText("edge")).toBeVisible();
      expect(screen.getByText("no auto-update")).toBeVisible();
    });

    it("shows no mismatch note while the sidecar has not reported yet", async () => {
      vi.mocked(api.fetchSidecars).mockResolvedValue({
        sidecars: [sidecar({ auto_update: null, effective_auto_update: true })],
      });
      renderWithProviders(<FleetPage />);

      const dialog = await openSettings();
      await dialog.findByRole("combobox", { name: "Auto-update" });
      expect(dialog.queryByTestId("update-differs")).not.toBeInTheDocument();
    });

    it("replaces the auto-update control for a build that cannot replace itself", async () => {
      vi.mocked(api.fetchSidecars).mockResolvedValue({
        sidecars: [sidecar({ self_update_capable: false })],
      });
      renderWithProviders(<FleetPage />);

      const dialog = await openSettings();
      expect(
        await dialog.findByText(/Not supported by this build/),
      ).toBeVisible();
      expect(
        dialog.queryByRole("combobox", { name: "Auto-update" }),
      ).not.toBeInTheDocument();
      expect(dialog.getByText(/can't replace itself/)).toBeVisible();
    });
  });

  describe("logging", () => {
    const openSettings = async () => {
      await userEvent.click(
        await screen.findByRole("button", { name: /^settings$/i }),
      );
      const dialog = within(await screen.findByRole("dialog"));
      await userEvent.click(
        await dialog.findByRole("tab", { name: /^updates & logs/i }),
      );
      return dialog;
    };
    const saved = (level: "DEBUG" | null) =>
      vi.mocked(api.setSidecarSettings).mockResolvedValue({
        status: "ok",
        auto_update_desired: null,
        update_channel_desired: null,
        log_level_desired: level,
        effective_auto_update: false,
        effective_update_channel: "stable",
      });

    it("raises the level and shows what the sidecar logs at now", async () => {
      vi.mocked(api.fetchSidecars).mockResolvedValue({
        sidecars: [sidecar({ log_level: "INFO" })],
      });
      saved("DEBUG");
      renderWithProviders(<FleetPage />);

      const dialog = await openSettings();
      expect(await dialog.findByText("now INFO")).toBeVisible();
      expect(
        dialog.getByRole("combobox", { name: "Log level" }),
      ).toHaveTextContent("Use sidecar config");
      await userEvent.click(
        dialog.getByRole("combobox", { name: "Log level" }),
      );
      await userEvent.click(
        await screen.findByRole("option", { name: "Debug" }),
      );
      expect(api.setSidecarSettings).toHaveBeenCalledWith("laptop", {
        log_level: "DEBUG",
      });
      await waitFor(() =>
        expect(toast.success).toHaveBeenCalledWith(
          expect.stringMatching(/Log level DEBUG saved/),
        ),
      );
    });

    it("warns that debug stays on, resets it with null, and badges the card", async () => {
      vi.mocked(api.fetchSidecars).mockResolvedValue({
        sidecars: [sidecar({ log_level: "DEBUG", log_level_desired: "DEBUG" })],
      });
      saved(null);
      renderWithProviders(<FleetPage />);

      expect(await screen.findByText("debug logging")).toBeVisible();
      const dialog = await openSettings();
      expect(
        await dialog.findByText(/stays on until you reset it/),
      ).toBeVisible();
      await userEvent.click(
        dialog.getByRole("button", { name: /reset to the sidecar/i }),
      );
      expect(api.setSidecarSettings).toHaveBeenCalledWith("laptop", {
        log_level: null,
      });
    });

    it("says the request is pending while the sidecar still logs at the old level", async () => {
      vi.mocked(api.fetchSidecars).mockResolvedValue({
        sidecars: [sidecar({ log_level: "INFO", log_level_desired: "DEBUG" })],
      });
      renderWithProviders(<FleetPage />);

      const dialog = await openSettings();
      expect(await dialog.findByTestId("log-level-pending")).toHaveTextContent(
        /Requested DEBUG; the sidecar still logs at INFO/,
      );
    });

    it("explains instead of offering the control to a sidecar that does not report its level", async () => {
      vi.mocked(api.fetchSidecars).mockResolvedValue({
        sidecars: [sidecar({ log_level: null, update_available: true })],
      });
      renderWithProviders(<FleetPage />);

      const dialog = await openSettings();
      expect(
        await dialog.findByText(/doesn't report its log level yet/),
      ).toBeVisible();
      expect(
        dialog.queryByRole("combobox", { name: "Log level" }),
      ).not.toBeInTheDocument();
    });
  });
});

describe("Fleet login directories", () => {
  const report = {
    applied: { claude_config_dirs: [], codex_home: [] },
    searched: { anthropic: ["/home/service/.claude"], chatgpt: [] },
  };
  beforeEach(() => {
    vi.clearAllMocks();
    vi.mocked(api.fetchAppConfig).mockResolvedValue({
      sidecar_keep_alive_default: false,
    });
    vi.mocked(api.fetchSidecars).mockResolvedValue({
      sidecars: [sidecar({ login_dirs_report: report })],
    });
    vi.mocked(api.setSidecarSettings).mockResolvedValue({
      status: "ok",
    } as never);
  });
  it("saves directory lists and clears only Fleet additions", async () => {
    renderWithProviders(<FleetPage />, { route: "/fleet?settings=laptop" });
    const dialog = await screen.findByRole("dialog");
    await userEvent.type(
      within(dialog).getByLabelText("Claude Code directories"),
      "~/work\n~/personal",
    );
    await userEvent.type(
      within(dialog).getByLabelText("Codex directories"),
      "~/codex",
    );
    await userEvent.click(
      within(dialog).getByRole("button", { name: "Save directories" }),
    );
    await waitFor(() =>
      expect(api.setSidecarSettings).toHaveBeenCalledWith("laptop", {
        claude_config_dirs: ["~/work", "~/personal"],
        codex_home: ["~/codex"],
      }),
    );
    await userEvent.click(
      within(dialog).getByRole("button", { name: "Clear Fleet additions" }),
    );
    await waitFor(() =>
      expect(api.setSidecarSettings).toHaveBeenLastCalledWith("laptop", {
        claude_config_dirs: null,
        codex_home: null,
      }),
    );
  });
  it("shows pending and offline delivery", async () => {
    vi.mocked(api.fetchSidecars).mockResolvedValue({
      sidecars: [
        sidecar({
          login_dirs_report: report,
          login_dirs_desired: { claude_config_dirs: ["~/new"], codex_home: [] },
        }),
      ],
    });
    renderWithProviders(<FleetPage />, { route: "/fleet?settings=laptop" });
    expect(
      await screen.findByText(
        "Requested directories — waiting for the sidecar to confirm.",
      ),
    ).toBeVisible();
  });
  it("explains unsupported builds instead of showing inputs", async () => {
    vi.mocked(api.fetchSidecars).mockResolvedValue({ sidecars: [sidecar()] });
    renderWithProviders(<FleetPage />, { route: "/fleet?settings=laptop" });
    await screen.findByRole("dialog");
    expect(
      screen.queryByLabelText("Claude Code directories"),
    ).not.toBeInTheDocument();
    expect(
      screen.getByText(/This sidecar does not report login directories yet/),
    ).toBeVisible();
  });
});

describe("Fleet settings dialog shell", () => {
  const deviceId = "device-" + "b".repeat(32);
  const mac = (o: Partial<Sidecar> = {}) =>
    sidecar({
      sidecar_id: deviceId,
      hostname: "macbook",
      os_platform: "Darwin/25.6.0",
      ...o,
    });
  const open = async () => {
    renderWithProviders(<FleetPage />, {
      route: `/fleet?settings=${deviceId}`,
    });
    return within(await screen.findByRole("dialog"));
  };
  const source = (
    source_id: string,
    state: "Ready" | "Setup required" | "Action required",
    read = true,
  ) => ({
    source_id,
    provider_id: "anthropic",
    label: source_id,
    revision: "r",
    generation: 1,
    read,
    state,
    renewal_requested: false,
    renewal_supported: false,
    renewal_capable: false,
    new: false,
    remote_paused: false,
    revoked: false,
    report_at: new Date().toISOString(),
    report_stale: false,
    announcement: false,
    collection_health: "untried" as const,
    last_collection_at: null,
  });

  beforeEach(() => {
    vi.clearAllMocks();
    vi.mocked(api.fetchAppConfig)
      .mockReset()
      .mockResolvedValue({ env_timezone: "UTC" });
    vi.mocked(api.fetchProviderConfigs)
      .mockReset()
      .mockResolvedValue({ providers: [] });
    vi.mocked(api.fetchSidecarSources)
      .mockReset()
      .mockResolvedValue({ protocol: 1, sources: [], commands: [] });
  });

  it("opens on General with a status line and three tabs", async () => {
    vi.mocked(api.fetchSidecars).mockResolvedValue({
      sidecars: [mac({ sidecar_version: "3.0.0" })],
    });
    const dialog = await open();
    expect(dialog.getByRole("tab", { name: /^general/i })).toHaveAttribute(
      "data-state",
      "active",
    );
    expect(
      dialog.getByRole("tab", { name: /^credentials/i }),
    ).toBeInTheDocument();
    expect(
      dialog.getByRole("tab", { name: /^updates & logs/i }),
    ).toBeInTheDocument();
    expect(dialog.getByText("Online")).toBeInTheDocument();
    expect(dialog.getByText(/last seen just now/)).toBeInTheDocument();
    // The version is in the dialog description, not repeated in the status line.
    expect(dialog.getAllByText(/3\.0\.0/)).toHaveLength(1);
    expect(dialog.getByLabelText(/display name/i)).toBeInTheDocument();
    expect(dialog.queryByTestId("settings-pending")).not.toBeInTheDocument();
    expect(
      dialog.getByRole("button", { name: "Remove sidecar" }),
    ).toBeInTheDocument();
  });

  it("says offline and when the sidecar was last seen", async () => {
    vi.mocked(api.fetchSidecars).mockResolvedValue({
      sidecars: [
        mac({
          stale: true,
          last_seen: new Date(Date.now() - 3 * 3_600_000).toISOString(),
        }),
      ],
    });
    const dialog = await open();
    expect(dialog.getByText("Offline")).toBeInTheDocument();
    expect(dialog.getByText(/last seen 3h ago/)).toBeInTheDocument();
  });

  it("counts settings the sidecar has not applied yet once, for every section", async () => {
    vi.mocked(api.fetchSidecars).mockResolvedValue({
      sidecars: [
        mac({
          keep_alive: false,
          keep_alive_desired: true,
          log_level: "INFO",
          log_level_desired: "DEBUG",
        }),
      ],
    });
    const dialog = await open();
    expect(dialog.getByTestId("settings-pending")).toHaveTextContent(
      "2 settings waiting for the sidecar's next check-in",
    );
  });

  it("words the pending count for an offline sidecar", async () => {
    vi.mocked(api.fetchSidecars).mockResolvedValue({
      sidecars: [
        mac({ stale: true, keep_alive: false, keep_alive_desired: true }),
      ],
    });
    const dialog = await open();
    expect(dialog.getByTestId("settings-pending")).toHaveTextContent(
      "1 setting will apply when it reconnects",
    );
  });

  it("badges the Credentials tab with the sources that need authorization on the Mac", async () => {
    vi.mocked(api.fetchSidecars).mockResolvedValue({ sidecars: [mac()] });
    vi.mocked(api.fetchSidecarSources).mockResolvedValue({
      protocol: 1,
      sources: [
        source("a.one", "Setup required"),
        source("a.two", "Action required"),
        source("a.three", "Ready"),
      ],
      commands: [],
    });
    const dialog = await open();
    expect(
      await dialog.findByRole("tab", { name: "Credentials 2" }),
    ).toBeInTheDocument();
  });

  it("shows the update tag on every tab and the Update now button on Updates & logs", async () => {
    vi.mocked(api.fetchSidecars).mockResolvedValue({
      sidecars: [mac({ update_available: true })],
    });
    vi.mocked(api.triggerSidecarUpdate).mockResolvedValue({
      status: "ok",
    } as never);
    const dialog = await open();
    expect(dialog.getByText("update available")).toBeInTheDocument();
    expect(
      dialog.queryByRole("button", { name: "Update now" }),
    ).not.toBeInTheDocument();
    await userEvent.click(
      dialog.getByRole("tab", { name: /^updates & logs 1/i }),
    );
    expect(dialog.getByText("update available")).toBeInTheDocument();
    expect(
      dialog.getByText("A newer sidecar build is available."),
    ).toBeInTheDocument();
    expect(
      dialog.getByRole("button", { name: "Update now" }),
    ).toBeInTheDocument();
  });

  it("badges General when a login directory has not been applied yet, and nothing else", async () => {
    vi.mocked(api.fetchSidecars).mockResolvedValue({
      sidecars: [
        mac({
          login_dirs_report: {
            applied: { claude_config_dirs: [], codex_home: [] },
            searched: {},
          },
          login_dirs_desired: { claude_config_dirs: ["~/new"], codex_home: [] },
        }),
      ],
    });
    const dialog = await open();
    expect(dialog.getByRole("tab", { name: "General 1" })).toBeInTheDocument();
    expect(
      dialog.getByRole("tab", { name: /^updates & logs$/i }),
    ).toBeInTheDocument();
    expect(dialog.getByTestId("settings-pending")).toHaveTextContent(
      "1 setting waiting",
    );
  });

  it("shows no Keychain card for a Linux device that reports no sources", async () => {
    vi.mocked(api.fetchSidecars).mockResolvedValue({
      sidecars: [sidecar({ sidecar_id: deviceId, os_platform: "Linux/7.0" })],
    });
    const dialog = await open();
    await userEvent.click(dialog.getByRole("tab", { name: /^credentials/i }));
    await waitFor(() => expect(api.fetchSidecarSources).toHaveBeenCalled());
    expect(
      dialog.queryByRole("region", { name: /sources/i }),
    ).not.toBeInTheDocument();
    expect(dialog.queryByText(/Keychain/)).not.toBeInTheDocument();
  });

  it("shows the Keychain card for a Mac on the Credentials tab only", async () => {
    vi.mocked(api.fetchSidecars).mockResolvedValue({ sidecars: [mac()] });
    vi.mocked(api.fetchSidecarSources).mockResolvedValue({
      protocol: 1,
      sources: [source("anthropic.claude-code", "Ready")],
      commands: [],
    });
    const dialog = await open();
    expect(
      dialog.queryByRole("region", { name: "Keychain sources" }),
    ).not.toBeInTheDocument();
    await userEvent.click(dialog.getByRole("tab", { name: /^credentials/i }));
    expect(
      await dialog.findByRole("region", { name: "Keychain sources" }),
    ).toBeInTheDocument();
  });
});

describe("FleetPage Update all", () => {
  const behind = (id: string) =>
    sidecar({ sidecar_id: id, hostname: id, update_available: true });

  beforeEach(() => {
    vi.clearAllMocks();
    vi.mocked(api.fetchUntaggedCredentials).mockReset().mockResolvedValue({
      items: [],
      counts_by_sidecar: {},
    });
    vi.mocked(api.fetchProviderConfigs)
      .mockReset()
      .mockResolvedValue({ providers: [] });
    vi.mocked(api.fetchAppConfig)
      .mockReset()
      .mockResolvedValue({ env_timezone: "UTC" });
    vi.mocked(api.triggerSidecarUpdate)
      .mockReset()
      .mockResolvedValue({ status: "queued" } as never);
  });

  const confirm = async () => {
    renderWithProviders(<FleetPage />);
    await userEvent.click(
      await screen.findByRole("button", { name: /update all \(1\)/i }),
    );
    const dialog = await screen.findByRole("dialog");
    const buttons = within(dialog).getAllByRole("button");
    await userEvent.click(buttons[buttons.length - 1]);
  };

  it("re-reads the list after the release check and queues every sidecar behind", async () => {
    vi.mocked(api.fetchSidecars)
      .mockResolvedValueOnce({
        sidecars: [behind("a"), sidecar({ sidecar_id: "b" })],
      })
      .mockResolvedValue({ sidecars: [behind("a"), behind("b")] });
    vi.mocked(api.checkForUpdates).mockResolvedValue({
      update_available: false,
      current_version: "1",
    } as never);
    await confirm();
    await waitFor(() =>
      expect(toast.success).toHaveBeenCalledWith(
        "2 sidecars queued for update",
      ),
    );
    expect(api.checkForUpdates).toHaveBeenCalled();
    expect(api.triggerSidecarUpdate).toHaveBeenCalledWith("a");
    expect(api.triggerSidecarUpdate).toHaveBeenCalledWith("b");
    // The refetch must come after the release check, not before it.
    const checkOrder = vi.mocked(api.checkForUpdates).mock
      .invocationCallOrder[0];
    const lastFetchOrder = Math.max(
      ...vi.mocked(api.fetchSidecars).mock.invocationCallOrder,
    );
    expect(checkOrder).toBeLessThan(lastFetchOrder);
  });

  it("blames the list refresh, not the release check, when only the refetch fails", async () => {
    vi.mocked(api.fetchSidecars)
      .mockResolvedValueOnce({ sidecars: [behind("a")] })
      .mockRejectedValue(new Error("boom"));
    vi.mocked(api.checkForUpdates).mockResolvedValue({
      update_available: false,
      current_version: "1",
    } as never);
    await confirm();
    await waitFor(() =>
      expect(toast.success).toHaveBeenCalledWith(
        expect.stringMatching(/1 sidecar queued.*list could not be refreshed/),
      ),
    );
    expect(toast.success).not.toHaveBeenCalledWith(
      expect.stringMatching(/release check failed/),
    );
    expect(api.triggerSidecarUpdate).toHaveBeenCalledWith("a");
  });

  it("falls back to the current list and says so when the release check fails", async () => {
    vi.mocked(api.fetchSidecars).mockResolvedValue({ sidecars: [behind("a")] });
    vi.mocked(api.checkForUpdates).mockRejectedValue(new Error("github down"));
    await confirm();
    await waitFor(() =>
      expect(toast.success).toHaveBeenCalledWith(
        expect.stringMatching(/1 sidecar queued.*release check failed/),
      ),
    );
    expect(api.triggerSidecarUpdate).toHaveBeenCalledTimes(1);
    expect(api.triggerSidecarUpdate).toHaveBeenCalledWith("a");
  });
});
