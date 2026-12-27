import { Card, CardContent, CardHeader, CardTitle } from '@/components/ui/Card';
import { LoadError } from '@/components/ui/QueryBoundary';
import { loadFailed } from '@/components/ui/queryState';
import { Table, TBody, TD, TH, THead, TR } from '@/components/ui/Table';
import { formatTokens } from '@/lib/format';
import { useUsageSource } from '@/hooks/useUsageSource';
import { useSidecars } from '@/features/fleet/queries';
import { useProviderAnomalies } from './queries';

export function ProviderAnomalies({
  providerId,
  accountId,
}: {
  providerId: string;
  accountId: string;
}) {
  const [sidecarId] = useUsageSource();
  const sidecars = useSidecars();
  const anomalies = useProviderAnomalies(providerId, accountId);
  const spikes = anomalies.data?.anomalies ?? [];
  const selectedSourceWasRemoved =
    Boolean(sidecarId) &&
    sidecarId !== 'local' &&
    sidecars.isSuccess &&
    !sidecars.data.sidecars.some((sidecar) => sidecar.sidecar_id === sidecarId);

  if (loadFailed(anomalies)) {
    return (
      <Card>
        <CardHeader>
          <CardTitle>Usage anomalies</CardTitle>
        </CardHeader>
        <LoadError queries={[anomalies]} />
      </Card>
    );
  }

  // No spike is no news. A removed source is, because it hides the spikes.
  if (spikes.length === 0 && !selectedSourceWasRemoved) return null;

  return (
    <Card>
      <CardHeader>
        <CardTitle>Usage anomalies</CardTitle>
        {anomalies.data ? (
          <span className="text-[11px] text-fg-subtle">
            today vs prior {anomalies.data.lookback_days} days
          </span>
        ) : null}
      </CardHeader>
      {spikes.length === 0 ? (
        <CardContent>
          <p className="py-6 text-center text-xs text-fg-subtle" role="status">
            The selected source is no longer registered. Choose All sources to view current
            anomalies.
          </p>
        </CardContent>
      ) : (
        <Table>
          <THead>
            <TR>
              <TH>Model</TH>
              <TH className="text-right">Today</TH>
              <TH className="text-right">Mean</TH>
              <TH className="text-right">z-score</TH>
            </TR>
          </THead>
          <TBody>
            {spikes.map((anomaly, index) => (
              <TR key={`${anomaly.model_id}-${index}`}>
                <TD className="text-xs">{anomaly.model_id}</TD>
                <TD className="text-right font-mono tabular">
                  {formatTokens(anomaly.today_tokens)}
                </TD>
                <TD className="text-right font-mono tabular">
                  {formatTokens(anomaly.historical_mean_tokens)}
                </TD>
                <TD className="text-right font-mono tabular text-warning">
                  {anomaly.z_score_tokens.toFixed(1)}σ
                </TD>
              </TR>
            ))}
          </TBody>
        </Table>
      )}
    </Card>
  );
}
