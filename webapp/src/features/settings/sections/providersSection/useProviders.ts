import { useMutation, useQueryClient } from '@tanstack/react-query';
import { toast } from 'sonner';
import { putDashboardLayout } from '@/api/endpoints';
import { queryKeys } from '@/lib/queryKeys';
import type { DashboardLayout } from '@/api/types';
import { useDashboardLayout, useProviderConfigs } from '@/features/home/queries';

export interface UseProvidersResult {
  configs: ReturnType<typeof useProviderConfigs>;
  layout: ReturnType<typeof useDashboardLayout>;
  saveOrder: ReturnType<typeof useMutation<{ status: string }, Error, string[]>>;
}

export function useProviders(): UseProvidersResult {
  const configs = useProviderConfigs();
  const layout = useDashboardLayout();
  const queryClient = useQueryClient();
  const saveOrder = useMutation({
    mutationFn: (orderedProviderIds: string[]) =>
      putDashboardLayout({ provider_order: orderedProviderIds }),
    onMutate: async (orderedProviderIds) => {
      await queryClient.cancelQueries({ queryKey: queryKeys.system.dashboardLayout });
      queryClient.setQueryData(
        queryKeys.system.dashboardLayout,
        (prev: DashboardLayout | undefined) =>
          prev && { ...prev, provider_order: orderedProviderIds },
      );
    },
    onError: () => {
      toast.error('Could not save provider order');
    },
    onSettled: () => queryClient.invalidateQueries({ queryKey: queryKeys.system.dashboardLayout }),
  });
  return { configs, layout, saveOrder };
}
