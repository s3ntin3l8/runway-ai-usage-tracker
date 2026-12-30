import { QueryClient } from '@tanstack/react-query';
import {
  invalidateCredentialInventory,
  invalidateFleet,
  invalidateProviderConfigs,
  invalidateSidecars,
  invalidateUsage,
  queryKeys,
} from './queryKeys';

describe('queryKeys', () => {
  it('keeps the shared cache shapes stable', () => {
    expect(queryKeys.system.credentials).toEqual(['system', 'credentials']);
    expect(queryKeys.system.providerConfigs).toEqual(['system', 'provider-configs']);
    expect(queryKeys.system.dashboardLayout).toEqual(['system', 'dashboard-layout']);
    expect(queryKeys.system.dataHealth).toEqual(['system', 'data-health']);
    expect(queryKeys.system.dataHealthJob('job-1')).toEqual([
      'system',
      'data-health',
      'job',
      'job-1',
    ]);
    expect(queryKeys.fleet.sidecars).toEqual(['fleet', 'sidecars']);
    expect(queryKeys.fleet.sources('device-1')).toEqual(['fleet', 'sources', 'device-1']);
    expect(queryKeys.fleet.untaggedCredentials('all')).toEqual([
      'fleet',
      'untagged_credentials',
      'all',
    ]);
    expect(queryKeys.fleet.pendingUsageSessions).toEqual(['fleet', 'pending_usage_sessions']);
    expect(queryKeys.fleet.pendingUsageSessionsPage(20, { sidecar_id: 's' })).toEqual([
      'fleet',
      'pending_usage_sessions',
      20,
      { sidecar_id: 's' },
    ]);
    expect(queryKeys.usage.all).toEqual(['usage']);
    expect(queryKeys.usage.costForecast(true)).toEqual(['usage', 'cost-forecast', true]);
    expect(queryKeys.usage.topProjects('tokens', false, { days: 7 }, undefined, 's')).toEqual([
      'usage',
      'top-projects',
      'tokens',
      false,
      { days: 7 },
      null,
      's',
    ]);
    expect(queryKeys.usage.providerRecentSessions('p', 'a', undefined, undefined)).toEqual([
      'usage',
      'sessions',
      'recent',
      'p',
      'a',
      null,
      null,
    ]);
    const scope = ['p', 'a', { days: 7 }, 'UTC'] as const;
    expect(queryKeys.usage.historyWindows(scope, 2)).toEqual([
      'usage',
      'history-windows',
      'p',
      'a',
      { days: 7 },
      'UTC',
      2,
    ]);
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
