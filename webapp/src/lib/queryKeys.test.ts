import { QueryClient } from '@tanstack/react-query';
import {
  invalidateCredentialInventory,
  invalidateFleet,
  invalidateProviderConfigs,
  invalidateSidecars,
  invalidateUsage,
  queryKeys,
} from './queryKeys';

const providerId = 'provider-a';
const accountId = 'account-b';
const sidecarId = 'sidecar-c';
const tz = 'UTC';
const params = { days: 7 };
const rangeKey = ['2026-01-01', '2026-01-31'] as const;
const scope = [providerId, accountId, params, tz] as const;

const keyCases: Array<[string, readonly unknown[], readonly unknown[]]> = [
  ['system.settings', queryKeys.system.settings, ['system', 'settings']],
  ['system.appConfig', queryKeys.system.appConfig, ['system', 'app-config']],
  ['system.status', queryKeys.system.status, ['system', 'status']],
  ['system.credentials', queryKeys.system.credentials, ['system', 'credentials']],
  ['system.providerConfigs', queryKeys.system.providerConfigs, ['system', 'provider-configs']],
  ['system.dashboardLayout', queryKeys.system.dashboardLayout, ['system', 'dashboard-layout']],
  ['system.dataHealth', queryKeys.system.dataHealth, ['system', 'data-health']],
  [
    'system.dataHealthJob',
    queryKeys.system.dataHealthJob('job-7'),
    ['system', 'data-health', 'job', 'job-7'],
  ],
  ['system.apiKeys', queryKeys.system.apiKeys, ['system', 'api-keys']],
  ['system.webhooks', queryKeys.system.webhooks, ['system', 'webhooks']],
  ['system.auditLog', queryKeys.system.auditLog, ['system', 'audit-log']],
  [
    'system.sidecarDownloads',
    queryKeys.system.sidecarDownloads('beta'),
    ['system', 'sidecar-downloads', 'beta'],
  ],
  [
    'system.debugRaw',
    queryKeys.system.debugRaw(providerId, accountId),
    ['system', 'debug-raw', providerId, accountId],
  ],
  ['fleet.all', queryKeys.fleet.all, ['fleet']],
  ['fleet.sidecars', queryKeys.fleet.sidecars, ['fleet', 'sidecars']],
  [
    'fleet.sources',
    queryKeys.fleet.sources(sidecarId),
    ['fleet', 'sources', sidecarId],
  ],
  [
    'fleet.untaggedCredentials',
    queryKeys.fleet.untaggedCredentials('all'),
    ['fleet', 'untagged_credentials', 'all'],
  ],
  [
    'fleet.credentialTags',
    queryKeys.fleet.credentialTags,
    ['fleet', 'credential_tags'],
  ],
  [
    'fleet.claudeOrganizations',
    queryKeys.fleet.claudeOrganizations(providerId, 'source-d'),
    ['fleet', 'claude-organizations', providerId, 'source-d'],
  ],
  [
    'fleet.adoptPreview',
    queryKeys.fleet.adoptPreview('device-1', 'legacy-2'),
    ['fleet', 'adopt-preview', 'device-1', 'legacy-2'],
  ],
  [
    'fleet.pendingUsageSessions',
    queryKeys.fleet.pendingUsageSessions,
    ['fleet', 'pending_usage_sessions'],
  ],
  [
    'fleet.pendingUsageSessionsPage',
    queryKeys.fleet.pendingUsageSessionsPage(20, { sidecar_id: sidecarId }),
    ['fleet', 'pending_usage_sessions', 20, { sidecar_id: sidecarId }],
  ],
  [
    'fleet.pendingUsageEvents',
    queryKeys.fleet.pendingUsageEvents,
    ['fleet', 'pending_usage_events'],
  ],
  ['usage.all', queryKeys.usage.all, ['usage']],
  ['usage.fleet', queryKeys.usage.fleet, ['usage', 'fleet']],
  ['usage.forecast', queryKeys.usage.forecast, ['usage', 'forecast']],
  [
    'usage.costForecast',
    queryKeys.usage.costForecast(true),
    ['usage', 'cost-forecast', true],
  ],
  [
    'usage.cumulativeMonth',
    queryKeys.usage.cumulativeMonth,
    ['usage', 'cumulative', 'month'],
  ],
  ['usage.anomalies', queryKeys.usage.anomalies, ['usage', 'anomalies']],
  [
    'usage.archivedProviders',
    queryKeys.usage.archivedProviders,
    ['usage', 'archived-providers'],
  ],
  ['usage.sources', queryKeys.usage.sources, ['usage', 'sources']],
  [
    'usage.overallChart',
    queryKeys.usage.overallChart(params, 'cost', sidecarId),
    ['usage', 'overall-chart', params, 'cost', sidecarId],
  ],
  [
    'usage.topModels',
    queryKeys.usage.topModels('tokens', params, false, sidecarId),
    ['usage', 'top-models', 'tokens', params, false, sidecarId],
  ],
  [
    'usage.globalStats',
    queryKeys.usage.globalStats(sidecarId, true),
    ['usage', 'global-stats', sidecarId, true],
  ],
  [
    'usage.topProjects',
    queryKeys.usage.topProjects('tokens', false, params, undefined, sidecarId),
    ['usage', 'top-projects', 'tokens', false, params, null, sidecarId],
  ],
  [
    'usage.topTools',
    queryKeys.usage.topTools(params, sidecarId),
    ['usage', 'top-tools', params, sidecarId],
  ],
  [
    'usage.topSessions',
    queryKeys.usage.topSessions('tokens', params, true, sidecarId),
    ['usage', 'top-sessions', 'tokens', params, true, sidecarId],
  ],
  [
    'usage.topHosts',
    queryKeys.usage.topHosts('cost', params, false, sidecarId),
    ['usage', 'top-hosts', 'cost', params, false, sidecarId],
  ],
  [
    'usage.quotaEconomics',
    queryKeys.usage.quotaEconomics(params),
    ['usage', 'quota-economics', params],
  ],
  [
    'usage.historyChart',
    queryKeys.usage.historyChart(providerId, accountId, params, tz, 'percent'),
    ['usage', 'history-chart', providerId, accountId, params, tz, 'percent'],
  ],
  [
    'usage.historyDeltas',
    queryKeys.usage.historyDeltas(params, tz, providerId, accountId, sidecarId),
    ['usage', 'history-deltas', params, tz, providerId, accountId, sidecarId],
  ],
  [
    'usage.historyWindows',
    queryKeys.usage.historyWindows(scope, 2),
    ['usage', 'history-windows', ...scope, 2],
  ],
  [
    'usage.windowDetail',
    queryKeys.usage.windowDetail(providerId, accountId, 'five_hour', '2026-01-01T00:00:00Z'),
    [
      'usage',
      'window-detail',
      providerId,
      accountId,
      'five_hour',
      '2026-01-01T00:00:00Z',
    ],
  ],
  [
    'usage.providerForecast',
    queryKeys.usage.providerForecast(providerId, accountId),
    ['usage', 'forecast', providerId, accountId, 'series'],
  ],
  [
    'usage.providerCumulative',
    queryKeys.usage.providerCumulative(providerId, accountId, sidecarId),
    ['usage', 'cumulative', providerId, accountId, sidecarId],
  ],
  [
    'usage.providerCumulativeMonth',
    queryKeys.usage.providerCumulativeMonth(providerId, accountId, '2026-01', sidecarId),
    ['usage', 'cumulative', providerId, accountId, 'month', '2026-01', sidecarId],
  ],
  [
    'usage.providerCumulativeRange',
    queryKeys.usage.providerCumulativeRange(providerId, accountId, rangeKey, sidecarId),
    [
      'usage',
      'cumulative',
      providerId,
      accountId,
      'range',
      ...rangeKey,
      sidecarId,
    ],
  ],
  [
    'usage.providerEventRange',
    queryKeys.usage.providerEventRange(providerId, accountId, sidecarId),
    ['usage', 'events', 'range', providerId, accountId, sidecarId],
  ],
  [
    'usage.providerEventsPage',
    queryKeys.usage.providerEventsPage(providerId, accountId, rangeKey, sidecarId, 2, 50),
    ['usage', 'events', providerId, accountId, ...rangeKey, sidecarId, 2, 50],
  ],
  [
    'usage.providerHeatmap',
    queryKeys.usage.providerHeatmap(providerId, accountId, tz, rangeKey, sidecarId, true),
    ['usage', 'heatmap', providerId, accountId, tz, rangeKey, sidecarId, true],
  ],
  [
    'usage.providerSessions',
    queryKeys.usage.providerSessions(providerId, accountId, rangeKey, sidecarId),
    ['usage', 'sessions', providerId, accountId, rangeKey, sidecarId],
  ],
  [
    'usage.providerRecentSessions',
    queryKeys.usage.providerRecentSessions(providerId, accountId, undefined, undefined),
    ['usage', 'sessions', 'recent', providerId, accountId, null, null],
  ],
  [
    'usage.sessionsPage',
    queryKeys.usage.sessionsPage(
      providerId,
      accountId,
      rangeKey,
      'project-x',
      'model-x',
      'main',
      true,
      'recent',
      'desc',
      3,
      25,
      sidecarId,
    ),
    [
      'usage',
      'sessions-page',
      providerId,
      accountId,
      ...rangeKey,
      'project-x',
      'model-x',
      'main',
      true,
      'recent',
      'desc',
      3,
      25,
      sidecarId,
    ],
  ],
  [
    'usage.projects',
    queryKeys.usage.projects(providerId, rangeKey, sidecarId),
    ['usage', 'projects', providerId, rangeKey, sidecarId],
  ],
  [
    'usage.sessionOptions',
    queryKeys.usage.sessionOptions(
      'model',
      providerId,
      accountId,
      rangeKey,
      sidecarId,
      'search-q',
      'project-x',
    ),
    [
      'usage',
      'session-options',
      'model',
      providerId,
      accountId,
      rangeKey,
      sidecarId,
      'search-q',
      'project-x',
    ],
  ],
  [
    'usage.windowHistory',
    queryKeys.usage.windowHistory(providerId, accountId, 'five_hour', 'model-x', 'default'),
    [
      'usage',
      'window-history',
      providerId,
      accountId,
      'five_hour',
      'model-x',
      'default',
    ],
  ],
  [
    'usage.providerHistoryChart',
    queryKeys.usage.providerHistoryChart(providerId, accountId, 14, 'tokens', rangeKey, sidecarId),
    ['usage', 'history-chart', providerId, accountId, 14, 'tokens', rangeKey, sidecarId],
  ],
  [
    'usage.providerSourceApps',
    queryKeys.usage.providerSourceApps(providerId, accountId, undefined, undefined),
    ['usage', 'source-apps', providerId, accountId, null, null],
  ],
  [
    'usage.providerAnomalies',
    queryKeys.usage.providerAnomalies(providerId, accountId, sidecarId),
    ['usage', 'anomalies', providerId, accountId, sidecarId],
  ],
  [
    'usage.providerCostForecast',
    queryKeys.usage.providerCostForecast(providerId, accountId, true),
    ['usage', 'cost-forecast', providerId, accountId, true],
  ],
  [
    'usage.providerErrors',
    queryKeys.usage.providerErrors(providerId, accountId),
    ['usage', 'events', 'errors', providerId, accountId],
  ],
  ['githubOAuthStatus', queryKeys.githubOAuthStatus, ['github-oauth-status']],
];

describe('queryKeys', () => {
  it.each(keyCases)('keeps the %s key shape stable', (_name, actual, expected) => {
    expect(actual).toEqual(expected);
  });
});

describe('query invalidation helpers', () => {
  it.each([
    ['credential inventory', invalidateCredentialInventory, ['system', 'credentials']],
    ['provider configs', invalidateProviderConfigs, ['system', 'provider-configs']],
    ['sidecars', invalidateSidecars, ['fleet', 'sidecars']],
    ['fleet', invalidateFleet, ['fleet']],
    ['usage', invalidateUsage, ['usage']],
  ] as const)('invalidates %s', (_name, invalidate, queryKey) => {
    const client = new QueryClient();
    const spy = vi.spyOn(client, 'invalidateQueries');

    void invalidate(client);

    expect(spy).toHaveBeenCalledWith({ queryKey });
  });
});
