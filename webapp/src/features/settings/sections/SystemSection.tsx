// System: global app config (timezone, default poll interval, browser
// preference) and the maintenance actions (force-collect, wake, cleanup).

import { useState } from 'react';
import { useMutation, useQueryClient } from '@tanstack/react-query';
import { toast } from 'sonner';
import {
  fetchSettings,
  logout,
  postCleanup,
  postWake,
  putAppConfig,
  revokeAllSessions,
} from '@/api/endpoints';
import type { AppConfig, SidecarChannel } from '@/api/types';
import { Button } from '@/components/ui/Button';
import { Card, CardContent, CardHeader, CardTitle } from '@/components/ui/Card';
import { HelperText, Input, Label } from '@/components/ui/Input';
import { LoadError } from '@/components/ui/QueryBoundary';
import { ResponsiveDialog } from '@/components/ui/ResponsiveDialog';
import {
  Select,
  SelectContent,
  SelectItem,
  SelectTrigger,
  SelectValue,
} from '@/components/ui/Select';
import { Skeleton } from '@/components/ui/Skeleton';
import { Switch } from '@/components/ui/Switch';
import { useQuery } from '@tanstack/react-query';
import { fetchAppConfig } from '@/api/endpoints';
import { useForceCollect } from '@/hooks/useForceCollect';
import { keepAliveLoginsText } from '@/lib/keepAlive';
import { setTzConfig } from '@/lib/tz';
import { WorktreePatternsCard } from './WorktreePatternsCard';

const storedChannel = (channel: AppConfig['sidecar_update_channel']): SidecarChannel =>
  channel === 'beta' || channel === 'edge' ? channel : 'stable';

/** The stored config as the form holds it: what edits are compared against. */
const formValues = (config: AppConfig | undefined) => ({
  timezone: config?.user_timezone ?? '',
  pollInterval:
    config?.default_poll_interval_seconds != null
      ? String(config.default_poll_interval_seconds)
      : '',
  browserPref: config?.browser_preference?.trim() ?? '',
  channel: storedChannel(config?.sidecar_update_channel),
  autoUpdate: config?.sidecar_auto_update === true,
  keepAliveDefault: config?.sidecar_keep_alive_default === true,
  claudeTelemetryDefault: config?.sidecar_claude_telemetry_default === true,
});

export function SystemSection() {
  const queryClient = useQueryClient();
  const appConfig = useQuery({ queryKey: ['system', 'app-config'], queryFn: fetchAppConfig });

  const [timezone, setTimezone] = useState('');
  const [pollInterval, setPollInterval] = useState('');
  const [browserPref, setBrowserPref] = useState('');
  const [channel, setChannel] = useState<SidecarChannel>('stable');
  const [autoUpdate, setAutoUpdate] = useState(false);
  const [keepAliveDefault, setKeepAliveDefault] = useState(false);
  const [claudeTelemetryDefault, setClaudeTelemetryDefault] = useState(false);
  const [cleanupOpen, setCleanupOpen] = useState(false);

  const [previousConfig, setPreviousConfig] = useState<typeof appConfig.data>(undefined);
  if (appConfig.data !== previousConfig) {
    setPreviousConfig(appConfig.data);
    if (appConfig.data) {
      const stored = formValues(appConfig.data);
      setTimezone(stored.timezone);
      setPollInterval(stored.pollInterval);
      setBrowserPref(stored.browserPref);
      setChannel(stored.channel);
      setAutoUpdate(stored.autoUpdate);
      setKeepAliveDefault(stored.keepAliveDefault);
      setClaudeTelemetryDefault(stored.claudeTelemetryDefault);
    }
  }

  // Only what the user changed: the server reads an omitted field as "no change"
  // and ""/0 as "clear".
  const changedFields = () => {
    const stored = formValues(appConfig.data);
    const body: Partial<AppConfig> = {};
    if (timezone.trim() !== stored.timezone) body.user_timezone = timezone.trim();
    if (pollInterval.trim() !== stored.pollInterval) {
      body.default_poll_interval_seconds = Number(pollInterval); // Number('') is 0
    }
    if (browserPref.trim() !== stored.browserPref) body.browser_preference = browserPref.trim();
    if (channel !== stored.channel) body.sidecar_update_channel = channel;
    if (autoUpdate !== stored.autoUpdate) body.sidecar_auto_update = autoUpdate;
    if (keepAliveDefault !== stored.keepAliveDefault) {
      body.sidecar_keep_alive_default = keepAliveDefault;
    }
    if (claudeTelemetryDefault !== stored.claudeTelemetryDefault) {
      body.sidecar_claude_telemetry_default = claudeTelemetryDefault;
    }
    return body;
  };

  const save = useMutation({
    mutationFn: () => putAppConfig(changedFields()),
    onSuccess: () => {
      toast.success('System settings saved');
      setTzConfig({ user_timezone: timezone.trim() || null });
      void queryClient.invalidateQueries({ queryKey: ['system', 'app-config'] });
    },
    onError: (err) => toast.error(err.message),
  });

  const collect = useForceCollect();

  const wake = useMutation({
    mutationFn: postWake,
    onSuccess: () => toast.success('Poller woken'),
  });

  // Drives whether the Session card renders — nothing to sign out of on an
  // open (no admin key) or localhost-trusted instance.
  const settings = useQuery({ queryKey: ['system', 'settings'], queryFn: fetchSettings });

  // Both clear auth, so refetch settings → BootGate re-locks to the key screen.
  const signOut = useMutation({
    mutationFn: logout,
    onSuccess: () => {
      toast.success('Signed out');
      void queryClient.invalidateQueries();
    },
    onError: (err) => toast.error(err.message),
  });

  const signOutEverywhere = useMutation({
    mutationFn: revokeAllSessions,
    onSuccess: () => {
      toast.success('All sessions revoked');
      void queryClient.invalidateQueries();
    },
    onError: (err) => toast.error(err.message),
  });

  if (appConfig.isPending) return <Skeleton className="h-64 max-w-2xl" />;

  return (
    <div className="flex max-w-2xl flex-col gap-4">
      {/* Without the stored config the form would show built-in defaults as if saved. */}
      {appConfig.data === undefined ? (
        <LoadError queries={[appConfig]} title="Could not load the system settings" />
      ) : (
        <>
          <Card>
            <CardHeader>
              <CardTitle>Configuration</CardTitle>
            </CardHeader>
            <CardContent>
              <form
                onSubmit={(e) => {
                  e.preventDefault();
                  save.mutate();
                }}
                className="flex flex-col gap-4"
              >
                <div className="grid gap-3 sm:grid-cols-2">
                  <div className="flex flex-col gap-1.5">
                    <Label htmlFor="sys-tz">Timezone (IANA)</Label>
                    <Input
                      id="sys-tz"
                      value={timezone}
                      onChange={(e) => setTimezone(e.target.value)}
                      placeholder={appConfig.data?.env_timezone || 'auto-detect'}
                    />
                    <HelperText>
                      Drives "this month" buckets, heatmaps and chart labels. Empty = TZ env var, then
                      browser.
                    </HelperText>
                  </div>
                  <div className="flex flex-col gap-1.5">
                    <Label htmlFor="sys-poll">Default poll interval (s)</Label>
                    <Input
                      id="sys-poll"
                      type="number"
                      inputMode="numeric"
                      min={30}
                      value={pollInterval}
                      onChange={(e) => setPollInterval(e.target.value)}
                    />
                  </div>
                </div>
                <div className="flex flex-col gap-1.5">
                  <Label htmlFor="sys-browser">Browser preference</Label>
                  <Input
                    id="sys-browser"
                    value={browserPref}
                    onChange={(e) => setBrowserPref(e.target.value)}
                    placeholder="e.g. firefox, chrome (cookie extraction)"
                  />
                </div>
                <div className="flex flex-col gap-1.5">
                  <Label htmlFor="sys-channel">Sidecar update channel</Label>
                  {/* Guard the spurious empty-string Radix emits when the controlled
                      value updates while the (portalled) items aren't mounted — it
                      was clobbering a loaded "edge" back to "" on every reload. */}
                  <Select
                    value={channel}
                    onValueChange={(v) => {
                      if (v) setChannel(v as SidecarChannel);
                    }}
                  >
                    <SelectTrigger id="sys-channel" className="w-full sm:max-w-xs" label="Update channel">
                      <SelectValue />
                    </SelectTrigger>
                    <SelectContent>
                      <SelectItem value="stable">Stable</SelectItem>
                      <SelectItem value="beta">Beta (prereleases and stable)</SelectItem>
                      <SelectItem value="edge">Edge (rolling prerelease)</SelectItem>
                    </SelectContent>
                  </Select>
                  <HelperText>
                    Which release sidecars compare against for the "update available" check. Beta tracks
                    the newest numbered prerelease or stable release; Edge tracks the rolling build.
                  </HelperText>
                </div>
                <div className="flex flex-col gap-1.5">
                  <div className="flex items-center justify-between gap-3">
                    <Label htmlFor="sys-auto-update">Auto-install updates</Label>
                    <Switch
                      id="sys-auto-update"
                      checked={autoUpdate}
                      onCheckedChange={setAutoUpdate}
                    />
                  </div>
                  <HelperText>
                    When on, sidecars self-install available updates on their next check. A sidecar's
                    explicit local <code>auto_update</code> config overrides this. Packaged builds only —
                    from-source and Docker sidecars never self-update.
                  </HelperText>
                </div>
                <div className="flex flex-col gap-1.5">
                  <div className="flex items-center justify-between gap-3">
                    <Label htmlFor="sys-keep-alive-default">Keep logins alive on all sidecars</Label>
                    <Switch
                      id="sys-keep-alive-default"
                      checked={keepAliveDefault}
                      onCheckedChange={setKeepAliveDefault}
                    />
                  </div>
                  <HelperText>
                    When on, every sidecar renews the {keepAliveLoginsText()} logins itself, so they
                    don't lapse while the CLI is idle. A sidecar's own Fleet switch overrides this, and
                    a sidecar started with <code>--keep-alive</code> stays on either way. The tray app
                    doesn't support keep-alive.
                  </HelperText>
                </div>
                <div className="flex flex-col gap-1.5">
                  <div className="flex items-center justify-between gap-3">
                    <Label htmlFor="sys-claude-telemetry-default">
                      Capture Claude Code side calls (OpenTelemetry)
                    </Label>
                    <Switch
                      id="sys-claude-telemetry-default"
                      checked={claudeTelemetryDefault}
                      onCheckedChange={setClaudeTelemetryDefault}
                    />
                  </div>
                  <HelperText>
                    Captures Claude Code side calls (summaries, compaction, prompt suggestions, hook
                    prompts, session titles) that transcripts omit, by writing OpenTelemetry settings to{' '}
                    <code>~/.claude/settings.json</code> for the sidecar&apos;s local receiver. Only
                    Claude Code sessions started afterwards are covered. Can be overridden per sidecar
                    in Fleet.
                  </HelperText>
                </div>
                <Button type="submit" variant="primary" className="self-start" loading={save.isPending}>
                  Save
                </Button>
              </form>
            </CardContent>
          </Card>

          <WorktreePatternsCard config={appConfig.data} />
        </>
      )}

      <Card>
        <CardHeader>
          <CardTitle>Maintenance</CardTitle>
        </CardHeader>
        <CardContent className="flex flex-wrap gap-2">
          <Button onClick={() => collect.mutate()} loading={collect.isPending}>
            Force collect
          </Button>
          <Button onClick={() => wake.mutate()} loading={wake.isPending}>
            Wake poller
          </Button>
          <Button variant="danger-ghost" onClick={() => setCleanupOpen(true)}>
            Database cleanup…
          </Button>
        </CardContent>
      </Card>

      {settings.data?.admin_auth_required ? (
        <Card>
          <CardHeader>
            <CardTitle>Session</CardTitle>
          </CardHeader>
          <CardContent className="flex flex-col gap-3">
            {settings.data?.user_context ? (
              // Authenticated via a trusted forward-auth proxy (e.g. Authentik) —
              // there's no local session cookie to sign out of; the proxy owns
              // identity and re-authenticates on the very next request.
              <>
                <p className="text-sm">
                  Signed in as <span className="font-medium">{settings.data.user_context}</span>{' '}
                  via SSO.
                </p>
                <HelperText>
                  This session is authenticated by your forward-auth identity provider — sign out
                  there to sign out of Runway. Local sign-out doesn't apply while a trusted proxy
                  is asserting your identity.
                </HelperText>
              </>
            ) : (
              <>
                <div className="flex flex-wrap gap-2">
                  <Button onClick={() => signOut.mutate()} loading={signOut.isPending}>
                    Sign out
                  </Button>
                  <Button
                    variant="danger-ghost"
                    onClick={() => signOutEverywhere.mutate()}
                    loading={signOutEverywhere.isPending}
                  >
                    Sign out everywhere
                  </Button>
                </div>
                <HelperText>
                  "Sign out" clears this browser's session. "Sign out everywhere" rotates the
                  server session secret, immediately invalidating every signed-in device — use it
                  if a session cookie may be compromised.
                </HelperText>
              </>
            )}
          </CardContent>
        </Card>
      ) : null}

      <CleanupDialog open={cleanupOpen} onOpenChange={setCleanupOpen} />
    </div>
  );
}

function CleanupDialog({ open, onOpenChange }: { open: boolean; onOpenChange: (o: boolean) => void }) {
  const [clearCache, setClearCache] = useState(true);
  const [pruneSnapshots, setPruneSnapshots] = useState('');
  const [removeSidecars, setRemoveSidecars] = useState('');

  const run = useMutation({
    mutationFn: () =>
      postCleanup({
        clear_cache: clearCache,
        prune_snapshots_days: pruneSnapshots.trim() === '' ? null : Number(pruneSnapshots),
        remove_inactive_sidecars_days: removeSidecars.trim() === '' ? null : Number(removeSidecars),
      }),
    onSuccess: (r) => {
      toast.success(`Cleanup done: ${JSON.stringify(r.results)}`);
      onOpenChange(false);
    },
    onError: (err) => toast.error(err.message),
  });

  return (
    <ResponsiveDialog
      open={open}
      onOpenChange={onOpenChange}
      title="Database cleanup"
      description="Destructive — pruned rows are gone. Leave a field empty to skip that step."
    >
      <div className="flex flex-col gap-4">
        <div className="flex items-center justify-between">
          <Label htmlFor="cl-cache">Clear collector cache</Label>
          <Switch id="cl-cache" checked={clearCache} onCheckedChange={setClearCache} />
        </div>
        <div className="flex flex-col gap-1.5">
          <Label htmlFor="cl-snap">Prune snapshots older than (days)</Label>
          <Input
            id="cl-snap"
            type="number"
            inputMode="numeric"
            min={1}
            value={pruneSnapshots}
            onChange={(e) => setPruneSnapshots(e.target.value)}
            placeholder="skip"
          />
        </div>
        <div className="flex flex-col gap-1.5">
          <Label htmlFor="cl-side">Remove sidecars inactive for (days)</Label>
          <Input
            id="cl-side"
            type="number"
            inputMode="numeric"
            min={1}
            value={removeSidecars}
            onChange={(e) => setRemoveSidecars(e.target.value)}
            placeholder="skip"
          />
        </div>
        <div className="flex justify-end gap-2">
          <Button onClick={() => onOpenChange(false)}>Cancel</Button>
          <Button variant="danger" onClick={() => run.mutate()} loading={run.isPending}>
            Run cleanup
          </Button>
        </div>
      </div>
    </ResponsiveDialog>
  );
}
