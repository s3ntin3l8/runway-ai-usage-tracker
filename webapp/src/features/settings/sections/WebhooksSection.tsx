// Threshold alerts: Discord/Slack webhooks firing when a provider's quota
// crosses a percentage.

import { useState } from 'react';
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { BellRing, Plus, Send, ShieldAlert, Trash2 } from 'lucide-react';
import { toast } from 'sonner';
import {
  createWebhook,
  deleteWebhook,
  fetchWebhooks,
  testWebhook,
  updateWebhook,
} from '@/api/endpoints';
import type { ProviderConfig, Webhook } from '@/api/types';
import { Badge } from '@/components/ui/Badge';
import { Button } from '@/components/ui/Button';
import { Card } from '@/components/ui/Card';
import { EmptyState } from '@/components/ui/EmptyState';
import { Input, Label } from '@/components/ui/Input';
import { QueryBoundary } from '@/components/ui/QueryBoundary';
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
import { useProviderConfigs } from '@/features/home/queries';
import { displayAccountName } from '@/lib/accountDisplay';
import { timeAgo } from '@/lib/format';
import { queryKeys } from '@/lib/queryKeys';

// Radix Select rejects value="" on SelectItem — sentinel for "All accounts".
const ALL_ACCOUNTS = '__all__';

export function WebhooksSection() {
  const queryClient = useQueryClient();
  const webhooks = useQuery({ queryKey: queryKeys.system.webhooks, queryFn: fetchWebhooks });
  const providers = useProviderConfigs();
  const [creating, setCreating] = useState(false);

  const invalidate = () =>
    queryClient.invalidateQueries({ queryKey: queryKeys.system.webhooks });

  return (
    <div className="flex max-w-2xl flex-col gap-3">
      <div className="flex justify-end">
        <Button variant="primary" size="sm" onClick={() => setCreating(true)}>
          <Plus className="size-3.5" aria-hidden /> Add alert
        </Button>
      </div>

      <QueryBoundary
        query={webhooks}
        loading={<Skeleton className="h-24" />}
        isEmpty={(data) => data.webhooks.length === 0}
        empty={
          <EmptyState
            icon={BellRing}
            title="No alerts configured"
            description="Get a Discord or Slack message when a provider crosses a usage threshold."
          />
        }
      >
        {(data) =>
          data.webhooks.map((w) => (
            <WebhookRow
              key={w.id}
              webhook={w}
              onChanged={() => void invalidate()}
              providers={providers.data?.providers ?? []}
            />
          ))
        }
      </QueryBoundary>

      <ResponsiveDialog
        open={creating}
        onOpenChange={setCreating}
        title="New alert"
        description="Fires once per crossing; re-arms when usage drops below the threshold. Credential alerts fire once per expiry or rejection and re-arm once the credential is healthy again."
      >
        <CreateWebhookForm
          onSaved={() => {
            void invalidate();
            setCreating(false);
          }}
        />
      </ResponsiveDialog>
    </div>
  );
}

function WebhookRow({
  webhook,
  onChanged,
  providers,
}: {
  webhook: Webhook;
  onChanged: () => void;
  providers: ProviderConfig[];
}) {
  const providerAccounts =
    providers.find((p) => p.provider_id === webhook.provider_id)?.accounts ?? [];
  const isWildcard = webhook.provider_id === '*';
  const serverScope = webhook.account_id ?? ALL_ACCOUNTS;
  const [scope, setScope] = useState(serverScope);
  const toggle = useMutation({
    mutationFn: (active: boolean) => updateWebhook(webhook.id, { active }),
    onSuccess: onChanged,
    onError: (err) => toast.error(err.message),
  });
  const toggleCredentialAlerts = useMutation({
    mutationFn: (credential_alerts: boolean) => updateWebhook(webhook.id, { credential_alerts }),
    onSuccess: onChanged,
    onError: (err) => toast.error(err.message),
  });
  const changeScope = useMutation({
    mutationFn: (next: string) =>
      updateWebhook(webhook.id, {
        account_id: next === ALL_ACCOUNTS ? null : next,
      }),
    onSuccess: (_resp, next) => {
      setScope(next);
      toast.success(next === ALL_ACCOUNTS ? 'Alert covers all accounts' : 'Account scope updated');
      onChanged();
    },
    onError: (err) => {
      setScope(serverScope);
      toast.error(err.message);
    },
  });
  const test = useMutation({
    mutationFn: () => testWebhook(webhook.id),
    onSuccess: () => toast.success('Test message sent'),
    onError: (err) => toast.error(`Test failed: ${err.message}`),
  });
  const remove = useMutation({
    mutationFn: () => deleteWebhook(webhook.id),
    onSuccess: () => {
      toast.success('Alert deleted');
      onChanged();
    },
    onError: (err) => toast.error(err.message),
  });

  return (
    <Card className="flex items-center gap-3 px-4 py-3">
      <div className="min-w-0 flex-1">
        <p className="flex flex-wrap items-center gap-x-1.5 gap-y-1 text-[13px] font-medium">
          <span>{webhook.provider_id}</span>
          {isWildcard ? (
            <span className="font-normal text-fg-muted">All accounts</span>
          ) : (
            <Select
              value={scope}
              onValueChange={(v) => {
                if (v) changeScope.mutate(v);
              }}
            >
              <SelectTrigger
                className="h-6 max-w-44 px-2 text-xs font-normal"
                label="Alert account scope"
                disabled={changeScope.isPending}
              >
                <SelectValue />
              </SelectTrigger>
              <SelectContent>
                <SelectItem value={ALL_ACCOUNTS}>All accounts</SelectItem>
                {/* Fallback item so SelectValue can render a scope the
                    provider-accounts list doesn't carry (stale/disabled row). */}
                {scope !== ALL_ACCOUNTS &&
                  !providerAccounts.some((a) => a.account_id === scope) && (
                    <SelectItem value={scope}>{scope}</SelectItem>
                  )}
                {providerAccounts.map((a) => (
                  <SelectItem key={a.account_id} value={a.account_id}>
                    {displayAccountName(a)}
                  </SelectItem>
                ))}
              </SelectContent>
            </Select>
          )}
          <span className="font-mono text-fg-muted tabular">≥ {webhook.threshold_pct}%</span>
        </p>
        <p className="truncate text-[11px] text-fg-subtle">
          {webhook.channel} ·{' '}
          {webhook.last_fired_at ? `last fired ${timeAgo(webhook.last_fired_at)}` : 'never fired'}
        </p>
        {webhook.validation_error && (
          <p role="alert" className="mt-1 text-xs text-warning">{webhook.validation_error}</p>
        )}
      </div>
      <Badge variant={webhook.channel === 'discord' ? 'accent' : 'unlimited'}>
        {webhook.channel}
      </Badge>
      <div
        className="flex items-center gap-1"
        title="Also alert if this credential expires or is rejected"
      >
        <ShieldAlert className="size-3.5 text-fg-subtle" aria-hidden />
        <Switch
          checked={webhook.credential_alerts}
          onCheckedChange={(on) => toggleCredentialAlerts.mutate(on)}
          aria-label="Credential alerts"
        />
      </div>
      <Switch
        checked={webhook.active}
        onCheckedChange={(on) => toggle.mutate(on)}
        aria-label="Alert active"
      />
      <Button
        size="icon-sm"
        variant="ghost"
        aria-label="Send test"
        title="Send test"
        onClick={() => test.mutate()}
        loading={test.isPending}
      >
        <Send className="size-3.5" />
      </Button>
      <Button
        size="icon-sm"
        variant="ghost"
        aria-label="Delete alert"
        title="Delete alert"
        onClick={() => remove.mutate()}
        loading={remove.isPending}
        className="text-critical hover:bg-critical-muted"
      >
        <Trash2 className="size-3.5" />
      </Button>
    </Card>
  );
}

function CreateWebhookForm({ onSaved }: { onSaved: () => void }) {
  const providers = useProviderConfigs();
  const [providerId, setProviderId] = useState('');
  const [accountId, setAccountId] = useState(ALL_ACCOUNTS);
  const [threshold, setThreshold] = useState('80');
  const [url, setUrl] = useState('');
  const [channel, setChannel] = useState<'discord' | 'slack'>('discord');
  const [credentialAlerts, setCredentialAlerts] = useState(true);

  const selectedProvider = (providers.data?.providers ?? []).find(
    (p) => p.provider_id === providerId,
  );
  const accounts = selectedProvider?.accounts ?? [];

  const onProviderChange = (id: string) => {
    setProviderId(id);
    setAccountId(ALL_ACCOUNTS);
  };

  const save = useMutation({
    mutationFn: () =>
      createWebhook({
        provider_id: providerId,
        ...(accountId !== ALL_ACCOUNTS && { account_id: accountId }),
        threshold_pct: Number(threshold),
        url: url.trim(),
        channel,
        credential_alerts: credentialAlerts,
      }),
    onSuccess: () => {
      toast.success('Alert created');
      onSaved();
    },
    onError: (err) => toast.error(err.message),
  });

  const valid = providerId !== '' && url.trim() !== '' && Number(threshold) > 0;

  return (
    <form
      onSubmit={(e) => {
        e.preventDefault();
        if (valid) save.mutate();
      }}
      className="flex flex-col gap-3"
    >
      <div className="grid grid-cols-2 gap-3">
        <div className="flex flex-col gap-1.5">
          <Label>Provider</Label>
          <Select value={providerId} onValueChange={onProviderChange}>
            <SelectTrigger label="Webhook provider">
              <SelectValue placeholder="Select…" />
            </SelectTrigger>
            <SelectContent>
              {(providers.data?.providers ?? []).map((p) => (
                <SelectItem key={p.provider_id} value={p.provider_id}>
                  {p.name}
                </SelectItem>
              ))}
            </SelectContent>
          </Select>
        </div>
        <div className="flex flex-col gap-1.5">
          <Label htmlFor="wh-threshold">Threshold (%)</Label>
          <Input
            id="wh-threshold"
            type="number"
            inputMode="numeric"
            min={1}
            max={100}
            value={threshold}
            onChange={(e) => setThreshold(e.target.value)}
          />
        </div>
      </div>
      <div className="flex flex-col gap-1.5">
        <Label>Account</Label>
        <Select value={accountId} onValueChange={setAccountId}>
          <SelectTrigger label="Webhook account">
            <SelectValue />
          </SelectTrigger>
          <SelectContent>
            <SelectItem value={ALL_ACCOUNTS}>All accounts</SelectItem>
            {accounts.map((a) => (
              <SelectItem key={a.account_id} value={a.account_id}>
                {displayAccountName(a)}
              </SelectItem>
            ))}
          </SelectContent>
        </Select>
      </div>
      <div className="flex flex-col gap-1.5">
        <Label htmlFor="wh-url">Webhook URL</Label>
        <Input
          id="wh-url"
          type="url"
          value={url}
          onChange={(e) => setUrl(e.target.value)}
          placeholder="https://discord.com/api/webhooks/…"
        />
      </div>
      <div className="flex flex-col gap-1.5">
        <Label>Channel</Label>
        <Select value={channel} onValueChange={(v) => setChannel(v as 'discord' | 'slack')}>
          <SelectTrigger label="Webhook channel">
            <SelectValue />
          </SelectTrigger>
          <SelectContent>
            <SelectItem value="discord">Discord</SelectItem>
            <SelectItem value="slack">Slack</SelectItem>
          </SelectContent>
        </Select>
      </div>
      <div className="flex items-center justify-between gap-3 rounded-md border border-border px-3 py-2">
        <div className="flex flex-col">
          <Label htmlFor="wh-credential-alerts">Credential alerts</Label>
          <span className="text-[11px] text-fg-subtle">
            Also alert if this credential expires or is rejected by the provider
          </span>
        </div>
        <Switch
          id="wh-credential-alerts"
          checked={credentialAlerts}
          onCheckedChange={setCredentialAlerts}
        />
      </div>
      <Button type="submit" variant="primary" disabled={!valid} loading={save.isPending}>
        Create alert
      </Button>
    </form>
  );
}
