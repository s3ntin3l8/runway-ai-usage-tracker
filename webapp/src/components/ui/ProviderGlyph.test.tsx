import { render } from '@testing-library/react';
import { ProviderGlyph } from './ProviderGlyph';

describe('ProviderGlyph', () => {
  it('renders a brand-mark image for a known provider', () => {
    const { container } = render(<ProviderGlyph providerId="anthropic" />);
    const img = container.querySelector('img');
    expect(img).toBeInTheDocument();
    expect(img).toHaveAttribute('src');
  });

  it('renders a monogram tile for an unknown provider', () => {
    const { container } = render(<ProviderGlyph providerId="unknownco" name="Unknown Co" />);
    expect(container.querySelector('img')).toBeNull();
    // first two letters of the name, uppercased
    expect(container.textContent).toBe('UN');
  });

  it('falls back to providerId when name is absent', () => {
    const { container } = render(<ProviderGlyph providerId="zz-custom" />);
    expect(container.textContent).toBe('ZZ');
  });

  it('produces a deterministic tile color for the same id', () => {
    const a = render(<ProviderGlyph providerId="repeatable" />).container.firstElementChild;
    const b = render(<ProviderGlyph providerId="repeatable" />).container.firstElementChild;
    expect(a?.className).toBe(b?.className);
  });

  it('merges a custom className', () => {
    const { container } = render(
      <ProviderGlyph providerId="unknownco" className="my-glyph" />,
    );
    expect(container.firstElementChild).toHaveClass('my-glyph');
  });
});

describe('ProviderGlyph monogram contrast', () => {
  it('pairs every one of the six tile colours with its own text colour', () => {
    // Render ids until every palette slot has been drawn, so each of the six
    // pairs is actually checked rather than whichever slots a fixed list hits.
    const seen = new Map<string, Element>();
    for (let i = 0; i < 200 && seen.size < 6; i += 1) {
      const tile = render(<ProviderGlyph providerId={`unvendored-${i}`} />).container
        .firstElementChild;
      const background = /\bbg-(chart-\d)\b/.exec(tile?.className ?? '')?.[1];
      if (tile && background && !seen.has(background)) seen.set(background, tile);
    }

    expect([...seen.keys()].sort()).toEqual([
      'chart-1',
      'chart-2',
      'chart-3',
      'chart-4',
      'chart-5',
      'chart-6',
    ]);
    for (const [background, tile] of seen) {
      expect(tile).toHaveClass(`text-${background}-fg`);
      expect(tile).not.toHaveClass('text-white');
    }
  });
});
