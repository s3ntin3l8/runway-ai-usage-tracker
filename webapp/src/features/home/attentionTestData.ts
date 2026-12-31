// Fixtures for the nav attention-marker tests: a query cache seeded as Home leaves it.

import type { CredentialInventory, FleetEntry } from '@/api/types';
import { inventoryWith } from '@/features/settings/sections/credentials/testData';
import { queryKeys } from '@/lib/queryKeys';
import { makeQueryClient } from '@/test/utils';

export const fleetEntry = (failing: boolean): FleetEntry => ({
  provider_id: 'ollama',
  account_id: 'default',
  critical_gauge: {
    service_name: 'Ollama',
    pct_used: 0,
    window_type: 'weekly',
    stale: failing,
    collection_failing: failing,
  },
  secondary_limits: [],
});

export function attentionClient({
  failing = false,
  warningOnly = false,
  credentials = inventoryWith([]),
}: {
  failing?: boolean;
  warningOnly?: boolean;
  credentials?: CredentialInventory;
} = {}) {
  const client = makeQueryClient();
  client.setQueryData(queryKeys.usage.fleet, { fleet: [fleetEntry(failing)] });
  client.setQueryData(queryKeys.system.credentials, credentials);
  if (warningOnly) {
    client.setQueryData(queryKeys.usage.anomalies, {
      anomalies: [
        { provider_id: 'ollama', account_id: 'default', model_id: 'm', z_score_tokens: 4 },
      ],
    });
  }
  return client;
}
