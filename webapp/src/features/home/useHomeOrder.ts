// How the provider cards on Home are sorted. A per-browser preference, like
// "exclude cache"; the drag order itself is saved on the server.
import { useCallback, useState } from 'react';

export type HomeOrder = 'urgency' | 'custom';

const STORAGE_KEY = 'runway_home_order';

export function useHomeOrder(): [HomeOrder, (next: HomeOrder) => void] {
  const [order, setOrderState] = useState<HomeOrder>(() =>
    localStorage.getItem(STORAGE_KEY) === 'custom' ? 'custom' : 'urgency',
  );
  const setOrder = useCallback((next: HomeOrder) => {
    setOrderState(next);
    localStorage.setItem(STORAGE_KEY, next);
  }, []);
  return [order, setOrder];
}
