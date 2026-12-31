import { act, screen, within } from '@testing-library/react';
import { makeQueryClient, renderWithProviders } from '@/test/utils';
import { dismissalKey } from '@/features/home/attention';
import { attentionClient } from '@/features/home/attentionTestData';
import { inventoryWith, source } from '@/features/settings/sections/credentials/testData';
import { removeDismissal, writeDismissal } from '@/lib/bannerDismissal';
import { setCredentialMuted } from '@/lib/credentialMute';
import { NAV_ITEMS } from './nav';
import { Sidebar } from './Sidebar';

describe('Sidebar', () => {
  it('renders the brand and every nav item with its target', () => {
    renderWithProviders(<Sidebar />);
    expect(screen.getByText('Runway')).toBeInTheDocument();
    const nav = screen.getByRole('navigation', { name: 'Primary' });
    for (const item of NAV_ITEMS) {
      const link = within(nav).getByRole('link', { name: item.label });
      expect(link).toHaveAttribute('href', item.to);
    }
  });

  it('marks the active route link', () => {
    renderWithProviders(<Sidebar />, { route: '/fleet' });
    const link = screen.getByRole('link', { name: 'Fleet' });
    expect(link).toHaveClass('bg-surface-3');
  });

  it('shows a warning count pill on the Fleet link when sidecars have updates', () => {
    const client = makeQueryClient();
    client.setQueryData(['fleet', 'sidecars'], {
      sidecars: [
        { sidecar_id: 'a', update_available: true },
        { sidecar_id: 'b', update_available: true },
        { sidecar_id: 'c', update_available: false },
      ],
    });
    renderWithProviders(<Sidebar />, { client });
    // Badge renders as a <span title="..."> — query by title.
    expect(screen.getByTitle('2 sidecar updates available')).toBeInTheDocument();
  });

  it('does not show a fleet update badge when no sidecars have updates', () => {
    const client = makeQueryClient();
    client.setQueryData(['fleet', 'sidecars'], {
      sidecars: [{ sidecar_id: 'a', update_available: false }],
    });
    renderWithProviders(<Sidebar />, { client });
    expect(screen.queryByTitle(/sidecar update/i)).not.toBeInTheDocument();
  });
});

describe('Sidebar Home attention marker', () => {
  afterEach(() => localStorage.clear());

  const home = () => screen.getByRole('link', { name: /Home/ });

  it('marks Home with an accessible count while a critical condition is active', () => {
    renderWithProviders(<Sidebar />, { client: attentionClient({ failing: true }) });
    expect(home()).toHaveAccessibleName(/1\s*critical attention item/);
  });

  it.each([
    ['there is no condition', {}],
    ['only warning kinds are active', { warningOnly: true }],
  ])('shows no marker when %s', (_, options) => {
    renderWithProviders(<Sidebar />, { client: attentionClient(options) });
    expect(home()).toHaveAccessibleName('Home');
  });

  it('follows dismissal and removal of the current fingerprint', () => {
    renderWithProviders(<Sidebar />, { client: attentionClient({ failing: true }) });
    act(() => writeDismissal(dismissalKey('collection'), 'ollama/default'));
    expect(home()).toHaveAccessibleName('Home');
    act(() => removeDismissal(dismissalKey('collection')));
    expect(home()).toHaveAccessibleName(/1\s*critical attention item/);
  });

  it('follows muting of the only unhealthy credential', () => {
    const expired = source({ status: 'expired' });
    renderWithProviders(<Sidebar />, {
      client: attentionClient({ credentials: inventoryWith([expired]) }),
    });
    expect(home()).toHaveAccessibleName(/1\s*critical attention item/);
    act(() => setCredentialMuted(expired, true));
    expect(home()).toHaveAccessibleName('Home');
  });
});
