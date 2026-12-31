import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import {
  CREDENTIAL_MUTES_KEY,
  credentialMuteKey,
  readCredentialMutes,
  reconcileCredentialMutes,
  setCredentialMuted,
  writeCredentialMutes,
} from './credentialMute';
import { fetchCredentialInventory } from '@/api/endpoints';
import { loadCredentialInventory } from '@/features/settings/sections/credentials/queries';
import { inventoryWith, source } from '@/features/settings/sections/credentials/testData';

vi.mock('@/api/endpoints');

describe('credentialMute', () => {
  beforeEach(() => writeCredentialMutes(new Set()));
  afterEach(() => vi.restoreAllMocks());

  it('round-trips account ids containing delimiters, without collisions', () => {
    const a = source({ account_id: 'org::a', source_id: 'b' });
    const b = source({ account_id: 'org', source_id: 'a::b' });
    expect(credentialMuteKey(a)).not.toBe(credentialMuteKey(b));
    setCredentialMuted(a, true);
    expect(readCredentialMutes()).toEqual(new Set([credentialMuteKey(a)]));
    expect(JSON.parse(localStorage.getItem(CREDENTIAL_MUTES_KEY) ?? '')).toEqual([
      credentialMuteKey(a),
    ]);
    setCredentialMuted(a, false);
    expect(readCredentialMutes().size).toBe(0);
  });

  it.each(['not json', '{"a":1}'])('reads %s as nothing muted', (stored) => {
    localStorage.setItem(CREDENTIAL_MUTES_KEY, stored);
    expect(readCredentialMutes().size).toBe(0);
  });

  it('keeps a mute for the session when storage throws', () => {
    vi.spyOn(Storage.prototype, 'getItem').mockImplementation(() => {
      throw new Error('blocked');
    });
    vi.spyOn(Storage.prototype, 'setItem').mockImplementation(() => {
      throw new Error('quota');
    });
    expect(readCredentialMutes().size).toBe(0);
    expect(() => setCredentialMuted(source(), true)).not.toThrow();
    expect(readCredentialMutes()).toEqual(new Set([credentialMuteKey(source())]));
  });

  it('forgets sources that recovered or vanished, and keeps every other status', () => {
    const kept = ['expired', 'expiring', 'invalid', 'failing', 'stale', 'unknown'].map((status) =>
      source({ source_id: status, status }),
    );
    const recovered = source({ source_id: 'valid', status: 'valid' });
    const gone = source({ source_id: 'gone' });
    for (const s of [...kept, recovered, gone]) setCredentialMuted(s, true);
    const identity = { provider_id: 'gemini', account_id: 'alice@example.com' };

    reconcileCredentialMutes(inventoryWith([...kept, recovered], identity));

    expect(readCredentialMutes()).toEqual(new Set(kept.map(credentialMuteKey)));
  });
});

describe('loadCredentialInventory', () => {
  it('prunes mutes for recovered sources as the inventory resolves', async () => {
    const recovered = source({ status: 'valid' });
    setCredentialMuted(recovered, true);
    const inventory = inventoryWith([recovered], {
      provider_id: recovered.provider_id,
      account_id: recovered.account_id,
    });
    vi.mocked(fetchCredentialInventory).mockResolvedValue(inventory);

    await expect(loadCredentialInventory()).resolves.toBe(inventory);
    expect(readCredentialMutes().size).toBe(0);
  });
});
