import { screen, waitFor } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { toast } from 'sonner';
import type { ApiKey } from '@/api/types';
import { renderWithProviders } from '@/test/utils';
import { ApiKeysSection } from './ApiKeysSection';
import * as api from '@/api/endpoints';
import * as clipboard from '@/lib/clipboard';

vi.mock('@/api/endpoints');
vi.mock('@/lib/clipboard');
// Desktop: the Radix dialog unmounts on close in jsdom (the mobile sheet's close animation never ends).
vi.mock('@/hooks/useMediaQuery', () => ({ useIsDesktop: () => true }));
vi.mock('sonner', () => ({ toast: { success: vi.fn(), error: vi.fn() } }));

const apiKey = (o: Partial<ApiKey> = {}): ApiKey => ({
  id: 3,
  name: 'mullion',
  scope: 'usage:read',
  prefix: 'rwy_abc123',
  created_at: '2026-12-01T10:00:00Z',
  last_used_at: null,
  revoked_at: null,
  ...o,
});

describe('ApiKeysSection', () => {
  beforeEach(() => {
    vi.clearAllMocks();
  });

  it('shows the empty state when no keys exist', async () => {
    vi.mocked(api.fetchApiKeys).mockResolvedValue({ api_keys: [] });
    renderWithProviders(<ApiKeysSection />);
    expect(await screen.findByText('No API keys')).toBeInTheDocument();
  });

  it('shows an error state when the list fails', async () => {
    vi.mocked(api.fetchApiKeys).mockRejectedValue(new Error('forbidden'));
    renderWithProviders(<ApiKeysSection />);
    expect(await screen.findByText('API keys unavailable')).toBeInTheDocument();
  });

  it('renders active and revoked keys without a secret', async () => {
    vi.mocked(api.fetchApiKeys).mockResolvedValue({
      api_keys: [
        apiKey(),
        apiKey({ id: 4, name: 'old', revoked_at: '2026-12-02T10:00:00Z' }),
        apiKey({ id: 5, name: 'used', last_used_at: '2026-12-02T10:00:00Z' }),
      ],
    });
    renderWithProviders(<ApiKeysSection />);
    expect(await screen.findByText('mullion')).toBeInTheDocument();
    expect(screen.getAllByText('rwy_abc123…')).toHaveLength(3);
    expect(screen.getByText(/never used/)).toBeInTheDocument();
    expect(screen.getByText(/last used/)).toBeInTheDocument();
    expect(screen.getByText('revoked')).toBeInTheDocument();
    expect(screen.queryByRole('button', { name: 'Revoke old' })).not.toBeInTheDocument();
  });

  it('creates a key, shows the secret once, and copies it', async () => {
    const user = userEvent.setup();
    vi.mocked(api.fetchApiKeys).mockResolvedValue({ api_keys: [] });
    vi.mocked(api.createApiKey).mockResolvedValue({ ...apiKey(), key: 'rwy_fullsecretvalue' });
    vi.mocked(clipboard.copyText).mockResolvedValue(true);
    renderWithProviders(<ApiKeysSection />);

    await user.click(await screen.findByRole('button', { name: /new key/i }));
    const create = screen.getByRole('button', { name: 'Create key' });
    expect(create).toBeDisabled();
    await user.type(screen.getByLabelText('Name'), '  mullion  ');
    await user.click(create);

    expect(api.createApiKey).toHaveBeenCalledWith('mullion');
    const secret = await screen.findByLabelText('New API key');
    expect(secret).toHaveValue('rwy_fullsecretvalue');
    await user.click(screen.getByRole('button', { name: /copy/i }));
    expect(clipboard.copyText).toHaveBeenCalledWith('rwy_fullsecretvalue');
    expect(toast.success).toHaveBeenCalledWith('Key copied');

    await user.click(screen.getByRole('button', { name: 'Done' }));

    await waitFor(() => expect(screen.queryByLabelText('New API key')).not.toBeInTheDocument());

    // Reopening starts from a blank form, not the previous secret.
    await user.click(screen.getByRole('button', { name: /new key/i }));
    expect(await screen.findByLabelText('Name')).toHaveValue('');
  });

  it.each(['unavailable', 'rejected'])('reports a failed copy when the clipboard is %s', async (failure) => {
    const user = userEvent.setup();
    vi.mocked(api.fetchApiKeys).mockResolvedValue({ api_keys: [] });
    vi.mocked(api.createApiKey).mockResolvedValue({ ...apiKey(), key: 'rwy_x' });
    if (failure === 'unavailable') vi.mocked(clipboard.copyText).mockResolvedValueOnce(false);
    else vi.mocked(clipboard.copyText).mockRejectedValueOnce(new Error('Clipboard blocked'));
    renderWithProviders(<ApiKeysSection />);
    await user.click(await screen.findByRole('button', { name: /new key/i }));
    await user.type(screen.getByLabelText('Name'), 'k');
    await user.click(screen.getByRole('button', { name: 'Create key' }));
    await user.click(await screen.findByRole('button', { name: /copy/i }));
    expect(toast.error).toHaveBeenCalledExactlyOnceWith(
      'Copy failed — select the key and copy it manually',
    );
    expect(screen.getByLabelText('New API key')).toHaveValue('rwy_x');
  });

  it('surfaces a create failure', async () => {
    const user = userEvent.setup();
    vi.mocked(api.fetchApiKeys).mockResolvedValue({ api_keys: [] });
    vi.mocked(api.createApiKey).mockRejectedValue(new Error('rate limited'));
    renderWithProviders(<ApiKeysSection />);
    await user.click(await screen.findByRole('button', { name: /new key/i }));
    await user.type(screen.getByLabelText('Name'), 'k');
    await user.click(screen.getByRole('button', { name: 'Create key' }));
    expect(toast.error).toHaveBeenCalledWith('rate limited');
  });

  it('revokes a key after confirmation', async () => {
    const user = userEvent.setup();
    vi.mocked(api.fetchApiKeys).mockResolvedValue({ api_keys: [apiKey()] });
    vi.mocked(api.revokeApiKey).mockResolvedValue(apiKey({ revoked_at: '2026-12-05T10:00:00Z' }));
    renderWithProviders(<ApiKeysSection />);
    await user.click(await screen.findByRole('button', { name: 'Revoke mullion' }));
    expect(api.revokeApiKey).not.toHaveBeenCalled();
    await user.click(screen.getByRole('button', { name: 'Revoke' }));
    expect(api.revokeApiKey).toHaveBeenCalledWith(3);
    expect(toast.success).toHaveBeenCalledWith('Key revoked');
  });

  it('surfaces a revoke failure', async () => {
    const user = userEvent.setup();
    vi.mocked(api.fetchApiKeys).mockResolvedValue({ api_keys: [apiKey()] });
    vi.mocked(api.revokeApiKey).mockRejectedValue(new Error('nope'));
    renderWithProviders(<ApiKeysSection />);
    await user.click(await screen.findByRole('button', { name: 'Revoke mullion' }));
    await user.click(screen.getByRole('button', { name: 'Revoke' }));
    expect(toast.error).toHaveBeenCalledWith('nope');
  });
});
