// Shared "force a fresh collection" mutation — triggers a server-side collect
// (real provider API calls + sidecar fan-out) and refreshes the data queries.
// Used by the Home "Collect now" button and the app-wide pull-to-refresh gesture
// so both share one code path and one toast/invalidate behavior.

import { useMutation, useQueryClient } from '@tanstack/react-query';
import { toast } from 'sonner';
import { forceCollect } from '@/api/endpoints';
import { credentialInventoryKey } from '@/hooks/useInvalidateCredentialViews';

export function useForceCollect() {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: forceCollect,
    onSuccess: (result) => {
      toast.success(
        `Collection triggered — ${result.cards} cards, ${result.sidecars_triggered} sidecars`,
      );
      void queryClient.invalidateQueries({ queryKey: ['usage'] });
      void queryClient.invalidateQueries({ queryKey: ['fleet'] });
      void queryClient.invalidateQueries({ queryKey: credentialInventoryKey });
    },
    onError: (err) => toast.error(`Collection failed: ${err.message}`),
  });
}
