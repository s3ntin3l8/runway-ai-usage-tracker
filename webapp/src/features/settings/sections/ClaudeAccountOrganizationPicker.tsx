import { useEffect, useRef, useState } from 'react';
import { getClaudeAccountOrganizations, type ClaudeOrganization } from '@/api/endpoints';
import { Button } from '@/components/ui/Button';
import { HelperText, Label } from '@/components/ui/Input';
import { errorMessage } from '@/lib/errorMessage';

// The organization of a saved claude.ai account whose session the server holds (a
// pasted cookie, or CLAUDE_SESSION_TOKEN) and which reaches several (#1427). The
// session never reaches the browser: the server proves it and lists what it reaches.
export function ClaudeAccountOrganizationPicker({ accountId, value, onSelect }: {
  accountId: string;
  value: string;
  onSelect: (id: string) => void;
}) {
  const [organizations, setOrganizations] = useState<ClaudeOrganization[]>([]);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const inflight = useRef<AbortController | null>(null);
  useEffect(() => () => inflight.current?.abort(), []);

  const load = async () => {
    inflight.current?.abort();
    const ac = new AbortController();
    inflight.current = ac;
    setLoading(true);
    setError(null);
    try {
      const data = await getClaudeAccountOrganizations(accountId, ac.signal);
      if (ac.signal.aborted) return;
      setOrganizations(data.organizations);
      if (data.organizations.length === 1) onSelect(data.organizations[0].id);
      if (data.organizations.length === 0) {
        setError('This session reaches no organization with usage to collect.');
      }
    } catch (err) {
      if (!ac.signal.aborted) setError(errorMessage(err, 'Could not load organizations'));
    } finally {
      if (!ac.signal.aborted) setLoading(false);
    }
  };

  return (
    <div className="flex flex-col gap-1.5">
      <Label htmlFor="acct-claude-organization">Claude organization</Label>
      <HelperText>
        Not chosen yet. A session that reaches several organizations collects nothing until
        one is picked.
      </HelperText>
      {organizations.length > 0 ? (
        <select
          id="acct-claude-organization"
          value={value}
          onChange={(e) => onSelect(e.target.value)}
          className="h-9 rounded-md border border-border bg-surface-1 px-3 text-sm text-fg"
        >
          <option value="">Select an organization</option>
          {organizations.map((org) => (
            <option key={org.id} value={org.id}>{org.name}</option>
          ))}
        </select>
      ) : (
        <Button type="button" variant="secondary" size="sm" loading={loading} onClick={() => void load()}>
          Load organizations
        </Button>
      )}
      {error ? <HelperText error>{error}</HelperText> : null}
    </div>
  );
}
