import { act, screen, waitFor } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import type { Sidecar } from '@/api/types';
import { renderWithProviders } from '@/test/utils';
import { GeneralForm } from './GeneralForm';
import * as api from '@/api/endpoints';

vi.mock('@/api/endpoints');
vi.mock('sonner', () => ({ toast: { success: vi.fn(), error: vi.fn() } }));

const sidecar = {
  sidecar_id: 's1',
  hostname: 'host',
  custom_name: null,
  tags: [],
} as unknown as Sidecar;

describe('GeneralForm', () => {
  it('saves an edit made while a save was running, once that save ends', async () => {
    let finish: (s: Sidecar) => void = () => {};
    vi.mocked(api.patchSidecar)
      .mockImplementationOnce(() => new Promise<Sidecar>((resolve) => (finish = resolve)))
      .mockResolvedValue(sidecar);
    renderWithProviders(<GeneralForm sidecar={sidecar} />);

    await userEvent.type(screen.getByLabelText(/display name/i), 'Laptop');
    await userEvent.tab();
    await userEvent.type(screen.getByLabelText(/tags/i), 'work');
    await userEvent.tab();
    expect(api.patchSidecar).toHaveBeenCalledTimes(1);

    act(() => finish(sidecar));

    await waitFor(() => expect(api.patchSidecar).toHaveBeenCalledTimes(2));
    expect(api.patchSidecar).toHaveBeenLastCalledWith('s1', {
      custom_name: 'Laptop',
      tags: ['work'],
    });
  });
});
