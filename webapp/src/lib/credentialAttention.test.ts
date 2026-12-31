import { describe, expect, it } from 'vitest';
import { credentialsNeedingAttention } from './credentialAttention';
import { credentialMuteKey } from './credentialMute';
import { account, inventory, inventoryWith, source } from '@/features/settings/sections/credentials/testData';

const inv = (sources: ReturnType<typeof source>[], accountId = 'alice@example.com', label: string | null = null) =>
  inventory({
    providers: [
      {
        provider_id: 'gemini',
        name: 'Gemini',
        accounts: [account(sources, { account_id: accountId, account_label: label })],
      },
    ],
  });

describe('credentialsNeedingAttention', () => {
  it('returns nothing without an inventory (a non-admin 403)', () => {
    expect(credentialsNeedingAttention(undefined)).toEqual([]);
  });

  it.each(['expired', 'expiring', 'invalid', 'failing'])('flags a %s credential', (status) => {
    expect(credentialsNeedingAttention(inv([source({ status })]))).toEqual([
      {
        provider: 'gemini',
        accountId: 'alice@example.com',
        sourceId: 'sidecar:a',
        accountName: 'alice@example.com',
        status,
      },
    ]);
  });

  it.each(['valid', 'stale', 'unknown'])('ignores a %s credential', (status) => {
    expect(credentialsNeedingAttention(inv([source({ status })]))).toEqual([]);
  });

  it('ignores a redundant, disabled or unused credential', () => {
    const dead = { status: 'expired' };
    expect(credentialsNeedingAttention(inv([source({ ...dead, redundant: true })]))).toEqual([]);
    expect(credentialsNeedingAttention(inv([source({ ...dead, enabled: false })]))).toEqual([]);
    expect(
      credentialsNeedingAttention(inv([source({ ...dead, unused_reason: 'shadowed_by_config_key' })])),
    ).toEqual([]);
  });

  it.each([{ archived: true }, { enabled: false }])(
    'ignores every credential of an account with %o',
    (state) => {
      const dead = [source({ status: 'expired' }), source({ source_id: 'sidecar:b', status: 'failing' })];
      expect(credentialsNeedingAttention(inventoryWith(dead, state))).toEqual([]);
    },
  );

  it('skips muted sources and keeps the other unhealthy ones', () => {
    const muted = source({ status: 'expired' });
    const other = source({ source_id: 'sidecar:b', status: 'failing' });
    const result = credentialsNeedingAttention(
      inventoryWith([muted, other], {
        provider_id: muted.provider_id,
        account_id: muted.account_id,
      }),
      new Set([credentialMuteKey(muted)]),
    );
    expect(result.map((c) => c.sourceId)).toEqual(['sidecar:b']);
  });

  it('flags an enabled account, also from a server that sends neither flag', () => {
    const dead = [source({ status: 'expired' })];
    expect(credentialsNeedingAttention(inventoryWith(dead))).toHaveLength(1);
    expect(
      credentialsNeedingAttention(inventoryWith(dead, { archived: undefined, enabled: undefined })),
    ).toHaveLength(1);
  });

  it('names the account: label, server environment, default account, else the masked id', () => {
    const dead = { status: 'invalid' };
    expect(credentialsNeedingAttention(inv([source(dead)], 'a@x.com', ' Work '))[0].accountName).toBe('Work');
    expect(
      credentialsNeedingAttention(inv([source({ ...dead, origin_kind: 'server' })], 'default'))[0].accountName,
    ).toBe('Server environment');
    expect(credentialsNeedingAttention(inv([source(dead)], 'default'))[0].accountName).toBe('Default account');
    const hash = '72ca8b0011223344556677889900aabbccddeeff00112233445566778899a9f5'; // pragma: allowlist secret
    expect(credentialsNeedingAttention(inv([source(dead)], hash))[0].accountName).toBe('72ca8b00…a9f5');
  });
});
