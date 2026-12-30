import { keepPreviousData, useQuery } from '@tanstack/react-query';
import {
  fetchHistoryChart,
  fetchHistoryDeltas,
  fetchHistoryWindowDetail,
  fetchHistoryWindows,
} from '@/api/endpoints';
import type { HistoryWindowRow } from '@/api/types';
import { queryKeys } from '@/lib/queryKeys';
import { getUserTz } from '@/lib/tz';
import { rangeQueryParams, type DateRangeValue } from '@/lib/timeRange';

export type Metric = 'percent' | 'tokens' | 'cost';

export const useHistoryChart = (
  providerId: string | null,
  accountId: string | null,
  range: DateRangeValue,
  metric: Metric,
) => {
  const params = rangeQueryParams(range);
  return useQuery({
    queryKey: queryKeys.usage.historyChart(providerId, accountId, params, getUserTz(), metric),
    queryFn: () =>
      fetchHistoryChart({
        provider_id: providerId,
        account_id: accountId,
        ...params,
        metric,
      }),
    enabled: !!providerId && !!accountId,
    refetchInterval: 120_000,
  });
};

export const useHistoryDeltas = (
  range: DateRangeValue,
  providerId?: string | null,
  accountId?: string | null,
  sidecarId?: string,
) => {
  const params = rangeQueryParams(range);
  return useQuery({
    queryKey: queryKeys.usage.historyDeltas(params, getUserTz(), providerId, accountId, sidecarId),
    queryFn: () =>
      fetchHistoryDeltas({
        ...params,
        provider_id: providerId,
        account_id: accountId,
        sidecar_id: sidecarId,
      }),
    refetchInterval: 120_000,
  });
};

export const HISTORY_WINDOWS_PAGE_SIZE = 50;

export const useHistoryWindows = (
  providerId: string | null,
  accountId: string | null,
  range: DateRangeValue,
  page: number,
) => {
  const params = rangeQueryParams(range);
  const scope = [providerId, accountId, params, getUserTz()] as const;
  return useQuery({
    queryKey: queryKeys.usage.historyWindows(scope, page),
    queryFn: () =>
      fetchHistoryWindows({
        provider_id: providerId,
        account_id: accountId,
        ...params,
        page,
        limit: HISTORY_WINDOWS_PAGE_SIZE,
      }),
    // Hold the table while turning pages, never across accounts or ranges.
    placeholderData: (previous, previousQuery) =>
      JSON.stringify(previousQuery?.queryKey.slice(2, -1)) === JSON.stringify(scope)
        ? keepPreviousData(previous)
        : undefined,
    refetchInterval: 300_000,
  });
};

export const useWindowDetail = (row: HistoryWindowRow | null) =>
  useQuery({
    queryKey: queryKeys.usage.windowDetail(
      row?.provider_id,
      row?.account_id,
      row?.window_type,
      row?.window_start,
    ),
    queryFn: () =>
      fetchHistoryWindowDetail({
        provider_id: row!.provider_id,
        account_id: row!.account_id,
        window_type: row!.window_type,
        window_start: row!.window_start,
        window_end: row!.window_end,
      }),
    enabled: !!row && !!row.window_start && !!row.window_end,
  });
