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

const show = (o: Partial<CostForecastResponse> = {}, tokenMonth = '2026-10') =>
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
      cumulative={{
        cumulative: [],
        current_month_key: `month_${tokenMonth}`,
        current_year_key: 'year_2026',
        generated_at: '2026-10-15T10:00:00+00:00',
      }}
      billingType="subscription"
      providerNames={new Map([['claude', 'Claude']])}
      costLoading={false}
      tokensLoading={false}
    />,
  );

const tile = (label: string) => screen.getByText(label).parentElement;

describe('AggregateStrip', () => {
  it('compares cost and tokens over the same completed days', () => {
    show();
    expect(tile('Estimated cost this month')).toHaveTextContent('$100.00↓ down 5%vs 1–14 Sep');
    expect(tile('Tokens this month')).toHaveTextContent('↑ up 20%vs 1–14 Sep');
  });

  it('sets the projection against the whole of last month', () => {
    show();
    expect(tile('Projected for October')).toHaveTextContent(
      '$180.00↓ down 45%vs $326.95 in September · 16d left',
    );
  });

  it('says so when both months are level, and names a single day as one', () => {
    show({ previous_month: previousMonth({ compared_days: 1, cost: 100.2 }) });
    expect(tile('Estimated cost this month')).toHaveTextContent('$100.00samevs 1 Sep');
  });

  it.each([
    ['on the 1st', previousMonth({ compared_days: 0, cost: 0, tokens: 0 })],
    ['after a month without usage', previousMonth({ previous_cost: 0, previous_tokens: 0 })],
    ['when last month is not fully tracked', null],
    ['with an older server', undefined],
  ])('leaves the comparison out %s', (_name, previous_month) => {
    show({ previous_month });
    expect(tile('Estimated cost this month')).not.toHaveTextContent('vs');
    expect(tile('Tokens this month')).not.toHaveTextContent('vs');
  });

  it('caps the comparison after a nearly empty month', () => {
    show({ previous_month: previousMonth({ cost: 50, previous_cost: 0.01 }) });
    expect(tile('Estimated cost this month')).toHaveTextContent('up over 10×vs 1–14 Sep');
  });

  it('leaves out the token comparison while the calendars name different months', () => {
    show({}, '2026-11');
    expect(tile('Estimated cost this month')).toHaveTextContent('vs 1–14 Sep');
    expect(tile('Tokens this month')).not.toHaveTextContent('vs');
  });

  it('does not report zero cost when the request failed', () => {
    renderWithProviders(
      <AggregateStrip
        cost={undefined}
        cumulative={undefined}
        billingType="subscription"
        providerNames={new Map()}
        costLoading={false}
        tokensLoading={false}
      />,
    );
    expect(screen.queryByText('No cost this month yet')).not.toBeInTheDocument();
    expect(screen.getByText('Cost by provider').parentElement).toHaveTextContent('—');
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
    expect(screen.getByText('Top 2 of 3 providers')).toBeInTheDocument();
    const rows = within(screen.getByRole('list')).getAllByRole('listitem');
    expect(rows.map((row) => row.textContent)).toEqual([
      expect.stringContaining('Claude$55.00'),
      expect.stringContaining('chatgpt$40.00'),
    ]);
  });
});
