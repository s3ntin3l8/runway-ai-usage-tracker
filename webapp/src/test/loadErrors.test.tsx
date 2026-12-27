// A failed request is not an empty result: every panel below must show an error
// with a retry, never its empty text or a zero total.

import type { ReactElement } from 'react';
import { screen, waitFor } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import * as api from '@/api/endpoints';
import { ThemeProvider } from '@/hooks/useTheme';
import { UntaggedCredentialsDialog } from '@/features/fleet/UntaggedCredentialsDialog';
import { OverallChartCard } from '@/features/insights/OverallChartCard';
import { ActivityTab } from '@/features/provider/ActivityTab';
import { CostOutlookCard } from '@/features/provider/CostOutlookCard';
import { CostTab } from '@/features/provider/CostTab';
import { EventsTab } from '@/features/provider/EventsTab';
import { ForecastTab } from '@/features/provider/ForecastTab';
import { OverviewTab } from '@/features/provider/OverviewTab';
import { ProviderAnomalies } from '@/features/provider/ProviderAnomalies';
import { ProviderTrendCard } from '@/features/provider/ProviderTrendCard';
import { RecentSessions } from '@/features/provider/RecentSessions';
import { SessionsBrowser } from '@/features/provider/SessionsBrowser';
import { currentPeriod, fleetEntry } from '@/features/provider/test-fixtures';
import { NeedsMappingView } from '@/features/settings/sections/credentials/NeedsMappingView';
import { ProvidersSectionV2 } from '@/features/settings/sections/providersSection/ProvidersSectionV2';
import { useProviders } from '@/features/settings/sections/providersSection/useProviders';
import { WebhooksSection } from '@/features/settings/sections/WebhooksSection';
import { renderWithProviders } from './utils';

vi.mock('@/api/endpoints');

const account = { providerId: 'anthropic', accountId: 'me@example.com' };
const scope = currentPeriod();

function Providers() {
  return <ProvidersSectionV2 {...useProviders()} />;
}

// [name, element, the empty text or zero total that must not appear]
const cases: [string, ReactElement, RegExp][] = [
  ['providers', <Providers />, /no providers configured/i],
  ['webhooks', <WebhooksSection />, /no alerts configured/i],
  ['mapping', <NeedsMappingView pendingUsageEvents={0} />, /every credential has an account/i],
  [
    'untagged dialog',
    <UntaggedCredentialsDialog open onClose={() => {}} />,
    /no credentials waiting/i,
  ],
  ['events', <EventsTab {...account} scope={scope} active />, /no events in/i],
  ['sessions', <SessionsBrowser {...account} scope={scope} active />, /no sessions in/i],
  ['overall chart and totals', <OverallChartCard range={{ days: 7 }} />, /no usage|\$0\.00/i],
  ['anomalies', <ProviderAnomalies {...account} />, /no anomalies/i],
  ['cost', <CostTab {...account} scope={scope} />, /no cost data|\$0\.00|—/i],
  [
    'activity',
    <ActivityTab {...account} scope={scope} />,
    /no usage recorded|no per-model|no event activity|no sessions recorded|no data in/i,
  ],
  ['recent sessions', <RecentSessions {...account} />, /no sessions yet/i],
  ['trend', <ProviderTrendCard {...account} metric="tokens" title="Trend" />, /no data in/i],
  [
    'forecast',
    <ForecastTab {...account} entry={fleetEntry()} />,
    /no forecast available|no closed windows/i,
  ],
  ['cost outlook', <CostOutlookCard {...account} />, /no cost data/i],
  [
    'overview',
    <OverviewTab entry={fleetEntry()} scope={scope} />,
    /no usage in|no trajectory|no sessions yet|no data in|^0$/i,
  ],
];

beforeEach(() => {
  vi.clearAllMocks();
  for (const fn of Object.values(api)) {
    if (vi.isMockFunction(fn)) fn.mockRejectedValue(new Error('server down'));
  }
});

it.each(cases)('%s shows an error, not an empty result', async (_name, element, empty) => {
  renderWithProviders(<ThemeProvider>{element}</ThemeProvider>);
  const retries = await screen.findAllByRole('button', { name: 'Retry' });
  // Let every other request on the panel settle before looking for empty text.
  await waitFor(() => expect(document.querySelector('.animate-pulse')).toBeNull());
  expect(screen.getAllByText('server down').length).toBeGreaterThan(0);
  expect(screen.queryByText(empty)).not.toBeInTheDocument();

  const calls = () =>
    Object.values(api).reduce((n, fn) => n + (vi.isMockFunction(fn) ? fn.mock.calls.length : 0), 0);
  const before = calls();
  await userEvent.click(retries[0]);
  await waitFor(() => expect(calls()).toBeGreaterThan(before));
});

it('keeps what is on screen when a refetch fails', async () => {
  vi.mocked(api.fetchWebhooks).mockResolvedValueOnce({ webhooks: [] });
  const { client } = renderWithProviders(<WebhooksSection />);
  expect(await screen.findByText('No alerts configured')).toBeInTheDocument();

  await client.refetchQueries({ queryKey: ['system', 'webhooks'] });

  expect(screen.getByText('No alerts configured')).toBeInTheDocument();
  expect(screen.queryByRole('button', { name: 'Retry' })).not.toBeInTheDocument();
});
