// Preview → confirm → apply → job-progress flow for one fixable finding
// group. Apply only unlocks once a preview has run with the *exact* params
// about to be applied — editing a param after previewing re-locks it, so
// the operator never applies a fix they haven't seen a summary for.

import { useEffect, useState } from 'react';
import { useQueryClient } from '@tanstack/react-query';
import { CircleCheck, LoaderCircle, CircleX } from 'lucide-react';
import { toast } from 'sonner';
import type { DataHealthFindingGroup } from '@/api/types';
import { Button } from '@/components/ui/Button';
import { Input, Label } from '@/components/ui/Input';
import { ResponsiveDialog } from '@/components/ui/ResponsiveDialog';
import { SampleTable } from './SampleTable';
import {
  Select,
  SelectContent,
  SelectItem,
  SelectTrigger,
  SelectValue,
} from '@/components/ui/Select';
import { Switch } from '@/components/ui/Switch';
import { queryKeys } from '@/lib/queryKeys';
import {
  useApplyDataHealthFix,
  useDataHealthJob,
  usePreviewDataHealthFix,
} from './queries';

interface FixDialogProps {
  open: boolean;
  onOpenChange: (open: boolean) => void;
  checkId: string;
  group: DataHealthFindingGroup;
}

// Only non-empty values go to the server — an empty text param means "let
// the server infer it," matching how each check's plan()/apply() already
// treat a missing key.
function cleanParams(values: Record<string, string>): Record<string, unknown> {
  return Object.fromEntries(Object.entries(values).filter(([, v]) => v !== ''));
}

function sameParams(a: Record<string, string>, b: Record<string, string>): boolean {
  const cleanA = cleanParams(a);
  const cleanB = cleanParams(b);
  const keys = new Set([...Object.keys(cleanA), ...Object.keys(cleanB)]);
  return [...keys].every((k) => cleanA[k] === cleanB[k]);
}

// Keep a message short enough for a toast, whatever it turned out to be.
function clamp(message: string, max: number): string {
  return message.length > max ? `${message.slice(0, max - 1)}…` : message;
}

export function FixDialog({ open, onOpenChange, checkId, group }: FixDialogProps) {
  const queryClient = useQueryClient();
  const [values, setValues] = useState<Record<string, string>>({});
  const [previewedValues, setPreviewedValues] = useState<Record<string, string> | null>(null);
  const [confirmed, setConfirmed] = useState(false);
  const [jobId, setJobId] = useState<string | null>(null);

  const preview = usePreviewDataHealthFix();
  const apply = useApplyDataHealthFix();
  const job = useDataHealthJob(jobId);

  // Reset per-open or when another group is shown. Keep tracking a running
  // job while closed, until the next open starts a fresh fix.
  const [previousDialog, setPreviousDialog] = useState({
    open: false,
    groupKey: group.key,
    discardedJobId: null as string | null,
  });
  if (open !== previousDialog.open || group.key !== previousDialog.groupKey) {
    setPreviousDialog({ open, groupKey: group.key, discardedJobId: open ? jobId : null });
    if (open) {
      const initialValues: Record<string, string> = {};
      const suggestedAccountId = group.detail.suggested_new_account_id;
      const suggestedTarget = group.detail.suggested_target;
      if (typeof suggestedAccountId === 'string') {
        initialValues.new_account_id = suggestedAccountId;
      }
      if (typeof suggestedTarget === 'string') initialValues.target = suggestedTarget;
      setValues(initialValues);
      setPreviewedValues(null);
      setConfirmed(false);
      setJobId(null);
    }
  }

  const { reset: resetPreview } = preview;
  const { reset: resetApply } = apply;
  useEffect(() => {
    if (!previousDialog.open) return;
    if (previousDialog.discardedJobId !== null) {
      queryClient.removeQueries({
        queryKey: queryKeys.system.dataHealthJob(previousDialog.discardedJobId),
      });
    }
    resetPreview();
    resetApply();
  }, [previousDialog, queryClient, resetPreview, resetApply]);

  useEffect(() => {
    if (job.data?.status === 'succeeded') {
      toast.success(job.data.result?.summary ?? 'Fix applied');
      void queryClient.invalidateQueries({ queryKey: queryKeys.system.dataHealth });
    } else if (job.data?.status === 'failed') {
      // The server sends a plain-language reason; the clamp is a safety net
      // for any other message that ever reaches this path.
      toast.error(clamp(job.data.error ?? 'Fix failed', 200));
    }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [job.data?.status]);

  const canApply =
    previewedValues !== null &&
    sameParams(previewedValues, values) &&
    confirmed &&
    jobId === null &&
    // A retry clears the job id, so the preview panel comes back with the
    // previous confirmation still on it — it must not be clickable while the
    // retry is still in flight.
    !apply.isPending;
  const requiredParamsReady = group.params.every(
    (param) => !param.required || Boolean(values[param.name]),
  );

  const runPreview = () => {
    const snapshot = { ...values };
    setConfirmed(false);
    preview.mutate(
      { checkId, groupKey: group.key, params: cleanParams(values) },
      { onSuccess: () => setPreviewedValues(snapshot) },
    );
  };

  const runApply = () => {
    const params = cleanParams(values);
    if (preview.data?.confirmation_text) params.same_account_confirmed = confirmed;
    apply.mutate(
      { checkId, groupKey: group.key, params },
      {
        onSuccess: (result) => setJobId(result.job_id),
        onError: (err) => toast.error(err.message),
      },
    );
  };

  // Run the same fix again after a failure the server marked retryable (the
  // database was busy). The confirmation the operator already gave for these
  // exact params still stands, so it is not asked for again — but the preview
  // is refreshed first, so it shows how much is left to do.
  const retryFix = () => {
    const failedJobId = jobId;
    setJobId(null);
    if (failedJobId !== null) {
      queryClient.removeQueries({ queryKey: queryKeys.system.dataHealthJob(failedJobId) });
    }
    const snapshot = { ...values };
    preview.mutate(
      { checkId, groupKey: group.key, params: cleanParams(values) },
      { onSuccess: () => setPreviewedValues(snapshot) },
    );
    runApply();
  };

  const jobDone = job.data?.status === 'succeeded' || job.data?.status === 'failed';

  return (
    <ResponsiveDialog
      open={open}
      onOpenChange={(next) => {
        if (!next && jobId !== null && !jobDone) return; // unknown status must remain visible
        onOpenChange(next);
      }}
      // While a fix job is in flight the dialog must stay open — so it offers
      // no close control at all (a button that cannot close anything is
      // worse than no button).
      dismissible={jobId === null || jobDone}
      title={`Fix: ${group.label}`}
      description={
        group.not_fixable_reason ? undefined : 'Preview the change, then confirm to apply it.'
      }
    >
      <div className="flex flex-col gap-4">
        {group.params.length > 0 && (
          <div className="flex flex-col gap-3">
            {group.params.map((param) => (
              <div key={param.name} className="flex flex-col gap-1.5">
                <Label htmlFor={`dh-param-${param.name}`}>
                  {param.label}
                  {param.required ? '' : ' (optional)'}
                </Label>
                {param.options && param.options.length > 0 ? (
                  <Select
                    value={values[param.name] ?? ''}
                    onValueChange={(v) => {
                      setValues((prev) => ({ ...prev, [param.name]: v }));
                      setPreviewedValues(null);
                      setConfirmed(false);
                      preview.reset();
                    }}
                  >
                    <SelectTrigger id={`dh-param-${param.name}`} label={param.label}>
                      <SelectValue placeholder="Select…" />
                    </SelectTrigger>
                    <SelectContent>
                      {param.options.map((opt) => (
                        <SelectItem key={opt} value={opt}>
                          {opt === 'archive_default'
                            ? 'Archive default config; keep existing account config'
                            : opt}
                        </SelectItem>
                      ))}
                    </SelectContent>
                  </Select>
                ) : (
                  <Input
                    id={`dh-param-${param.name}`}
                    value={values[param.name] ?? ''}
                    onChange={(e) => {
                      const v = e.target.value;
                      setValues((prev) => ({ ...prev, [param.name]: v }));
                      setPreviewedValues(null);
                      setConfirmed(false);
                      preview.reset();
                    }}
                  />
                )}
              </div>
            ))}
          </div>
        )}

        {jobId === null ? (
          <>
            <Button
              variant="secondary"
              onClick={runPreview}
              loading={preview.isPending}
              disabled={preview.isPending || !requiredParamsReady}
            >
              Preview
            </Button>

            {preview.isError && (
              <p className="text-[12px] text-critical">{preview.error.message}</p>
            )}

            {preview.data && (
              <div className="flex flex-col gap-2 rounded-md border border-edge bg-surface-1 p-3">
                <p className="text-[13px] font-medium text-fg">{preview.data.summary}</p>
                <SampleTable samples={preview.data.samples} />
                <dl className="flex flex-wrap gap-x-3 gap-y-0.5 text-[11px] text-fg-subtle">
                  {Object.entries(preview.data.counts).map(([key, value]) => (
                    <div key={key} className="flex min-w-0 gap-1">
                      <dt className="shrink-0 font-medium">{key}:</dt>
                      <dd className="min-w-0 break-all font-mono">{String(value)}</dd>
                    </div>
                  ))}
                </dl>
              </div>
            )}

            {preview.data &&
              (preview.data.confirmation_text ? (
                // A check-specific attestation replaces the generic switch —
                // one deliberate gate, not two stacked ones.
                <label className="flex items-start gap-2 rounded-md border border-critical/40 px-3 py-2 text-[12px] text-fg">
                  <input
                    type="checkbox"
                    checked={confirmed}
                    onChange={(event) => setConfirmed(event.target.checked)}
                    className="mt-0.5"
                  />
                  {preview.data.confirmation_text}
                </label>
              ) : (
                <div className="flex items-center justify-between gap-3 rounded-md border border-border px-3 py-2">
                  <Label htmlFor="dh-confirm">I've reviewed the preview — apply this fix</Label>
                  <Switch id="dh-confirm" checked={confirmed} onCheckedChange={setConfirmed} />
                </div>
              ))}

            <Button
              variant="primary"
              onClick={runApply}
              disabled={!canApply}
              loading={apply.isPending}
            >
              Apply fix
            </Button>
          </>
        ) : (
          <div className="flex flex-col gap-2 rounded-md border border-edge bg-surface-1 p-3">
            <div className="flex items-center gap-2 text-[13px] font-medium">
              {job.data?.status === 'running' && (
                <>
                  <LoaderCircle className="size-4 animate-spin text-fg-muted" aria-hidden />
                  Applying…
                </>
              )}
              {job.data?.status === 'succeeded' && (
                <>
                  <CircleCheck className="size-4 text-ok" aria-hidden />
                  {job.data.result?.summary ?? 'Fix applied'}
                </>
              )}
              {job.data?.status === 'failed' && (
                <>
                  <CircleX className="size-4 text-critical" aria-hidden />
                  Fix failed
                </>
              )}
            {job.isError && !jobDone && (
                <>
                  <CircleX className="size-4 text-critical" aria-hidden />
                  Could not check job status
                </>
              )}
            </div>
            {job.data?.status === 'failed' && job.data.error && (
              <p className="text-[12px] text-critical">{job.data.error}</p>
            )}
            {job.data?.status === 'failed' && job.data.retryable && (
              // "Retry fix", not "Retry": the dialog's other retry button
              // ("Retry status") only re-polls the job status, and two buttons
              // with the same name in one dialog is a trap for anyone tabbing
              // through it.
              <div className="flex items-center justify-between gap-2">
                <p className="text-[12px] text-fg-muted">
                  Nothing was lost — the fix can be run again.
                </p>
                <Button size="sm" variant="secondary" onClick={retryFix} loading={apply.isPending}>
                  Retry fix
                </Button>
              </div>
            )}
            {job.isError && !jobDone && (
              <div className="flex items-center justify-between gap-2">
                <p className="text-[12px] text-critical">{job.error.message} Status is unknown.</p>
                <Button size="sm" variant="secondary" onClick={() => void job.refetch()}>Retry status</Button>
              </div>
            )}
            {job.data?.status === 'succeeded' && job.data.result && (
              <dl className="flex flex-wrap gap-x-3 gap-y-0.5 text-[11px] text-fg-subtle">
                {Object.entries(job.data.result.counts).map(([key, value]) => (
                  <div key={key} className="flex gap-1">
                    <dt className="font-medium">{key}:</dt>
                    <dd className="font-mono">{String(value)}</dd>
                  </div>
                ))}
              </dl>
            )}
            {jobDone && (
              // "Done", not "Close": the dialog now also carries the standard
              // close control, and two buttons with the same name in one
              // dialog is a trap for anyone tabbing through it.
              <Button size="sm" variant="secondary" onClick={() => onOpenChange(false)}>
                Done
              </Button>
            )}
          </div>
        )}
      </div>
    </ResponsiveDialog>
  );
}
