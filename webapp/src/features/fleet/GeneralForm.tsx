import { useRef, useState } from 'react';
import { useMutation, useQueryClient } from '@tanstack/react-query';
import { toast } from 'sonner';
import { patchSidecar } from '@/api/endpoints';
import type { Sidecar } from '@/api/types';
import { Input, Label } from '@/components/ui/Input';
import { invalidateSidecars } from '@/lib/queryKeys';

export function GeneralForm({ sidecar }: { sidecar: Sidecar }) {
  const queryClient = useQueryClient();
  const [name, setName] = useState(sidecar.custom_name ?? '');
  const [tags, setTags] = useState((sidecar.tags ?? []).join(', '));
  const parseTags = (text: string) =>
    text
      .split(',')
      .map((t) => t.trim())
      .filter(Boolean);

  // Refs, not `isPending`: they have to be current the moment a save settles.
  const saving = useRef(false);
  const queued = useRef<{ custom_name: string; tags: string[] } | null>(null);

  const save = useMutation({
    mutationFn: (body: { custom_name: string; tags: string[] }) =>
      patchSidecar(sidecar.sidecar_id, body),
    onSuccess: () => {
      toast.success('Sidecar updated');
      // Awaited so `sidecar` is fresh before the next edit is compared with it.
      return invalidateSidecars(queryClient);
    },
    onError: (err) => toast.error(err.message),
    onSettled: (_data, _error, sent) => {
      const next = queued.current;
      queued.current = null;
      saving.current = false;
      if (next && JSON.stringify(next) !== JSON.stringify(sent)) send(next);
    },
  });
  const send = (body: { custom_name: string; tags: string[] }) => {
    saving.current = true;
    save.mutate(body);
  };
  // Saved on blur (or Enter) when something actually changed; there is no Save button.
  // An edit made while a save is running is sent once that save ends.
  const commit = () => {
    const body = { custom_name: name.trim(), tags: parseTags(tags) };
    if (saving.current) {
      queued.current = body;
      return;
    }
    const unchanged =
      body.custom_name === (sidecar.custom_name ?? '') &&
      JSON.stringify(body.tags) === JSON.stringify(sidecar.tags ?? []);
    if (!unchanged) send(body);
  };

  return (
    <form
      onSubmit={(e) => {
        e.preventDefault();
        commit();
      }}
      className="flex flex-col gap-3 rounded-lg border border-edge p-4"
    >
      <h3 className="text-[13px] font-semibold">Identity</h3>
      <div className="flex flex-col gap-1.5">
        <Label htmlFor="sidecar-name">Display name</Label>
        <Input
          id="sidecar-name"
          value={name}
          onChange={(e) => setName(e.target.value)}
          onBlur={commit}
          placeholder={sidecar.hostname}
        />
      </div>
      <div className="flex flex-col gap-1.5">
        <Label htmlFor="sidecar-tags">Tags (comma-separated)</Label>
        <Input
          id="sidecar-tags"
          value={tags}
          onChange={(e) => setTags(e.target.value)}
          onBlur={commit}
          placeholder="work, laptop"
        />
      </div>
      <p className="text-[11px] text-fg-subtle">Saved when you leave a field.</p>
    </form>
  );
}
