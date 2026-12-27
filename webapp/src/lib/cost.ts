// The one definition of a bucket's cost, with and without cache, so the donut,
// the Cost tab and the session views give the same figure for the same bucket.

type CostBucket = {
  cost_usd?: number;
  // Priced cache cost: the combined field, or its two parts.
  cost_cache?: number;
  cost_cache_read?: number;
  cost_cache_create?: number;
};

export function cacheCost(b: CostBucket): number {
  return b.cost_cache ?? (b.cost_cache_read ?? 0) + (b.cost_cache_create ?? 0);
}

// Excluding cache is the total less the priced cache cost. The total can be a
// provider-reported amount and the cache cost is our own estimate, so the
// result is clamped at 0.
export function bucketCost(b: CostBucket, excludeCache = false): number {
  const total = b.cost_usd ?? 0;
  return excludeCache ? Math.max(0, total - cacheCost(b)) : total;
}
