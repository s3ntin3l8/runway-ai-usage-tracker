import { render, screen } from '@testing-library/react';
import { MonthChangeLabel } from './MonthChangeLabel';

describe('MonthChangeLabel', () => {
  it.each([
    ['up', '↑'],
    ['down', '↓'],
  ] as const)('shows an arrow for %s and says the word instead', (direction, arrow) => {
    render(<MonthChangeLabel change={{ direction, amount: '14%', against: '' }} />);
    expect(screen.getByText(arrow)).toHaveAttribute('aria-hidden', 'true');
    expect(screen.getByText(direction)).toHaveClass('sr-only');
  });

  it('says when nothing changed', () => {
    render(<MonthChangeLabel change={{ direction: 'same', amount: '', against: '' }} />);
    expect(screen.getByText('same')).toBeInTheDocument();
  });
});
