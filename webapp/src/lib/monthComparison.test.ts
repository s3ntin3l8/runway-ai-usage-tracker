import type { PreviousMonth } from '@/api/types';
import { projectedChange, sameDaysChange } from './monthComparison';

const previous = (o: Partial<PreviousMonth> = {}): PreviousMonth => ({
  month: '2026-09',
  total: 200,
  compared_days: 14,
  cost: 95,
  previous_cost: 100,
  tokens: 1200,
  previous_tokens: 1000,
  ...o,
});

describe('sameDaysChange', () => {
  it('compares the chosen metric over the completed days', () => {
    const against = 'vs 1–14 Sep';
    expect(sameDaysChange(previous(), 'cost')).toEqual({
      direction: 'down',
      amount: '5%',
      against,
    });
    expect(sameDaysChange(previous(), 'tokens')).toEqual({
      direction: 'up',
      amount: '20%',
      against,
    });
  });

  it('has nothing to say without days or usage to compare with', () => {
    expect(sameDaysChange(null, 'cost')).toBeNull();
    expect(sameDaysChange(previous({ compared_days: 0 }), 'cost')).toBeNull();
    expect(sameDaysChange(previous({ previous_cost: 0 }), 'cost')).toBeNull();
  });
});

describe('projectedChange', () => {
  it('compares with the whole of last month', () => {
    expect(projectedChange(previous(), 300)).toEqual({
      direction: 'up',
      amount: '50%',
      against: 'vs $200.00 in September',
    });
  });

  it('has nothing to say after a month without cost', () => {
    expect(projectedChange(previous({ total: 0 }), 300)).toBeNull();
    expect(projectedChange(undefined, 300)).toBeNull();
  });
});
