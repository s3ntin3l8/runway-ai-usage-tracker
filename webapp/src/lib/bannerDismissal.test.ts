import { act, renderHook } from '@testing-library/react';
import {
  readDismissal,
  removeDismissal,
  useBannerDismissal,
  writeDismissal,
} from './bannerDismissal';

const fail = () => {
  throw new Error('storage unavailable');
};

describe('bannerDismissal', () => {
  beforeEach(() => localStorage.clear());
  afterEach(() => vi.restoreAllMocks());

  it('reads, writes and removes the exact key and value', () => {
    expect(readDismissal('k')).toBeNull();
    writeDismissal('k', 'a|b');
    expect(localStorage.getItem('k')).toBe('a|b');
    expect(readDismissal('k')).toBe('a|b');
    removeDismissal('k');
    expect(localStorage.getItem('k')).toBeNull();
  });

  it('swallows a throwing storage', () => {
    vi.spyOn(Storage.prototype, 'getItem').mockImplementation(fail);
    vi.spyOn(Storage.prototype, 'setItem').mockImplementation(fail);
    vi.spyOn(Storage.prototype, 'removeItem').mockImplementation(fail);
    expect(readDismissal('k')).toBeNull();
    expect(() => writeDismissal('k', '1')).not.toThrow();
    expect(() => removeDismissal('k')).not.toThrow();
  });

  it('dismisses per key and value', () => {
    const { result } = renderHook(() => useBannerDismissal());
    act(() => result.current.dismiss('k', 'old'));
    expect(localStorage.getItem('k')).toBe('old');
    expect(result.current.isDismissed('k', 'old')).toBe(true);
    expect(result.current.isDismissed('k', 'new')).toBe(false);
    expect(result.current.isDismissed('other', 'old')).toBe(false);
  });

  it('remembers a dismissal for the session when storage throws', () => {
    vi.spyOn(Storage.prototype, 'getItem').mockImplementation(fail);
    vi.spyOn(Storage.prototype, 'setItem').mockImplementation(fail);
    const { result } = renderHook(() => useBannerDismissal());
    expect(result.current.isDismissed('k')).toBe(false);
    act(() => result.current.dismiss('k'));
    expect(result.current.isDismissed('k')).toBe(true);
  });
});
