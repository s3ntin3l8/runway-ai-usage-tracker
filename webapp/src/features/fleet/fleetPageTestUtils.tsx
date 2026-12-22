import type { Sidecar } from '@/api/types';
import * as api from '@/api/endpoints';

export const sidecar = (o: Partial<Sidecar> = {}): Sidecar => ({
  sidecar_id: 'laptop',
  hostname: 'laptop',
  last_seen: new Date().toISOString(),
  ingest_count: 10,
  error_count: 0,
  sidecar_version: '1.0.0',
  collection_enabled: true,
  ...o,
});

// Silence "Query data cannot be undefined" warnings from the new
// untagged-credentials query that the fleet page makes for the
// silent-listener banner (PR #288). Tests that want to exercise the
// banner explicitly mock fetchUntaggedCredentials.
export function setupFleetPageApiMocks() {
  vi.mocked(api.fetchUntaggedCredentials).mockResolvedValue({
    items: [],
    counts_by_sidecar: {},
  });
  vi.mocked(api.fetchSidecarDownloads).mockResolvedValue({
    channel: 'stable',
    release_url: 'https://example/releases',
    assets: [],
  });
}

export function resetFleetPageApiMocks() {
  vi.clearAllMocks();
  vi.mocked(api.fetchUntaggedCredentials).mockReset().mockResolvedValue({
    items: [],
    counts_by_sidecar: {},
  });
  vi.mocked(api.fetchProviderConfigs).mockReset().mockResolvedValue({ providers: [] });
  vi.mocked(api.fetchAppConfig).mockReset().mockResolvedValue({
    env_timezone: 'UTC',
  });
}
