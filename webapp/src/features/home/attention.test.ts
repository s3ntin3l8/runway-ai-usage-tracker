import type { AnomalyEntry, DataHealthReport } from '@/api/types';
import { ATTENTION_TONES, CRITICAL_KINDS, classifyAttention, undismissedCritical } from './attention';
import { fleetEntry } from './attentionTestData';

const anomaly = { provider_id: 'ollama', account_id: 'default', model_id: 'm' } as AnomalyEntry;
const dataHealth = {
  scanning: false,
  checks: [{ check_id: 'alert_channels', severity: 'error', total_count: 1 }],
} as DataHealthReport;

describe('attention classification', () => {
  it('splits the seven kinds into four critical and three warning', () => {
    expect(CRITICAL_KINDS).toEqual(['collection', 'unmapped', 'source-blocked', 'credentials']);
    expect(Object.keys(ATTENTION_TONES)).toHaveLength(7);
  });

  it('counts only critical kinds', () => {
    const { kinds } = classifyAttention({ anomalies: [anomaly], dataHealth });
    expect(kinds.anomalies.active).toBe(true);
    expect(kinds['alert-channel'].active).toBe(true);
    expect(undismissedCritical(kinds, () => null)).toEqual([]);
  });

  it('suppresses a kind only while its current fingerprint is dismissed', () => {
    const { kinds } = classifyAttention({ fleet: [fleetEntry(true)] });
    expect(kinds.collection.fingerprint).toBe('ollama/default');
    expect(undismissedCritical(kinds, () => null)).toEqual(['collection']);
    expect(undismissedCritical(kinds, () => 'ollama/default')).toEqual([]);
    expect(undismissedCritical(kinds, () => 'ollama/other')).toEqual(['collection']);
  });

  it('does not read missing data as a loaded, resolved condition', () => {
    const { kinds } = classifyAttention({});
    expect(Object.values(kinds).some((k) => k.active || k.loaded)).toBe(false);
  });
});
