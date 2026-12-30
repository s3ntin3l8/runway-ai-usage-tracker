import { useQueryClient } from '@tanstack/react-query';
import { queryKeys } from '@/lib/queryKeys';

/**
 * Invalidate every view that reads credential / identity state. Tagging, untagging,
 * assigning, refreshing and removing all change what several screens show (the
 * credential inventory (and the Home banners built from it), provider cards, Fleet identities and
 * rules), so a mutation must refresh them together rather than waiting for each poll.
 */
export function useInvalidateCredentialViews() {
  const queryClient = useQueryClient();
  return () => {
    for (const queryKey of [
      queryKeys.system.credentials,
      queryKeys.system.providerConfigs,
      queryKeys.fleet.all,
      queryKeys.usage.all,
    ]) {
      void queryClient.invalidateQueries({ queryKey });
    }
  };
}
