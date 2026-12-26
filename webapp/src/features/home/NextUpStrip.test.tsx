import { screen, within } from '@testing-library/react';
import type { FleetEntry, LimitCard } from '@/api/types';
import { renderWithProviders } from '@/test/utils';
import { NextUpStrip } from './NextUpStrip';
import { buildRiskItems } from './risk';

const account = (
  provider_id: string,
  pct_used: number,
  o: Partial<FleetEntry> = {},
): FleetEntry => ({
  provider_id,
  account_id: 'default',
  critical_gauge: {
    service_name: provider_id,
    window_type: 'weekly',
    pct_used,
    reset_at: new Date(Date.now() + 28.5 * 3_600_000).toISOString(),
  } satisfies LimitCard,
  secondary_limits: [],
  ...o,
});

const names = new Map([
  ['calm', 'Calm AI'],
  ['tight', 'Tight AI'],
]);
const show = (...fleet: FleetEntry[]) =>
  renderWithProviders(<NextUpStrip items={buildRiskItems(fleet, [])} providerNames={names} />);

describe('NextUpStrip', () => {
  it('says what has room and what frees up, each linking to its provider', () => {
    show(account('tight', 92), account('calm', 12));
    const room = within(screen.getByRole('list', { name: 'Most room right now' }));
    expect(room.getByRole('link', { name: /Calm AI.*12% used/ })).toHaveAttribute(
      'href',
      '/provider/calm',
    );
    const next = within(screen.getByRole('list', { name: 'Frees up next' }));
    expect(next.getByRole('link', { name: /Tight AI/ })).toHaveTextContent('Weekly' + 'in 1d 4h');
  });

  it('names the account when the provider has several', () => {
    show(
      account('calm', 12, { account_id: 'a@example.com' }),
      account('calm', 92, { account_id: 'b@example.com' }),
    );
    expect(screen.getByRole('link', { name: /a@example\.com/ })).toHaveAttribute(
      'href',
      '/provider/calm?account=a%40example.com',
    );
  });

  it('waits for the forecast before it recommends anything', () => {
    renderWithProviders(
      <NextUpStrip
        items={buildRiskItems([account('tight', 92), account('calm', 12)], [])}
        providerNames={names}
        loading
      />,
    );
    expect(screen.queryByText('Calm AI')).not.toBeInTheDocument();
  });

  it('leaves out a group without entries', () => {
    show(account('calm', 12), account('other', 20));
    expect(screen.getByRole('list', { name: 'Most room right now' })).toBeInTheDocument();
    expect(screen.queryByText('Frees up next')).not.toBeInTheDocument();
  });

  it('is absent for a single account, and when there is nothing to say', () => {
    const { unmount } = show(account('calm', 12));
    expect(screen.queryByRole('region', { name: 'Next up' })).not.toBeInTheDocument();
    unmount();
    show(account('calm', 100), account('tight', 100));
    expect(screen.queryByRole('region', { name: 'Next up' })).not.toBeInTheDocument();
  });
});
