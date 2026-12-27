import type { ReactNode } from 'react';
import type { CumulativeModelBucket } from '@/api/types';
import { ModelDonut } from '@/components/charts/ModelDonut';
import { Card, CardContent, CardHeader, CardTitle } from '@/components/ui/Card';
import { Skeleton } from '@/components/ui/Skeleton';

/** Tokens split by machine or by model, as a donut. */
export function SourceSplitCard({
  title,
  note,
  split,
  isLoading,
  emptyText,
  excludeCache,
  error,
}: {
  title: string;
  note?: string;
  split: Record<string, CumulativeModelBucket>;
  isLoading: boolean;
  emptyText: string;
  excludeCache: boolean;
  /** Shown instead of the split when its request failed. */
  error?: ReactNode;
}) {
  return (
    <Card>
      <CardHeader>
        <CardTitle>{title}</CardTitle>
        {note ? <span className="text-[11px] text-fg-subtle">{note}</span> : null}
      </CardHeader>
      <CardContent>
        {error ? (
          error
        ) : isLoading ? (
          <Skeleton className="h-44 w-full" />
        ) : Object.keys(split).length > 0 ? (
          <ModelDonut byModel={split} className="h-44" excludeCache={excludeCache} />
        ) : (
          <p className="py-12 text-center text-xs text-fg-subtle">{emptyText}</p>
        )}
      </CardContent>
    </Card>
  );
}
