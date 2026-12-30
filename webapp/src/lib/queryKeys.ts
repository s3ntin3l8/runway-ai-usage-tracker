// Central registry of TanStack Query keys. Building keys through this module keeps
// producers and invalidators on the same cache shapes: a mutation that refreshes
// Fleet cards or provider configs cannot drift from the query that reads them.
// Keep array shapes stable — tests and prefix invalidations rely on them.

import type { QueryClient } from '@tanstack/react-query';

type InvalidationClient = Pick<QueryClient, 'invalidateQueries'>;

export const queryKeys = {
  system: {
    settings: ['system', 'settings'] as const,
    appConfig: ['system', 'app-config'] as const,
    status: ['system', 'status'] as const,
    credentials: ['system', 'credentials'] as const,
    providerConfigs: ['system', 'provider-configs'] as const,
    dashboardLayout: ['system', 'dashboard-layout'] as const,
    dataHealth: ['system', 'data-health'] as const,
    dataHealthJob: (jobId: string | null) => ['system', 'data-health', 'job', jobId] as const,
    apiKeys: ['system', 'api-keys'] as const,
    webhooks: ['system', 'webhooks'] as const,
    auditLog: ['system', 'audit-log'] as const,
    sidecarDownloads: (channel: string) => ['system', 'sidecar-downloads', channel] as const,
    debugRaw: (providerId: string, accountId: string) =>
      ['system', 'debug-raw', providerId, accountId] as const,
  },
  fleet: {
    all: ['fleet'] as const,
    sidecars: ['fleet', 'sidecars'] as const,
    sources: (sidecarId: string) => ['fleet', 'sources', sidecarId] as const,
    untaggedCredentials: (sidecarId: string) =>
      ['fleet', 'untagged_credentials', sidecarId] as const,
    credentialTags: ['fleet', 'credential_tags'] as const,
    claudeOrganizations: (providerId: string, sourceId: string) =>
      ['fleet', 'claude-organizations', providerId, sourceId] as const,
    adoptPreview: (deviceId?: string, legacyId?: string) =>
      ['fleet', 'adopt-preview', deviceId, legacyId] as const,
    pendingUsageSessions: ['fleet', 'pending_usage_sessions'] as const,
    pendingUsageSessionsPage: <T extends object>(offset: number, filters: T) =>
      ['fleet', 'pending_usage_sessions', offset, filters] as const,
    pendingUsageEvents: ['fleet', 'pending_usage_events'] as const,
  },
  usage: {
    all: ['usage'] as const,
    fleet: ['usage', 'fleet'] as const,
    forecast: ['usage', 'forecast'] as const,
    costForecast: (excludeCache: boolean) => ['usage', 'cost-forecast', excludeCache] as const,
    cumulativeMonth: ['usage', 'cumulative', 'month'] as const,
    anomalies: ['usage', 'anomalies'] as const,
    archivedProviders: ['usage', 'archived-providers'] as const,
    sources: ['usage', 'sources'] as const,
    overallChart: (params: Record<string, unknown>, metric: string, sidecarId: string | undefined) =>
      ['usage', 'overall-chart', params, metric, sidecarId] as const,
    topModels: (
      metric: string,
      params: Record<string, unknown>,
      excludeCache: boolean,
      sidecarId: string | undefined,
    ) => ['usage', 'top-models', metric, params, excludeCache, sidecarId] as const,
    globalStats: (sidecarId: string | undefined, excludeCache: boolean) =>
      ['usage', 'global-stats', sidecarId, excludeCache] as const,
    topProjects: (
      metric: string,
      excludeCache: boolean,
      params: Record<string, unknown>,
      providerId: string | undefined,
      sidecarId: string | undefined,
    ) =>
      ['usage', 'top-projects', metric, excludeCache, params, providerId ?? null, sidecarId] as const,
    topTools: (params: Record<string, unknown>, sidecarId: string | undefined) =>
      ['usage', 'top-tools', params, sidecarId] as const,
    topSessions: (
      metric: string,
      params: Record<string, unknown>,
      excludeCache: boolean,
      sidecarId: string | undefined,
    ) => ['usage', 'top-sessions', metric, params, excludeCache, sidecarId] as const,
    topHosts: (
      metric: string,
      params: Record<string, unknown>,
      excludeCache: boolean,
      sidecarId: string | undefined,
    ) => ['usage', 'top-hosts', metric, params, excludeCache, sidecarId] as const,
    quotaEconomics: (params: Record<string, unknown>) =>
      ['usage', 'quota-economics', params] as const,
    historyChart: (
      providerId: string | null,
      accountId: string | null,
      params: Record<string, unknown>,
      tz: string,
      metric: string,
    ) => ['usage', 'history-chart', providerId, accountId, params, tz, metric] as const,
    historyDeltas: (
      params: Record<string, unknown>,
      tz: string,
      providerId?: string | null,
      accountId?: string | null,
      sidecarId?: string,
    ) => ['usage', 'history-deltas', params, tz, providerId, accountId, sidecarId] as const,
    historyWindows: (
      scope: readonly [string | null, string | null, Record<string, unknown>, string],
      page: number,
    ) => ['usage', 'history-windows', ...scope, page] as const,
    windowDetail: (
      providerId: string | undefined,
      accountId: string | undefined,
      windowType: string | undefined,
      windowStart: string | null | undefined,
    ) =>
      ['usage', 'window-detail', providerId, accountId, windowType, windowStart] as const,
    providerForecast: (providerId: string, accountId: string) =>
      ['usage', 'forecast', providerId, accountId, 'series'] as const,
    providerCumulative: (providerId: string, accountId: string, sidecarId: string | undefined) =>
      ['usage', 'cumulative', providerId, accountId, sidecarId] as const,
    providerCumulativeMonth: (
      providerId: string,
      accountId: string,
      periodKey: string,
      sidecarId: string | undefined,
    ) => ['usage', 'cumulative', providerId, accountId, 'month', periodKey, sidecarId] as const,
    providerCumulativeRange: (
      providerId: string,
      accountId: string,
      rangeKey: readonly string[],
      sidecarId: string | undefined,
    ) => ['usage', 'cumulative', providerId, accountId, 'range', ...rangeKey, sidecarId] as const,
    providerEventRange: (providerId: string, accountId: string, sidecarId: string | undefined) =>
      ['usage', 'events', 'range', providerId, accountId, sidecarId] as const,
    providerEventsPage: (
      providerId: string,
      accountId: string,
      rangeKey: readonly string[],
      sidecarId: string | undefined,
      page: number,
      pageSize: number,
    ) =>
      ['usage', 'events', providerId, accountId, ...rangeKey, sidecarId, page, pageSize] as const,
    providerHeatmap: (
      providerId: string,
      accountId: string,
      tz: string,
      rangeKey: readonly string[] | undefined,
      sidecarId: string | undefined,
      excludeCache: boolean,
    ) =>
      ['usage', 'heatmap', providerId, accountId, tz, rangeKey, sidecarId, excludeCache] as const,
    providerSessions: (
      providerId: string,
      accountId: string,
      rangeKey: readonly string[] | undefined,
      sidecarId: string | undefined,
    ) => ['usage', 'sessions', providerId, accountId, rangeKey, sidecarId] as const,
    providerRecentSessions: (
      providerId: string,
      accountId: string,
      rangeKey: readonly string[] | undefined,
      sidecarId: string | undefined,
    ) =>
      [
        'usage',
        'sessions',
        'recent',
        providerId,
        accountId,
        rangeKey ?? null,
        sidecarId ?? null,
      ] as const,
    sessionsPage: (
      providerId: string,
      accountId: string,
      rangeKey: readonly string[],
      project: string | null | undefined,
      model: string | null | undefined,
      branch: string | null | undefined,
      hideSubagents: boolean | undefined,
      sortBy: string,
      sortDir: string,
      page: number,
      pageSize: number,
      sidecarId: string | undefined,
    ) =>
      [
        'usage',
        'sessions-page',
        providerId,
        accountId,
        ...rangeKey,
        project,
        model,
        branch,
        hideSubagents,
        sortBy,
        sortDir,
        page,
        pageSize,
        sidecarId,
      ] as const,
    projects: (
      providerId: string,
      rangeKey: readonly string[] | undefined,
      sidecarId: string | undefined,
    ) => ['usage', 'projects', providerId, rangeKey, sidecarId] as const,
    sessionOptions: (
      kind: 'model' | 'branch',
      providerId: string,
      accountId: string,
      rangeKey: readonly string[] | undefined,
      sidecarId: string | undefined,
      search: string,
      project: string | undefined,
    ) =>
      [
        'usage',
        'session-options',
        kind,
        providerId,
        accountId,
        rangeKey,
        sidecarId,
        search,
        project,
      ] as const,
    windowHistory: (
      providerId: string,
      accountId: string,
      windowType: string,
      seriesModelId: string,
      seriesVariant: string,
    ) =>
      [
        'usage',
        'window-history',
        providerId,
        accountId,
        windowType,
        seriesModelId,
        seriesVariant,
      ] as const,
    providerHistoryChart: (
      providerId: string,
      accountId: string,
      days: number,
      metric: string,
      rangeKey: readonly string[] | undefined,
      sidecarId: string | undefined,
    ) =>
      ['usage', 'history-chart', providerId, accountId, days, metric, rangeKey, sidecarId] as const,
    providerSourceApps: (
      providerId: string,
      accountId: string,
      rangeKey: readonly string[] | undefined,
      sidecarId: string | undefined,
    ) =>
      [
        'usage',
        'source-apps',
        providerId,
        accountId,
        rangeKey ?? null,
        sidecarId ?? null,
      ] as const,
    providerAnomalies: (providerId: string, accountId: string, sidecarId: string | undefined) =>
      ['usage', 'anomalies', providerId, accountId, sidecarId] as const,
    providerCostForecast: (providerId: string, accountId: string, excludeCache: boolean) =>
      ['usage', 'cost-forecast', providerId, accountId, excludeCache] as const,
    providerErrors: (providerId: string, accountId: string) =>
      ['usage', 'events', 'errors', providerId, accountId] as const,
  },
  githubOAuthStatus: ['github-oauth-status'] as const,
} as const;

export const invalidateCredentialInventory = (queryClient: InvalidationClient) =>
  queryClient.invalidateQueries({ queryKey: queryKeys.system.credentials });

export const invalidateProviderConfigs = (queryClient: InvalidationClient) =>
  queryClient.invalidateQueries({ queryKey: queryKeys.system.providerConfigs });

export const invalidateSidecars = (queryClient: InvalidationClient) =>
  queryClient.invalidateQueries({ queryKey: queryKeys.fleet.sidecars });

export const invalidateFleet = (queryClient: InvalidationClient) =>
  queryClient.invalidateQueries({ queryKey: queryKeys.fleet.all });

export const invalidateUsage = (queryClient: InvalidationClient) =>
  queryClient.invalidateQueries({ queryKey: queryKeys.usage.all });
