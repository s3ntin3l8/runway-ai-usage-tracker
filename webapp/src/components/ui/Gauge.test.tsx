import { render, screen } from '@testing-library/react';
import { Gauge } from './Gauge';

function fill(container: HTMLElement): HTMLElement {
  return container.querySelector('[role="meter"] > div') as HTMLElement;
}

describe('Gauge', () => {
  it('renders a meter with the value and aria text', () => {
    render(<Gauge pct={42} status="ok" />);
    const meter = screen.getByRole('meter');
    expect(meter).toHaveAttribute('aria-valuenow', '42');
    expect(meter).toHaveAttribute('aria-valuetext', '42% used');
  });

  it('names what the meter measures', () => {
    // A bare "42%" tells a screen-reader user nothing about what is at 42%.
    render(<Gauge pct={42} status="ok" label="Claude quota used" />);
    expect(screen.getByRole('meter', { name: 'Claude quota used' })).toBeInTheDocument();
  });

  it('falls back to a generic name when the caller gives none', () => {
    render(<Gauge pct={42} status="ok" />);
    expect(screen.getByRole('meter', { name: 'Quota used' })).toBeInTheDocument();
  });

  it('renders unknown aria text and zero width when pct is null', () => {
    const { container } = render(<Gauge pct={null} status="unknown" />);
    const meter = screen.getByRole('meter');
    expect(meter).toHaveAttribute('aria-valuetext', 'unknown');
    expect(meter).not.toHaveAttribute('aria-valuenow');
    expect(fill(container)).toHaveStyle({ width: '0%' });
  });

  it('treats NaN like null', () => {
    render(<Gauge pct={NaN} status="unknown" />);
    expect(screen.getByRole('meter')).toHaveAttribute('aria-valuetext', 'unknown');
  });

  it('clamps values over 100 to a full bar', () => {
    const { container } = render(<Gauge pct={150} status="critical" />);
    expect(fill(container)).toHaveStyle({ width: '100%' });
  });

  it('clamps negative values to zero', () => {
    const { container } = render(<Gauge pct={-20} status="ok" />);
    expect(fill(container)).toHaveStyle({ width: '0%' });
  });

  it('applies the status fill color', () => {
    const { container } = render(<Gauge pct={50} status="warning" />);
    expect(fill(container).className).toContain('bg-warning');
  });

  it('applies the size height class', () => {
    render(<Gauge pct={50} status="ok" size="xl" />);
    expect(screen.getByRole('meter')).toHaveClass('h-3');
  });

  it('renders a glide marker when glide is within (0,100)', () => {
    const { container } = render(<Gauge pct={50} status="ok" glide={70} />);
    const marker = container.querySelector('[title*="glide-path"]') as HTMLElement;
    expect(marker).toBeInTheDocument();
    expect(marker).toHaveStyle({ left: '70%' });
  });

  it('omits the glide marker at boundary / null values', () => {
    const { container: c0 } = render(<Gauge pct={50} status="ok" glide={0} />);
    expect(c0.querySelector('[title*="glide-path"]')).toBeNull();
    const { container: c100 } = render(<Gauge pct={50} status="ok" glide={100} />);
    expect(c100.querySelector('[title*="glide-path"]')).toBeNull();
    const { container: cNull } = render(<Gauge pct={50} status="ok" glide={null} />);
    expect(cNull.querySelector('[title*="glide-path"]')).toBeNull();
  });

  it('lets the headline marker reach outside the clipped track', () => {
    const { container, rerender } = render(<Gauge pct={50} status="ok" size="2xl" glide={70} />);
    const meter = screen.getByRole('meter');
    expect(meter).toHaveClass('h-[18px]');
    expect(meter).not.toHaveClass('overflow-hidden');
    expect(fill(container)).toHaveClass('overflow-hidden');
    const marker = container.querySelector('[title*="glide-path"]') as HTMLElement;
    expect(marker.parentElement).toBe(meter);
    expect(marker).toHaveStyle({ left: '70%' });

    rerender(<Gauge pct={50} status="ok" size="2xl" />);
    expect(container.querySelector('[title*="glide-path"]')).toBeNull();
  });

  describe('projection', () => {
    const hatch = () => screen.queryByTestId('gauge-projection');

    it('draws the hatch from the used value up to the projection', () => {
      render(<Gauge pct={61} status="ok" projected={89} projectedStatus="warning" />);
      expect(hatch()).toHaveStyle({ right: '11%' });
      expect(hatch()?.style.left).toContain('61%');
      expect(hatch()).toHaveClass('text-warning');
      expect(screen.getByRole('meter')).toHaveAttribute(
        'aria-description',
        'Projected to reach 89% by the reset.',
      );
    });

    it('takes the colour of the fill when the projection has no status', () => {
      render(<Gauge pct={61} status="ok" projected={89} />);
      expect(hatch()).toHaveClass('text-ok');
    });

    it('clamps a projection over 100', () => {
      render(<Gauge pct={61} status="ok" projected={140} />);
      expect(hatch()).toHaveStyle({ right: '0%' });
    });

    it.each([
      ['equal to the used value', 61, 61],
      ['below the used value', 61, 40],
      ['null', 61, null],
      ['NaN', 61, NaN],
      ['set while the usage is unknown', null, 80],
      ['over 100 while the bar is already full', 104, 130],
    ])('draws nothing when the projection is %s', (_, pct, projected) => {
      render(<Gauge pct={pct} status="ok" projected={projected} />);
      expect(hatch()).toBeNull();
      expect(screen.getByRole('meter')).not.toHaveAttribute('aria-description');
    });

    it('describes both the projection and the glide marker', () => {
      render(<Gauge pct={61} status="ok" projected={89} glide={68} />);
      expect(screen.getByRole('meter')).toHaveAttribute(
        'aria-description',
        expect.stringMatching(/^Projected to reach 89% by the reset\. The marker on the bar/),
      );
    });
  });
});
