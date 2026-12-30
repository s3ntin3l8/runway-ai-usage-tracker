import { fireEvent, render, screen } from '@testing-library/react';
import type { LoadableQuery } from '@/components/ui/queryState';
import { RankingCard } from './RankingCard';
import { TOKENS_COST_OPTIONS } from './rankOptions';

interface Rows {
  items: string[];
}

function query(overrides: Partial<LoadableQuery<Rows>> = {}): LoadableQuery<Rows> {
  return {
    data: undefined,
    error: null,
    isError: false,
    refetch: vi.fn(),
    ...overrides,
  };
}

describe('RankingCard', () => {
  it('renders the title, metric control and children when data arrives', () => {
    const onChange = vi.fn();
    render(
      <RankingCard
        title="Top 2 models · Last 7 days"
        query={query({ data: { items: ['a', 'b'] } })}
        control={{
          value: 'tokens',
          options: TOKENS_COST_OPTIONS,
          onChange,
          label: 'Top models metric',
        }}
        isEmpty={(data) => data.items.length === 0}
        emptyText="Nothing here."
      >
        {(data) => <div>{data.items.join(', ')}</div>}
      </RankingCard>,
    );
    expect(screen.getByText('Top 2 models · Last 7 days')).toBeInTheDocument();
    expect(screen.getByText('a, b')).toBeInTheDocument();
    fireEvent.click(screen.getByRole('radio', { name: 'Cost' }));
    expect(onChange).toHaveBeenCalledWith('cost');
  });

  it('shows the loading slot while there is no data yet', () => {
    render(
      <RankingCard
        title="Top"
        query={query()}
        loading={<span>loading...</span>}
        emptyText="Empty"
      >
        {() => null}
      </RankingCard>,
    );
    expect(screen.getByText('loading...')).toBeInTheDocument();
  });

  it('shows the error with retry instead of the empty state when the request fails', () => {
    const refetch = vi.fn();
    render(
      <RankingCard
        title="Top"
        query={query({ error: new Error('boom'), isError: true, refetch })}
        isEmpty={() => true}
        emptyText="No data in this range."
      >
        {() => <div>rows</div>}
      </RankingCard>,
    );
    expect(
      screen.getByRole('heading', { level: 3, name: 'Could not load this data' }),
    ).toBeInTheDocument();
    expect(screen.getByText('boom')).toBeInTheDocument();
    expect(screen.queryByText('No data in this range.')).not.toBeInTheDocument();
    fireEvent.click(screen.getByRole('button', { name: 'Retry' }));
    expect(refetch).toHaveBeenCalledTimes(1);
  });

  it('shows the empty text when the loaded data is empty', () => {
    render(
      <RankingCard
        title="Top"
        query={query({ data: { items: [] } })}
        isEmpty={(data) => data.items.length === 0}
        emptyText="No data in this range."
      >
        {() => <div>rows</div>}
      </RankingCard>,
    );
    expect(screen.getByText('No data in this range.')).toBeInTheDocument();
    expect(screen.queryByText('rows')).not.toBeInTheDocument();
  });

  it('applies headerClassName to the card header', () => {
    render(
      <RankingCard
        title="Top projects"
        query={query({ data: { items: ['x'] } })}
        headerClassName="flex-wrap"
        emptyText="Empty"
      >
        {(data) => <div>{data.items.join(', ')}</div>}
      </RankingCard>,
    );
    expect(screen.getByText('Top projects').closest('div')).toHaveClass('flex-wrap');
  });

  it('renders the header aside when there is no metric control', () => {
    render(
      <RankingCard
        title="Top tools"
        query={query({ data: { items: ['x'] } })}
        headerAction={<span>Claude tool use</span>}
        emptyText="Empty"
      >
        {(data) => <div>{data.items.join(', ')}</div>}
      </RankingCard>,
    );
    expect(screen.getByText('Claude tool use')).toBeInTheDocument();
    expect(screen.getByText('x')).toBeInTheDocument();
  });
});
