// The one order for showing a request: data, else error with retry, else
// loading. A failed request is not an empty result, so the empty text (and any
// total derived from the data) is only reached once data has arrived. Data that
// is already on screen survives a failed refetch.

import type { ReactNode } from 'react';
import { CircleAlert } from 'lucide-react';
import { Button } from './Button';
import { EmptyState } from './EmptyState';
import { errorMessage } from '@/lib/errorMessage';
import { loadFailed, type LoadableQuery } from './queryState';

/** One error for the queries behind a panel; Retry refetches the failed ones. */
export function LoadError({
  queries,
  title = 'Could not load this data',
  headingLevel = 'h2',
  errorFallback,
}: {
  queries: LoadableQuery[];
  title?: string;
  headingLevel?: 'h2' | 'h3' | 'h4';
  errorFallback?: string;
}) {
  const failed = queries.filter(loadFailed);
  return (
    <EmptyState
      headingLevel={headingLevel}
      icon={CircleAlert}
      title={title}
      description={errorMessage(failed[0]?.error, errorFallback ?? title)}
      action={
        <Button size="sm" onClick={() => failed.forEach((q) => void q.refetch())}>
          Retry
        </Button>
      }
    />
  );
}

export function QueryBoundary<T>({
  query,
  loading,
  isEmpty,
  empty,
  headingLevel,
  errorFallback,
  children,
}: {
  query: LoadableQuery<T>;
  loading: ReactNode;
  isEmpty?: (data: T) => boolean;
  empty?: ReactNode;
  headingLevel?: 'h2' | 'h3' | 'h4';
  errorFallback?: string;
  children: (data: T) => ReactNode;
}) {
  if (query.data !== undefined) return isEmpty?.(query.data) ? empty : children(query.data);
  if (query.isError)
    return <LoadError queries={[query]} headingLevel={headingLevel} errorFallback={errorFallback} />;
  return loading;
}
