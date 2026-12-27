import { bucketCost } from './cost';

describe('bucketCost', () => {
  it('returns cost_usd when not excluding cache', () => {
    expect(bucketCost({ cost_usd: 0.5 })).toBe(0.5);
  });

  it('drops the cache portion (clamped) when excluding cache', () => {
    expect(bucketCost({ cost_usd: 0.5, cost_cache_read: 0.2, cost_cache_create: 0.1 }, true)).toBeCloseTo(
      0.2,
    );
    expect(bucketCost({ cost_usd: 0.1, cost_cache_read: 0.5 }, true)).toBe(0);
  });

  it('treats a missing total or cache half as zero', () => {
    // No cost_usd and no cache → 0 either way.
    expect(bucketCost({}, true)).toBe(0);
    expect(bucketCost({})).toBe(0);
    // Only cost_cache_create present (read absent) still subtracts cleanly.
    expect(bucketCost({ cost_usd: 0.4, cost_cache_create: 0.1 }, true)).toBeCloseTo(0.3);
  });

  it('takes the combined cache field, as the cumulative rollups send it', () => {
    expect(bucketCost({ cost_usd: 9, cost_cache: 4 }, true)).toBe(5);
  });
});
