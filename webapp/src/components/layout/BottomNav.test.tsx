import { act, screen, within } from '@testing-library/react';
import { makeQueryClient, renderWithProviders } from '@/test/utils';
import { dismissalKey } from '@/features/home/attention';
import { attentionClient } from '@/features/home/attentionTestData';
import { removeDismissal, writeDismissal } from '@/lib/bannerDismissal';
import { BottomNav } from './BottomNav';
import { NAV_ITEMS } from './nav';

describe('BottomNav', () => {
  it('renders a labelled nav with every item linked to its target', () => {
    renderWithProviders(<BottomNav />);
    const nav = screen.getByRole('navigation', { name: 'Primary' });
    for (const item of NAV_ITEMS) {
      const link = within(nav).getByRole('link', { name: item.label });
      expect(link).toHaveAttribute('href', item.to);
    }
  });

  it('applies the active accent class to the current route', () => {
    renderWithProviders(<BottomNav />, { route: '/history' });
    expect(screen.getByRole('link', { name: 'History' })).toHaveClass('text-accent-text');
  });

  it('shows a sr-only update notice on the Fleet tab when sidecars have updates', () => {
    const client = makeQueryClient();
    client.setQueryData(['fleet', 'sidecars'], {
      sidecars: [
        { sidecar_id: 'a', update_available: true },
        { sidecar_id: 'b', update_available: false },
      ],
    });
    renderWithProviders(<BottomNav />, { client });
    expect(screen.getByText('1 sidecar updates available')).toBeInTheDocument();
  });

  it('does not show an update notice on the Fleet tab when no sidecars have updates', () => {
    const client = makeQueryClient();
    client.setQueryData(['fleet', 'sidecars'], {
      sidecars: [{ sidecar_id: 'a', update_available: false }],
    });
    renderWithProviders(<BottomNav />, { client });
    expect(screen.queryByText(/sidecar update/i)).not.toBeInTheDocument();
  });
});

describe('BottomNav Home attention marker', () => {
  afterEach(() => localStorage.clear());

  const home = () => screen.getByRole('link', { name: /Home/ });

  it('marks Home with an accessible count while a critical condition is active', () => {
    renderWithProviders(<BottomNav />, { client: attentionClient({ failing: true }) });
    expect(home()).toHaveAccessibleName(/1\s*critical attention item/);
  });

  it.each([
    ['there is no condition', {}],
    ['only warning kinds are active', { warningOnly: true }],
  ])('shows no marker when %s', (_, options) => {
    renderWithProviders(<BottomNav />, { client: attentionClient(options) });
    expect(home()).toHaveAccessibleName('Home');
  });

  it('follows dismissal and removal of the current fingerprint', () => {
    renderWithProviders(<BottomNav />, { client: attentionClient({ failing: true }) });
    act(() => writeDismissal(dismissalKey('collection'), 'ollama/default'));
    expect(home()).toHaveAccessibleName('Home');
    act(() => removeDismissal(dismissalKey('collection')));
    expect(home()).toHaveAccessibleName(/1\s*critical attention item/);
  });
});
