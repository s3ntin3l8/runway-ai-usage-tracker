// Scoped API keys (#997): named, revocable keys that can only read /api/v1/usage/*.
// The secret is shown once, right after creation; the server keeps only a hash.

import { useState } from 'react';
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { Copy, KeySquare, Plus, Trash2 } from 'lucide-react';
import { toast } from 'sonner';
import { createApiKey, fetchApiKeys, revokeApiKey } from '@/api/endpoints';
import type { ApiKey, ApiKeyCreated } from '@/api/types';
import { Badge } from '@/components/ui/Badge';
import { Button } from '@/components/ui/Button';
import { Card } from '@/components/ui/Card';
import { ConfirmDialog } from '@/components/ui/ConfirmDialog';
import { EmptyState } from '@/components/ui/EmptyState';
import { Input, Label } from '@/components/ui/Input';
import { ResponsiveDialog } from '@/components/ui/ResponsiveDialog';
import { Skeleton } from '@/components/ui/Skeleton';
import { copyText } from '@/lib/clipboard';
import { timeAgo } from '@/lib/format';
import { queryKeys } from '@/lib/queryKeys';

export function ApiKeysSection() {
  const queryClient = useQueryClient();
  const keys = useQuery({ queryKey: queryKeys.system.apiKeys, queryFn: fetchApiKeys, retry: false });
  const [creating, setCreating] = useState(false);
  const [created, setCreated] = useState<ApiKeyCreated | null>(null);

  const invalidate = () => {
    void queryClient.invalidateQueries({ queryKey: queryKeys.system.apiKeys });
  };
  // Reset on open, not on close: clearing on close would swap the secret for the
  // empty form while the dialog is still animating out.
  const openCreate = () => {
    setCreated(null);
    setCreating(true);
  };

  return (
    <div className="flex max-w-2xl flex-col gap-3">
      <div className="flex items-start justify-between gap-3">
        <p className="text-xs text-fg-muted">
          Read-only keys for scripts and schedulers. Send one as{' '}
          <code className="font-mono">X-Admin-Key</code>; it can read{' '}
          <code className="font-mono">/api/v1/usage/*</code> and nothing else.
        </p>
        <Button variant="primary" size="sm" onClick={openCreate}>
          <Plus className="size-3.5" aria-hidden /> New key
        </Button>
      </div>

      {keys.isPending ? (
        <Skeleton className="h-24" />
      ) : keys.isError ? (
        <EmptyState icon={KeySquare} title="API keys unavailable" description={keys.error.message} />
      ) : (keys.data?.api_keys.length ?? 0) === 0 ? (
        <EmptyState
          icon={KeySquare}
          title="No API keys"
          description="Create a read-only key so a script can poll usage without the admin key."
        />
      ) : (
        keys.data.api_keys.map((k) => <ApiKeyRow key={k.id} apiKey={k} onChanged={invalidate} />)
      )}

      <ResponsiveDialog
        open={creating}
        onOpenChange={setCreating}
        title={created ? 'Copy your new key' : 'New API key'}
        description={
          created
            ? 'This is the only time the key is shown. Store it somewhere safe.'
            : 'Scope: usage:read. It can read usage and limits, never change settings.'
        }
      >
        {created ? (
          <CreatedKey created={created} onDone={() => setCreating(false)} />
        ) : (
          <CreateApiKeyForm
            onCreated={(k) => {
              setCreated(k);
              invalidate();
            }}
          />
        )}
      </ResponsiveDialog>
    </div>
  );
}

function ApiKeyRow({ apiKey, onChanged }: { apiKey: ApiKey; onChanged: () => void }) {
  const [confirming, setConfirming] = useState(false);
  const revoke = useMutation({
    mutationFn: () => revokeApiKey(apiKey.id),
    onSuccess: () => {
      toast.success('Key revoked');
      setConfirming(false);
      onChanged();
    },
    onError: (err) => toast.error(err.message),
  });
  const revoked = apiKey.revoked_at !== null;

  return (
    <Card className="flex items-center gap-3 px-4 py-3">
      <div className="min-w-0 flex-1">
        <p className="flex flex-wrap items-center gap-x-1.5 gap-y-1 text-[13px] font-medium">
          <span className="truncate">{apiKey.name}</span>
          <span className="font-mono text-xs font-normal text-fg-muted">{apiKey.prefix}…</span>
        </p>
        <p className="truncate text-[11px] text-fg-subtle">
          created {timeAgo(apiKey.created_at)} ·{' '}
          {revoked
            ? `revoked ${timeAgo(apiKey.revoked_at)}`
            : apiKey.last_used_at
              ? `last used ${timeAgo(apiKey.last_used_at)}`
              : 'never used'}
        </p>
      </div>
      {revoked ? <Badge variant="neutral">revoked</Badge> : <Badge variant="accent">{apiKey.scope}</Badge>}
      {!revoked && (
        <Button
          size="icon-sm"
          variant="danger-ghost"
          aria-label={`Revoke ${apiKey.name}`}
          title="Revoke key"
          onClick={() => setConfirming(true)}
        >
          <Trash2 className="size-3.5" />
        </Button>
      )}
      <ConfirmDialog
        open={confirming}
        onOpenChange={setConfirming}
        title={`Revoke "${apiKey.name}"?`}
        description="Anything using this key loses access on its next request. This can't be undone."
        confirmLabel="Revoke"
        pending={revoke.isPending}
        onConfirm={() => revoke.mutate()}
      />
    </Card>
  );
}

function CreateApiKeyForm({ onCreated }: { onCreated: (k: ApiKeyCreated) => void }) {
  const [name, setName] = useState('');
  const save = useMutation({
    mutationFn: () => createApiKey(name.trim()),
    onSuccess: onCreated,
    onError: (err) => toast.error(err.message),
  });
  const valid = name.trim() !== '';

  return (
    <form
      onSubmit={(e) => {
        e.preventDefault();
        if (valid) save.mutate();
      }}
      className="flex flex-col gap-3"
    >
      <div className="flex flex-col gap-1.5">
        <Label htmlFor="api-key-name">Name</Label>
        <Input
          id="api-key-name"
          value={name}
          maxLength={80}
          onChange={(e) => setName(e.target.value)}
          placeholder="e.g. mullion scheduler"
        />
      </div>
      <Button type="submit" variant="primary" disabled={!valid} loading={save.isPending}>
        Create key
      </Button>
    </form>
  );
}

function CreatedKey({ created, onDone }: { created: ApiKeyCreated; onDone: () => void }) {
  const copyKey = async () => {
    if (await copyText(created.key).catch(() => false)) toast.success('Key copied');
    else toast.error('Copy failed — select the key and copy it manually');
  };
  return (
    <div className="flex flex-col gap-3">
      <div className="flex items-center gap-2">
        <Input
          readOnly
          aria-label="New API key"
          value={created.key}
          className="font-mono text-xs"
          onFocus={(e) => e.currentTarget.select()}
        />
        <Button
          size="sm"
          variant="secondary"
          onClick={() => void copyKey()}
        >
          <Copy className="size-3.5" aria-hidden /> Copy
        </Button>
      </div>
      <Button variant="primary" onClick={onDone}>
        Done
      </Button>
    </div>
  );
}
