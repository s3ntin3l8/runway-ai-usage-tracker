import { useQuery } from '@tanstack/react-query';
import {
  fetchGlobalStats,
  fetchHistoryChart,
  fetchQuotaEconomics,
  fetchTopHosts,
  fetchTopModels,
  fetchTopProjects,
  fetchTopSessions,
  fetchTopTools,
} from '@/api/endpoints';
import { rangeQueryParams, type DateRangeValue } from '@/lib/timeRange';
import { useExcludeCache } from '@/hooks/useExcludeCache';
import { useUsageSource } from '@/hooks/useUsageSource';
import { queryKeys } from '@/lib/queryKeys';

export type TopMetric = 'tokens' | 'cost';

/**
 * How many rows the rankings ask for.
 *
 * The backend reports the untruncated total alongside the rows, so a card
 * title can say "Top 12 of 34 models" — the cap AND how much was left out.
 * This constant is only the cap the dashboard asks for; the titles read the
 * numbers from the response itself, so a label cannot drift from the query
 * that produced it.
 */
export const INSIGHTS_TOP_N = 12;
export type ProjectMetric = 'tokens' | 'cost' | 'sessions';
export type OverallMetric = 'tokens' | 'cost';

// Cross-provider "overall" time-series: tokens/cost bars summed across every
// provider/account, one stacked segment per provider (group=provider). Unlike
// useHistoryChart this has no account filter and no enabled guard.
export const useOverallChart = (range: DateRangeValue, metric: OverallMetric) => {
  const params = rangeQueryParams(range);
  const [sidecarId] = useUsageSource();
  return useQuery({
    queryKey: queryKeys.usage.overallChart(params, metric, sidecarId),
    queryFn: () => fetchHistoryChart({ ...params, metric, group: 'provider', sidecar_id: sidecarId }),
    refetchInterval: 120_000,
  });
};

export const useTopModels = (metric: TopMetric, range: DateRangeValue, excludeCache: boolean) => {
  const params = rangeQueryParams(range);
  const [sidecarId] = useUsageSource();
  return useQuery({
    queryKey: queryKeys.usage.topModels(metric, params, excludeCache, sidecarId),
    queryFn: () =>
      fetchTopModels({ metric, ...params, exclude_cache: excludeCache, sidecar_id: sidecarId, limit: INSIGHTS_TOP_N }),
    refetchInterval: 120_000,
  });
};

export const useGlobalStats = () => {
  const { excludeCache } = useExcludeCache();
  const [sidecarId] = useUsageSource();
  return useQuery({
    queryKey: queryKeys.usage.globalStats(sidecarId, excludeCache),
    queryFn: () => fetchGlobalStats({ sidecar_id: sidecarId, exclude_cache: excludeCache }),
    refetchInterval: 300_000,
  });
};

// Top Projects ranking. `providerId` undefined → cross-provider (Insights);
// set → scoped to one provider (the Activity card). The window comes from the
// shared range value — rolling `days` or an absolute span.
export const useTopProjects = (
  metric: ProjectMetric,
  excludeCache: boolean,
  range: DateRangeValue,
  providerId?: string,
) => {
  const params = rangeQueryParams(range);
  const [sidecarId] = useUsageSource();
  return useQuery({
    queryKey: queryKeys.usage.topProjects(metric, excludeCache, params, providerId, sidecarId),
    queryFn: () =>
      fetchTopProjects({
        metric,
        exclude_cache: excludeCache,
        sidecar_id: sidecarId,
        limit: INSIGHTS_TOP_N,
        ...params,
        ...(providerId ? { provider_id: providerId } : {}),
      }),
    refetchInterval: 120_000,
  });
};

export const useTopTools = (range: DateRangeValue) => {
  const params = rangeQueryParams(range);
  const [sidecarId] = useUsageSource();
  return useQuery({
    queryKey: queryKeys.usage.topTools(params, sidecarId),
    queryFn: () => fetchTopTools({ ...params, sidecar_id: sidecarId, limit: INSIGHTS_TOP_N }),
    refetchInterval: 120_000,
  });
};

// Top Sessions ranking: the sessions behind a usage spike, across every
// provider/account. Scoped by the shared range value like the other Insights
// rankings.
export const useTopSessions = (metric: TopMetric, range: DateRangeValue, excludeCache: boolean) => {
  const params = rangeQueryParams(range);
  const [sidecarId] = useUsageSource();
  return useQuery({
    queryKey: queryKeys.usage.topSessions(metric, params, excludeCache, sidecarId),
    queryFn: () =>
      fetchTopSessions({
        metric,
        exclude_cache: excludeCache,
        sidecar_id: sidecarId,
        limit: INSIGHTS_TOP_N,
        ...params,
      }),
    refetchInterval: 120_000,
  });
};

// Top Hosts ranking: the machines that pushed the events, across every
// provider/account. The page's source filter narrows it to the selected
// host, like it does for every other ranking on the page.
export const useTopHosts = (metric: TopMetric, range: DateRangeValue, excludeCache: boolean) => {
  const params = rangeQueryParams(range);
  const [sidecarId] = useUsageSource();
  return useQuery({
    queryKey: queryKeys.usage.topHosts(metric, params, excludeCache, sidecarId),
    queryFn: () =>
      fetchTopHosts({
        metric,
        exclude_cache: excludeCache,
        sidecar_id: sidecarId,
        limit: INSIGHTS_TOP_N,
        ...params,
      }),
    refetchInterval: 120_000,
  });
};

// Tokens per 1% of each quota. A quota is account-wide, so the page's source
// filter does not apply; the response carries both cache variants.
export const useQuotaEconomics = (range: DateRangeValue) => {
  const params = rangeQueryParams(range);
  return useQuery({
    queryKey: queryKeys.usage.quotaEconomics(params),
    queryFn: () => fetchQuotaEconomics(params as Record<string, string | number>),
    refetchInterval: 300_000,
  });
};
