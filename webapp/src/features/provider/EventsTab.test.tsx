import { screen, waitFor } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { renderWithProviders } from '@/test/utils';
import { EventsTab } from './EventsTab';
import * as api from '@/api/endpoints';
import { currentPeriod, emptyEvents, eventsResponse, pastPeriod } from './test-fixtures';

vi.mock('@/api/endpoints');

describe('EventsTab', () => {
  beforeEach(() => vi.clearAllMocks());

  it('does not fetch while inactive', () => {
    renderWithProviders(
      <EventsTab
        providerId="anthropic"
        accountId="me@example.com"
        scope={currentPeriod()}
        active={false}
      />,
    );
    expect(api.fetchEvents).not.toHaveBeenCalled();
  });

  it('shows the empty state when no events this month', async () => {
    vi.mocked(api.fetchEvents).mockResolvedValue(emptyEvents());
    renderWithProviders(
      <EventsTab providerId="anthropic" accountId="me@example.com" scope={currentPeriod()} active />,
    );
    expect(await screen.findByText(/no events in/i)).toBeInTheDocument();
  });

  it('renders a page of events and the range counter', async () => {
    vi.mocked(api.fetchEvents).mockResolvedValue(eventsResponse(25, 60));
    renderWithProviders(
      <EventsTab providerId="anthropic" accountId="me@example.com" scope={currentPeriod()} active />,
    );
    expect(await screen.findByText(/^Events ·/)).toBeInTheDocument();
    expect(await screen.findByText(/showing 1–25 of 60/i)).toBeInTheDocument();
    // 25 data rows rendered.
    expect(screen.getAllByRole('row').length).toBeGreaterThan(25);
  });

  it('pages forward and back', async () => {
    vi.mocked(api.fetchEvents).mockResolvedValue(eventsResponse(25, 60));
    renderWithProviders(
      <EventsTab providerId="anthropic" accountId="me@example.com" scope={currentPeriod()} active />,
    );
    const next = await screen.findByRole('button', { name: /next page/i });
    expect(screen.getByRole('button', { name: /previous page/i })).toBeDisabled();

    await userEvent.click(next);
    await waitFor(() =>
      expect(api.fetchEvents).toHaveBeenCalledWith(expect.objectContaining({ offset: 25 })),
    );
  });

  it('returns to the first page when the selected month changes', async () => {
    vi.mocked(api.fetchEvents).mockResolvedValue(eventsResponse(25, 60));
    const { rerender } = renderWithProviders(
      <EventsTab providerId="anthropic" accountId="me@example.com" scope={currentPeriod()} active />,
    );
    await userEvent.click(await screen.findByRole('button', { name: /next page/i }));
    expect(await screen.findByText(/showing 26–50 of 60/i)).toBeInTheDocument();

    const month = pastPeriod('2026-01');
    rerender(<EventsTab providerId="anthropic" accountId="me@example.com" scope={month} active />);

    expect(await screen.findByText(/showing 1–25 of 60/i)).toBeInTheDocument();
    expect(api.fetchEvents).toHaveBeenLastCalledWith(
      expect.objectContaining({ since: month.range.resolve().since, offset: 0 }),
    );
  });

  it('returns to the first page when the account or provider changes', async () => {
    vi.mocked(api.fetchEvents).mockResolvedValue(eventsResponse(25, 60));
    const scope = currentPeriod();
    const { rerender } = renderWithProviders(
      <EventsTab providerId="anthropic" accountId="acct-a" scope={scope} active />,
    );
    await userEvent.click(await screen.findByRole('button', { name: /next page/i }));
    expect(await screen.findByText(/showing 26–50 of 60/i)).toBeInTheDocument();

    rerender(<EventsTab providerId="anthropic" accountId="acct-b" scope={scope} active />);
    expect(await screen.findByText(/showing 1–25 of 60/i)).toBeInTheDocument();
    expect(api.fetchEvents).toHaveBeenLastCalledWith(
      expect.objectContaining({ provider_id: 'anthropic', account_id: 'acct-b', offset: 0 }),
    );

    await userEvent.click(await screen.findByRole('button', { name: /next page/i }));
    expect(await screen.findByText(/showing 26–50 of 60/i)).toBeInTheDocument();

    rerender(<EventsTab providerId="openai" accountId="acct-b" scope={scope} active />);
    expect(await screen.findByText(/showing 1–25 of 60/i)).toBeInTheDocument();
    expect(api.fetchEvents).toHaveBeenLastCalledWith(
      expect.objectContaining({ provider_id: 'openai', account_id: 'acct-b', offset: 0 }),
    );
  });

  it('scopes the query to the selected month with since and until', async () => {
    vi.mocked(api.fetchEvents).mockResolvedValue(emptyEvents());
    const period = pastPeriod('2026-01');
    renderWithProviders(
      <EventsTab providerId="anthropic" accountId="me@example.com" scope={period} active />,
    );
    await waitFor(() =>
      expect(api.fetchEvents).toHaveBeenCalledWith(
        expect.objectContaining({ since: period.range.resolve().since, until: period.range.resolve().until }),
      ),
    );
  });

  it('renders an error badge for error events', async () => {
    vi.mocked(api.fetchEvents).mockResolvedValue({
      events: [{ event_id: 'x', kind: 'error', ts: new Date().toISOString() }],
      total: 1,
      limit: 25,
      offset: 0,
    });
    renderWithProviders(
      <EventsTab providerId="anthropic" accountId="me@example.com" scope={currentPeriod()} active />,
    );
    expect(await screen.findByText('error')).toBeInTheDocument();
  });

  it('renders an effort badge next to the model when present', async () => {
    vi.mocked(api.fetchEvents).mockResolvedValue({
      events: [
        {
          event_id: 'e1',
          kind: 'message',
          ts: new Date().toISOString(),
          model_id: 'claude-opus',
          effort: 'high',
        },
      ],
      total: 1,
      limit: 25,
      offset: 0,
    });
    renderWithProviders(
      <EventsTab providerId="anthropic" accountId="me@example.com" scope={currentPeriod()} active />,
    );
    expect(await screen.findByText('claude-opus')).toBeInTheDocument();
    expect(screen.getByTestId('effort-badge')).toHaveTextContent('high');
  });

  it('omits the effort badge when effort is null or empty', async () => {
    vi.mocked(api.fetchEvents).mockResolvedValue({
      events: [
        { event_id: 'e1', kind: 'message', ts: new Date().toISOString(), model_id: 'a', effort: null },
        { event_id: 'e2', kind: 'message', ts: new Date().toISOString(), model_id: 'b', effort: '' },
      ],
      total: 2,
      limit: 25,
      offset: 0,
    });
    renderWithProviders(
      <EventsTab providerId="anthropic" accountId="me@example.com" scope={currentPeriod()} active />,
    );
    expect(await screen.findByText('a')).toBeInTheDocument();
    expect(screen.getByText('b')).toBeInTheDocument();
    expect(screen.queryAllByTestId('effort-badge')).toHaveLength(0);
  });

  it('shows the machine name in the source column, with the raw id on hover', async () => {
    const deviceId = `device-${'9'.repeat(32)}`;
    vi.mocked(api.fetchSidecars).mockResolvedValue({
      sidecars: [{ sidecar_id: deviceId, hostname: 'desktop' }],
    });
    const page = eventsResponse(1, 1);
    page.events[0].sidecar_id = deviceId;
    vi.mocked(api.fetchEvents).mockResolvedValue(page);
    renderWithProviders(
      <EventsTab providerId="anthropic" accountId="me@example.com" scope={currentPeriod()} active />,
    );

    const cell = await screen.findByText('desktop');
    expect(cell).toHaveAttribute('title', deviceId);
    expect(screen.queryByText(deviceId)).not.toBeInTheDocument();
  });
});
