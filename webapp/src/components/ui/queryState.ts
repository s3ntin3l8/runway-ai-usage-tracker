/** The part of a TanStack Query result that decides what a panel shows. */
export interface LoadableQuery<T = unknown> {
  data: T | undefined;
  error: Error | null;
  isError: boolean;
  refetch: () => unknown;
}

/** True when a request failed and there is nothing earlier to show instead. */
export const loadFailed = (query: LoadableQuery) => query.isError && query.data === undefined;
