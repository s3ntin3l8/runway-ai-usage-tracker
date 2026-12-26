import { render, screen } from '@testing-library/react';
import { StatTile } from './StatTile';

describe('StatTile', () => {
  it('renders label and value', () => {
    render(<StatTile label="Tokens" value="1.2M" />);
    expect(screen.getByText('Tokens')).toBeInTheDocument();
    expect(screen.getByText('1.2M')).toBeInTheDocument();
  });

  it('renders a hint when provided', () => {
    render(<StatTile label="Cost" value="$5" hint="this month" />);
    expect(screen.getByText('this month')).toBeInTheDocument();
  });

  it('shows a skeleton instead of the value when loading', () => {
    const { container } = render(<StatTile label="Cost" value="$5" loading />);
    expect(screen.queryByText('$5')).not.toBeInTheDocument();
    expect(container.querySelector('.animate-shimmer')).toBeInTheDocument();
  });

  it('puts a change beside the value, and the hint after what it is measured against', () => {
    const change = { direction: 'up', amount: '14%', against: 'vs 1–14 Sep' } as const;
    const { rerender } = render(<StatTile label="Cost" value="$5" hint="EOM" change={change} />);
    expect(screen.getByText('$5').parentElement).toHaveTextContent('$5↑ up 14%');
    expect(screen.getByText(/vs 1–14 Sep/)).toHaveTextContent('vs 1–14 Sep · EOM');
    rerender(<StatTile label="Cost" value="$5" hint="EOM" change={change} loading />);
    expect(screen.queryByText(/vs 1–14 Sep/)).not.toBeInTheDocument();
  });

  it('tints the value by status', () => {
    render(<StatTile label="Usage" value="95%" status="critical" />);
    expect(screen.getByText('95%')).toHaveClass('text-critical');
  });

  it('lets the hint wrap under the value and a long value wrap inside the tile', () => {
    render(<StatTile label="Remaining" value="No API key configured" hint="zai" />);
    const value = screen.getByText('No API key configured');
    // The row wraps, so the hint drops under the value instead of truncating.
    expect(value.parentElement).toHaveClass('flex-wrap');
    // A provider-supplied phrase must wrap within the tile, never paint past it.
    expect(value).not.toHaveClass('whitespace-nowrap');
    expect(value).toHaveClass('min-w-0', 'max-w-full', 'break-words');
  });

  it('leaves the value untinted for ok/no status', () => {
    render(<StatTile label="Usage" value="10%" />);
    expect(screen.getByText('10%').className).not.toContain('text-critical');
  });
});
