import { screen, waitFor } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { toast } from 'sonner';
import * as api from '@/api/endpoints';
import type { DataHealthFindingGroup } from '@/api/types';
import { renderWithProviders } from '@/test/utils';
import { FixDialog } from './FixDialog';

vi.mock('@/api/endpoints');
vi.mock('sonner', () => ({ toast: { success: vi.fn(), error: vi.fn() } }));

const group = (o: Partial<DataHealthFindingGroup> = {}): DataHealthFindingGroup => ({
  key: 'minimax',
  label: 'minimax: default → alice@example.com',
  count: 1,
  fixable: true,
  params: [],
  samples: [],
  detail: {},
  ...o,
});

function renderDialog(g: DataHealthFindingGroup = group(), onOpenChange = () => {}) {
  return renderWithProviders(
    <FixDialog open onOpenChange={onOpenChange} checkId="config_default_keyed" group={g} />,
  );
}

describe('FixDialog', () => {
  beforeEach(() => {
    vi.clearAllMocks();
  });

  it('renders a param picker for an options-backed param', () => {
    renderDialog(
      group({
        params: [{ name: 'target', label: 'Target account', required: true, options: ['a', 'b'] }],
      }),
    );
    expect(screen.getByText('Target account')).toBeInTheDocument();
  });

  it('clears the preview and confirmation when an option changes', async () => {
    vi.mocked(api.previewDataHealthFix).mockResolvedValue({
      check_id: 'config_default_keyed',
      group_key: 'minimax',
      summary: 'Previewed fix',
      counts: {},
      samples: [],
    });
    renderDialog(
      group({
        params: [
          {
            name: 'target',
            label: 'Target account',
            required: false,
            options: ['alice@example.com', 'archive_default'],
          },
        ],
      }),
    );

    await userEvent.click(screen.getByRole('button', { name: /preview/i }));
    await screen.findByText('Previewed fix');
    await userEvent.click(screen.getByRole('switch'));
    expect(screen.getByRole('button', { name: /apply fix/i })).not.toBeDisabled();

    await userEvent.click(screen.getByRole('combobox'));
    await userEvent.click(screen.getByRole('option', { name: /archive default config/i }));

    expect(screen.queryByText('Previewed fix')).not.toBeInTheDocument();
    expect(screen.getByRole('button', { name: /apply fix/i })).toBeDisabled();
  });

  it('restores suggestions and clears preview and confirmation on reopen', async () => {
    vi.mocked(api.previewDataHealthFix).mockResolvedValue({
      check_id: 'config_default_keyed',
      group_key: 'minimax',
      summary: 'Previewed fix',
      counts: {},
      samples: [],
    });
    const finding = group({
      params: [{ name: 'new_account_id', label: 'New account id', required: true }],
      detail: { suggested_new_account_id: 'alice@example.com' },
    });
    const onOpenChange = vi.fn();
    const dialog = (open: boolean) => (
      <FixDialog open={open} onOpenChange={onOpenChange} checkId="config_default_keyed" group={finding} />
    );
    const { rerender } = renderWithProviders(dialog(true));
    const account = screen.getByLabelText(/new account id/i);
    await userEvent.clear(account);
    await userEvent.type(account, 'bob@example.com');
    await userEvent.click(screen.getByRole('button', { name: /preview/i }));
    await screen.findByText('Previewed fix');
    await userEvent.click(screen.getByRole('switch'));
    expect(screen.getByRole('button', { name: /apply fix/i })).toBeEnabled();

    rerender(dialog(false));
    rerender(dialog(true));

    expect(screen.getByLabelText(/new account id/i)).toHaveValue('alice@example.com');
    await waitFor(() => expect(screen.queryByText('Previewed fix')).not.toBeInTheDocument());
    expect(screen.getByRole('button', { name: /apply fix/i })).toBeDisabled();
  });

  it('renders a text input for a param with no options', () => {
    renderDialog(
      group({ params: [{ name: 'new_account_id', label: 'New account id', required: false }] }),
    );
    expect(screen.getByLabelText(/new account id/i)).toBeInTheDocument();
  });

  it('runs a preview and shows the summary and counts', async () => {
    vi.mocked(api.previewDataHealthFix).mockResolvedValue({
      check_id: 'config_default_keyed',
      group_key: 'minimax',
      summary: 'Rekey minimax/default onto alice@example.com',
      counts: { credential_tags: 2 },
      samples: [],
    });
    renderDialog();
    await userEvent.click(screen.getByRole('button', { name: /preview/i }));
    expect(await screen.findByText('Rekey minimax/default onto alice@example.com')).toBeInTheDocument();
    expect(screen.getByText('credential_tags:')).toBeInTheDocument();
    expect(screen.getByText('2')).toBeInTheDocument();
  });

  it('lets long sample values wrap instead of overflowing the dialog', async () => {
    const origin = 'path:/home/bjoern/.local/share/opencode/auth.json#5b5b581893f9';
    vi.mocked(api.previewDataHealthFix).mockResolvedValue({
      check_id: 'config_default_keyed',
      group_key: 'xai',
      summary: 'Delete 1 assignment rule(s)',
      counts: {},
      samples: [{ label: 'auth.json → alice (dev-01)', detail: { credential_origin: origin } }],
    });
    renderDialog();
    await userEvent.click(screen.getByRole('button', { name: /preview/i }));
    const value = await screen.findByText(origin);
    expect(value).toHaveClass('break-all', 'min-w-0');
  });

  it('keeps Apply disabled until a preview has run and confirm is checked', async () => {
    vi.mocked(api.previewDataHealthFix).mockResolvedValue({
      check_id: 'config_default_keyed',
      group_key: 'minimax',
      summary: 'Rekey it',
      counts: {},
      samples: [],
    });
    renderDialog();
    expect(screen.getByRole('button', { name: /apply fix/i })).toBeDisabled();

    await userEvent.click(screen.getByRole('button', { name: /preview/i }));
    await screen.findByText('Rekey it');
    expect(screen.getByRole('button', { name: /apply fix/i })).toBeDisabled(); // not confirmed yet

    await userEvent.click(screen.getByRole('switch'));
    expect(screen.getByRole('button', { name: /apply fix/i })).not.toBeDisabled();
  });

  it('requires same-account attestation after showing the collision preview', async () => {
    vi.mocked(api.previewDataHealthFix).mockResolvedValue({
      check_id: 'config_default_keyed',
      group_key: 'minimax',
      summary: 'Archive minimax/default and keep alice@example.com',
      counts: { usage_events_retained_on_default: 3 },
      samples: [{ label: 'minimax/alice@example.com (target)', detail: { account_label: 'alice@example.com' } }],
      confirmation_text: 'I confirm minimax/default and minimax/alice@example.com are the same provider account.',
    });
    renderDialog();
    await userEvent.click(screen.getByRole('button', { name: /preview/i }));
    expect(await screen.findByText(/same provider account/i)).toBeInTheDocument();
    expect(screen.getByText('minimax/alice@example.com (target)')).toBeInTheDocument();
    expect(screen.queryByRole('switch')).not.toBeInTheDocument();
    expect(screen.getByRole('button', { name: /apply fix/i })).toBeDisabled();
    await userEvent.click(screen.getByRole('checkbox'));
    expect(screen.getByRole('button', { name: /apply fix/i })).not.toBeDisabled();
  });

  it('re-locks Apply if a param changes after preview', async () => {
    vi.mocked(api.previewDataHealthFix).mockResolvedValue({
      check_id: 'config_default_keyed',
      group_key: 'minimax',
      summary: 'Rekey it',
      counts: {},
      samples: [],
    });
    renderDialog(
      group({ params: [{ name: 'new_account_id', label: 'New account id', required: false }] }),
    );
    await userEvent.click(screen.getByRole('button', { name: /preview/i }));
    await screen.findByText('Rekey it');
    await userEvent.click(screen.getByRole('switch'));
    expect(screen.getByRole('button', { name: /apply fix/i })).not.toBeDisabled();

    await userEvent.type(screen.getByLabelText(/new account id/i), 'x');
    expect(screen.getByRole('button', { name: /apply fix/i })).toBeDisabled();
  });

  it('shows a preview error', async () => {
    vi.mocked(api.previewDataHealthFix).mockRejectedValue(new Error('no such group'));
    renderDialog();
    await userEvent.click(screen.getByRole('button', { name: /preview/i }));
    expect(await screen.findByText('no such group')).toBeInTheDocument();
  });

  it('applies the fix and shows job progress through to success', async () => {
    vi.mocked(api.previewDataHealthFix).mockResolvedValue({
      check_id: 'config_default_keyed',
      group_key: 'minimax',
      summary: 'Rekey it',
      counts: {},
      samples: [],
    });
    vi.mocked(api.applyDataHealthFix).mockResolvedValue({ job_id: 'job-1' });
    vi.mocked(api.fetchDataHealthJob).mockResolvedValue({
      id: 'job-1',
      check_id: 'config_default_keyed',
      group_key: 'minimax',
      status: 'succeeded',
      result: {
        check_id: 'config_default_keyed',
        group_key: 'minimax',
        summary: 'Rekeyed minimax/default',
        counts: { credential_tags_moved: 1 },
      },
      error: null,
      started_at: '2026-09-28T00:00:00Z',
      finished_at: '2026-09-28T00:00:01Z',
    });

    renderDialog();
    await userEvent.click(screen.getByRole('button', { name: /preview/i }));
    await screen.findByText('Rekey it');
    await userEvent.click(screen.getByRole('switch'));
    await userEvent.click(screen.getByRole('button', { name: /apply fix/i }));

    expect(await screen.findByText('Rekeyed minimax/default')).toBeInTheDocument();
    expect(screen.getByText('credential_tags_moved:')).toBeInTheDocument();
  });

  it('shows a job failure', async () => {
    vi.mocked(api.previewDataHealthFix).mockResolvedValue({
      check_id: 'config_default_keyed',
      group_key: 'minimax',
      summary: 'Rekey it',
      counts: {},
      samples: [],
    });
    vi.mocked(api.applyDataHealthFix).mockResolvedValue({ job_id: 'job-1' });
    vi.mocked(api.fetchDataHealthJob).mockResolvedValue({
      id: 'job-1',
      check_id: 'config_default_keyed',
      group_key: 'minimax',
      status: 'failed',
      result: null,
      error: 'target is not a configured account',
      started_at: '2026-09-28T00:00:00Z',
      finished_at: '2026-09-28T00:00:01Z',
    });

    renderDialog();
    await userEvent.click(screen.getByRole('button', { name: /preview/i }));
    await screen.findByText('Rekey it');
    await userEvent.click(screen.getByRole('switch'));
    await userEvent.click(screen.getByRole('button', { name: /apply fix/i }));

    expect(await screen.findByText('target is not a configured account')).toBeInTheDocument();
  });

  it('offers a retry when the server says the failure is retryable', async () => {
    vi.mocked(api.previewDataHealthFix).mockResolvedValue({
      check_id: 'config_default_keyed',
      group_key: 'minimax',
      summary: 'Rekey it',
      counts: {},
      samples: [],
    });
    vi.mocked(api.applyDataHealthFix).mockResolvedValue({ job_id: 'job-1' });
    vi.mocked(api.fetchDataHealthJob).mockResolvedValue({
      id: 'job-1',
      check_id: 'config_default_keyed',
      group_key: 'minimax',
      status: 'failed',
      result: null,
      error: 'The database was busy with other writes. Progress so far was saved.',
      error_kind: 'db_busy',
      retryable: true,
      started_at: '2026-09-28T00:00:00Z',
      finished_at: '2026-09-28T00:00:01Z',
    });

    renderDialog();
    await userEvent.click(screen.getByRole('button', { name: /preview/i }));
    await screen.findByText('Rekey it');
    await userEvent.click(screen.getByRole('switch'));
    await userEvent.click(screen.getByRole('button', { name: /apply fix/i }));

    expect(
      await screen.findByText(/the database was busy with other writes/i),
    ).toBeInTheDocument();

    await userEvent.click(screen.getByRole('button', { name: /retry fix/i }));

    // The same group and params are submitted again.
    expect(api.applyDataHealthFix).toHaveBeenCalledTimes(2);
    expect(api.applyDataHealthFix).toHaveBeenLastCalledWith(
      'config_default_keyed',
      'minimax',
      {},
    );
  });

  it('offers no retry when the failure is not retryable', async () => {
    vi.mocked(api.previewDataHealthFix).mockResolvedValue({
      check_id: 'config_default_keyed',
      group_key: 'minimax',
      summary: 'Rekey it',
      counts: {},
      samples: [],
    });
    vi.mocked(api.applyDataHealthFix).mockResolvedValue({ job_id: 'job-1' });
    vi.mocked(api.fetchDataHealthJob).mockResolvedValue({
      id: 'job-1',
      check_id: 'config_default_keyed',
      group_key: 'minimax',
      status: 'failed',
      result: null,
      error: 'The fix failed. The audit log has the details.',
      error_kind: 'unknown',
      retryable: false,
      started_at: '2026-09-28T00:00:00Z',
      finished_at: '2026-09-28T00:00:01Z',
    });

    renderDialog();
    await userEvent.click(screen.getByRole('button', { name: /preview/i }));
    await screen.findByText('Rekey it');
    await userEvent.click(screen.getByRole('switch'));
    await userEvent.click(screen.getByRole('button', { name: /apply fix/i }));

    expect(await screen.findByText(/the fix failed/i)).toBeInTheDocument();
    expect(screen.queryByRole('button', { name: /retry fix/i })).not.toBeInTheDocument();
  });

  it('clamps a long failure message in the toast', async () => {
    // The server sends a short, plain-language reason; the clamp is the
    // safety net for any longer message that ever reaches this path.
    const longMessage = 'x'.repeat(400);
    vi.mocked(api.previewDataHealthFix).mockResolvedValue({
      check_id: 'config_default_keyed',
      group_key: 'minimax',
      summary: 'Rekey it',
      counts: {},
      samples: [],
    });
    vi.mocked(api.applyDataHealthFix).mockResolvedValue({ job_id: 'job-1' });
    vi.mocked(api.fetchDataHealthJob).mockResolvedValue({
      id: 'job-1',
      check_id: 'config_default_keyed',
      group_key: 'minimax',
      status: 'failed',
      result: null,
      error: longMessage,
      error_kind: 'unknown',
      retryable: false,
      started_at: '2026-09-28T00:00:00Z',
      finished_at: '2026-09-28T00:00:01Z',
    });

    renderDialog();
    await userEvent.click(screen.getByRole('button', { name: /preview/i }));
    await screen.findByText('Rekey it');
    await userEvent.click(screen.getByRole('switch'));
    await userEvent.click(screen.getByRole('button', { name: /apply fix/i }));

    await screen.findByText(longMessage);
    const toastText = vi
      .mocked(toast.error)
      .mock.calls.map(([message]) => message as string)
      .join(' ');
    expect(toastText.length).toBeLessThanOrEqual(200);
    expect(toastText.endsWith('\u2026')).toBe(true);
  });

  it('shows a short failure reason in the toast as it is', async () => {
    vi.mocked(api.previewDataHealthFix).mockResolvedValue({
      check_id: 'config_default_keyed',
      group_key: 'minimax',
      summary: 'Rekey it',
      counts: {},
      samples: [],
    });
    vi.mocked(api.applyDataHealthFix).mockResolvedValue({ job_id: 'job-1' });
    vi.mocked(api.fetchDataHealthJob).mockResolvedValue({
      id: 'job-1',
      check_id: 'config_default_keyed',
      group_key: 'minimax',
      status: 'failed',
      result: null,
      error: 'Confirm that the source and target are the same provider account',
      error_kind: 'unknown',
      retryable: false,
      started_at: '2026-09-28T00:00:00Z',
      finished_at: '2026-09-28T00:00:01Z',
    });

    renderDialog();
    await userEvent.click(screen.getByRole('button', { name: /preview/i }));
    await screen.findByText('Rekey it');
    await userEvent.click(screen.getByRole('switch'));
    await userEvent.click(screen.getByRole('button', { name: /apply fix/i }));

    await screen.findByText(/same provider account/);
    const toastText = vi
      .mocked(toast.error)
      .mock.calls.map(([message]) => message as string)
      .join(' ');
    expect(toastText).toBe('Confirm that the source and target are the same provider account');
  });

  it('keeps a job open with unknown status and offers a retry if polling fails', async () => {
    vi.mocked(api.previewDataHealthFix).mockResolvedValue({
      check_id: 'config_default_keyed',
      group_key: 'minimax',
      summary: 'Rekey it',
      counts: {},
      samples: [],
    });
    vi.mocked(api.applyDataHealthFix).mockResolvedValue({ job_id: 'job-1' });
    vi.mocked(api.fetchDataHealthJob)
      .mockRejectedValueOnce(new Error('network error'))
      .mockResolvedValueOnce({
        id: 'job-1',
        check_id: 'config_default_keyed',
        group_key: 'minimax',
        status: 'succeeded',
        result: {
          check_id: 'config_default_keyed',
          group_key: 'minimax',
          summary: 'Rekeyed minimax/default',
          counts: {},
        },
        error: null,
        started_at: '2026-09-28T00:00:00Z',
        finished_at: '2026-09-28T00:00:01Z',
      });

    const onOpenChange = vi.fn();
    renderDialog(group(), onOpenChange);
    await userEvent.click(screen.getByRole('button', { name: /preview/i }));
    await screen.findByText('Rekey it');
    await userEvent.click(screen.getByRole('switch'));
    await userEvent.click(screen.getByRole('button', { name: /apply fix/i }));

    expect(await screen.findByText(/network error/)).toBeInTheDocument();
    expect(screen.getByText(/status is unknown/i)).toBeInTheDocument();
    expect(screen.getByRole('button', { name: /retry status/i })).toBeInTheDocument();
    expect(screen.queryByRole('button', { name: /close/i })).not.toBeInTheDocument();
    await userEvent.keyboard('{Escape}');
    expect(onOpenChange).not.toHaveBeenCalled();

    await userEvent.click(screen.getByRole('button', { name: /retry status/i }));
    await userEvent.click(await screen.findByRole('button', { name: /^done$/i }));
    expect(onOpenChange).toHaveBeenCalledWith(false);
    expect(api.fetchDataHealthJob).toHaveBeenCalledTimes(3);
  });
});
