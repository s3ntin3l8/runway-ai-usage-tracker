import { describe, expect, it } from 'vitest';
import {
  accountConfigProviderIdForUsage,
  isBillingProviderUnknown,
  isPassThroughProvider,
  relatedAccountProviderIds,
} from './providerAccountAliases';

describe('accountConfigProviderIdForUsage', () => {
  it.each(['opencode-free', 'opencode-zen', 'hermes-auto'])('maps %s to the shared OpenCode config', (providerId) => {
    expect(accountConfigProviderIdForUsage(providerId)).toBe('opencode');
  });

  it.each(['hermes-xai-oauth', 'xai-oauth', 'xai-api'])('maps %s to xai config', (providerId) => {
    expect(accountConfigProviderIdForUsage(providerId)).toBe('xai');
  });

  it('preserves provider IDs without a shared config alias', () => {
    expect(accountConfigProviderIdForUsage('opencode')).toBe('opencode');
    expect(accountConfigProviderIdForUsage('xai')).toBe('xai');
  });
});

describe('relatedAccountProviderIds', () => {
  it('lets Gemini usage be assigned to Antigravity accounts', () => {
    expect(relatedAccountProviderIds('gemini')).toEqual(['antigravity']);
  });

  it('has no related providers by default', () => {
    expect(relatedAccountProviderIds('xai')).toEqual([]);
  });
});

describe('pass-through providers', () => {
  it.each(['hermes', 'hermes-custom', 'hermes-auto'])('%s is a pass-through id', (providerId) => {
    expect(isPassThroughProvider(providerId)).toBe(true);
  });

  it.each(['hermes', 'hermes-custom'])('does not know who billed %s', (providerId) => {
    expect(isBillingProviderUnknown(providerId)).toBe(true);
  });

  it.each(['hermes-auto', 'hermes-xai-oauth', 'opencode', 'xai'])('knows who billed %s', (providerId) => {
    expect(isBillingProviderUnknown(providerId)).toBe(false);
  });
});
