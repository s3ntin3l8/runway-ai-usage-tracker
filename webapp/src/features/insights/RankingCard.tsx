// The shared shell for the Insights ranking cards: one card header (title plus
// optional metric switch or aside), and the loading/error/empty/data order from
// QueryBoundary so a failed request never reads as an empty ranking.

import type { ReactNode } from 'react';
import { Card, CardContent, CardHeader, CardTitle } from '@/components/ui/Card';
import { QueryBoundary } from '@/components/ui/QueryBoundary';
import type { LoadableQuery } from '@/components/ui/queryState';
import { SegmentedControl, type SegmentedOption } from '@/components/ui/SegmentedControl';
import { Skeleton, SkeletonRegion } from '@/components/ui/Skeleton';

export interface RankingMetricControl<M extends string> {
  value: M;
  options: readonly SegmentedOption<M>[];
  onChange: (value: M) => void;
  label: string;
}

const DEFAULT_LOADING = (
  <SkeletonRegion>
    <Skeleton className="h-72 w-full" />
  </SkeletonRegion>
);

export function RankingCard<T, M extends string = string>({
  title,
  query,
  control,
  headerAction,
  headerClassName,
  loading = DEFAULT_LOADING,
  isEmpty,
  emptyText,
  children,
}: {
  title: ReactNode;
  query: LoadableQuery<T>;
  control?: RankingMetricControl<M>;
  headerAction?: ReactNode;
  headerClassName?: string;
  loading?: ReactNode;
  isEmpty?: (data: T) => boolean;
  emptyText: string;
  children: (data: T) => ReactNode;
}) {
  return (
    <Card>
      <CardHeader className={headerClassName}>
        <CardTitle>{title}</CardTitle>
        {control ? (
          <SegmentedControl
            value={control.value}
            onChange={control.onChange}
            label={control.label}
            options={control.options}
          />
        ) : (
          headerAction
        )}
      </CardHeader>
      <CardContent className="pt-2">
        <QueryBoundary
          query={query}
          loading={loading}
          isEmpty={isEmpty}
          empty={<p className="py-16 text-center text-xs text-fg-subtle">{emptyText}</p>}
          headingLevel="h3"
        >
          {children}
        </QueryBoundary>
      </CardContent>
    </Card>
  );
}
