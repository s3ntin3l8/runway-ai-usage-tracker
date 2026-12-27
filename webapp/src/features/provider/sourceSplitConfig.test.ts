import { describe, expect, it } from 'vitest';
import { getWindowSplit } from './sourceSplitConfig';

const by_model = { sonnet: { tokens_output: 20 } };
const by_sidecar = { laptop: { tokens_output: 10 }, desktop: { tokens_output: 10 } };

describe('getWindowSplit', () => {
  it('splits by machine when several feed the account', () => {
    expect(getWindowSplit({ by_model, by_sidecar })).toEqual({
      title: 'Current window by source',
      split: by_sidecar,
      splitIsSidecar: true,
    });
  });

  it('splits by model when one machine feeds it', () => {
    expect(getWindowSplit({ by_model, by_sidecar: { laptop: by_sidecar.laptop } })).toEqual({
      title: 'Current window by model',
      split: by_model,
      splitIsSidecar: false,
    });
  });

  it('shows only the source picked in the filter', () => {
    expect(getWindowSplit({ by_model, by_sidecar }, 'laptop').split).toEqual({
      laptop: by_sidecar.laptop,
    });
  });

  it('is empty when the picked source has no usage in the window', () => {
    expect(getWindowSplit({ by_model, by_sidecar }, 'phone')).toEqual({
      title: 'Current window by source',
      split: {},
      splitIsSidecar: true,
    });
  });

  it('is empty without usage', () => {
    expect(getWindowSplit(null).split).toEqual({});
  });
});
