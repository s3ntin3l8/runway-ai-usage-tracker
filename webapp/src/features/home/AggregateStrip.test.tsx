import { screen, within } from '@testing-library/react';
import type { CostForecastResponse, PreviousMonth } from '@/api/types';
import { renderWithProviders } from '@/test/utils';
import { AggregateStrip } from './AggregateStrip';

const previousMonth = (o: Partial<PreviousMonth> = {}): PreviousMonth => ({
  month: '2026-09',
  total: 326.95,
  compared_days: 14,
  cost: 95,
  previous_cost: 100,
  tokens: 1200,
  previous_tokens: 1000,
  ...o,
});

const provider = (provider_id: string, account_id: string, usd: number) => ({
  provider_id,
  account_id,
  current_month_to_date: usd,
  daily_burn_avg_7d: 1,
  projected_eom: usd,
});

const show = (o: Partial<CostForecastResponse> = {}) =>
  renderWithProviders(
    <AggregateStrip
      cost={{
        as_of: '2026-10-15T10:00:00+00:00',
        current_month_to_date: 100,
        daily_burn_avg_7d: 5,
        projected_eom: 180,
        days_in_month: 31,
        day_of_month: 15,
        days_remaining: 16,
        by_provider: [],
        previous_month: previousMonth(),
        ...o,
      }}
      cumulative={undefined}
      billingType="subscription"
      providerNames={new Map([['claude', 'Claude']])}
      costLoading={false}
      tokensLoading={false}
    />,
  );

describe('AggregateStrip', () => {
  it('compares cost and tokens over the same completed days', () => {
    show();
    expect(screen.getByText('1–14 Oct: 5% below Sep')).toBeInTheDocument();
    expect(screen.getByText('1–14 Oct: 20% above Sep')).toBeInTheDocument();
    expect(screen.getByText('Projected for October')).toBeInTheDocument();
    expect(screen.getByText('September: $326.95')).toBeInTheDocument();
  });

  it('says so when both months are level, and names a single day as one', () => {
    show({ previous_month: previousMonth({ compared_days: 1, cost: 100.2 }) });
    expect(screen.getByText('1 Oct: same as Sep')).toBeInTheDocument();
  });

  it.each([
    ['on the 1st', previousMonth({ compared_days: 0, cost: 0, tokens: 0 })],
    ['after a month without usage', previousMonth({ previous_cost: 0, previous_tokens: 0 })],
    ['when last month is not fully tracked', null],
    ['with an older server', undefined],
  ])('leaves the comparison out %s', (_name, previous_month) => {
    show({ previous_month });
    expect(screen.queryByText(/Oct:/)).not.toBeInTheDocument();
  });

  it('lists the two most expensive providers, their accounts added up', () => {
    show({
      by_provider: [
        provider('gemini', 'default', 5),
        provider('chatgpt', 'default', 40),
        provider('claude', 'a', 30),
        provider('claude', 'b', 25),
      ],
    });
    const rows = within(screen.getByRole('list')).getAllByRole('listitem');
    expect(rows.map((row) => row.textContent)).toEqual([
      expect.stringContaining('Claude$55.00'),
      expect.stringContaining('chatgpt$40.00'),
    ]);
  });
});
