// One account row in the provider detail dialog: identity, credential badges,
// and the Edit / Pause (Resume) collection / Remove menu.

import type { Dispatch, SetStateAction } from 'react';
import * as DropdownMenu from '@radix-ui/react-dropdown-menu';
import { Ellipsis, Pause, Pencil, Play, Trash2 } from 'lucide-react';
import { toast } from 'sonner';
import type { ProviderAccount, ProviderConfig } from '@/api/types';
import { Badge } from '@/components/ui/Badge';
import { Button } from '@/components/ui/Button';
import { cn } from '@/lib/cn';
import { accountSubtitle, displayAccountName } from '@/lib/accountDisplay';
import { claudeConnectionLabel } from '@/lib/providerFamilies';
import { AccountInitial } from './AccountInitial';
import { credentialProblemTitle } from './credentialProblemTitle';

export interface ProviderDetailAccountDetailProps {
  account: ProviderAccount;
  provider: ProviderConfig;
  connections?: ProviderConfig[];
  credentialProblems?: Record<string, string>;
  menuFor: string | null;
  setMenuFor: Dispatch<SetStateAction<string | null>>;
  setEditingDiscovered: Dispatch<SetStateAction<ProviderAccount | null>>;
  setDiscoveredLabel: Dispatch<SetStateAction<string>>;
  providerOf: (account: ProviderAccount) => ProviderConfig | null;
  setEditingAccount: Dispatch<SetStateAction<ProviderAccount | null>>;
  setAccountEnabled: {
    isPending: boolean;
    mutate: (vars: { account: ProviderAccount; next: boolean }) => void;
  };
  setPendingDelete: Dispatch<SetStateAction<ProviderAccount | null>>;
}

const menuItem =
  'flex w-full cursor-pointer items-center gap-2 rounded-sm px-2 py-1.5 text-left text-[13px] outline-none data-[disabled]:cursor-not-allowed data-[disabled]:opacity-50 data-[highlighted]:bg-surface-2';

export function ProviderDetailAccountDetail({
  account,
  provider,
  connections,
  credentialProblems,
  menuFor,
  setMenuFor,
  setEditingDiscovered,
  setDiscoveredLabel,
  providerOf,
  setEditingAccount,
  setAccountEnabled,
  setPendingDelete,
}: ProviderDetailAccountDetailProps) {
  const isMenuOpen = menuFor === account.account_id;
  const unaddressable = account.source !== 'discovered' && !providerOf(account);
  return (
    <li className="flex items-center gap-3 rounded-sm border border-edge bg-surface-1 px-3 py-2.5">
      <AccountInitial account={account} />
      <div className="min-w-0 flex-1">
        <p className="truncate text-[13px] font-medium">
          {displayAccountName(account)}
        </p>
        {accountSubtitle(account) ? (
          <p className="truncate text-[11px] text-fg-subtle">
            {accountSubtitle(account)}
          </p>
        ) : null}
        {connections && connections.length > 1 ? (
          <p className="mt-0.5 truncate text-[11px] text-fg-subtle">
            {claudeConnectionLabel(account.provider_id ?? provider.provider_id)}
          </p>
        ) : null}
        {account.credential_source_labels?.length ? (
          <p className="mt-0.5 truncate text-[11px] text-fg-subtle">
            Discovered: {account.credential_source_labels.join(', ')}
          </p>
        ) : null}
        {account.is_orphaned ? (
          <p className="mt-0.5 text-[11px] text-warning">
            No usage data — safe to remove
          </p>
        ) : null}
        {account.awaiting_credential ? (
          <p className="mt-0.5 truncate text-[11px] text-fg-subtle">
            Set up ahead of its credential: nothing is collected until one that proves this
            account arrives.
          </p>
        ) : null}
      </div>
      <div className="flex shrink-0 items-center gap-1.5">
        {account.awaiting_credential ? <Badge variant="neutral">awaiting credential</Badge> : null}
        {account.api_key_set ? (
          <Badge
            variant={credentialProblems?.[account.account_id] ? 'critical' : 'ok'}
            title={credentialProblemTitle(credentialProblems?.[account.account_id])}
          >
            key
          </Badge>
        ) : null}
        {account.session_cookie_set ? (
          <Badge
            variant={credentialProblems?.[account.account_id] ? 'critical' : 'ok'}
            title={credentialProblemTitle(credentialProblems?.[account.account_id])}
          >
            cookie
          </Badge>
        ) : null}
        {account.source === 'discovered' ? (
          <Badge variant="ok">auto</Badge>
        ) : (
          <Badge variant={account.enabled ? 'accent' : 'neutral'}>
            {account.enabled ? 'collecting' : 'paused'}
          </Badge>
        )}
      </div>
      <DropdownMenu.Root
        open={isMenuOpen}
        onOpenChange={(open) => setMenuFor(open ? account.account_id : null)}
      >
        <DropdownMenu.Trigger asChild>
          <Button
            size="icon-sm"
            variant="ghost"
            aria-label={`Actions for ${displayAccountName(account)}`}
          >
            <Ellipsis className="size-4" />
          </Button>
        </DropdownMenu.Trigger>
        {/* Portaled, so the dialog's scrolling body cannot clip the menu. It
            sits above the dialog (z-50) and its overlay. */}
        <DropdownMenu.Portal>
          <DropdownMenu.Content
            align="end"
            sideOffset={4}
            className="z-[60] min-w-40 rounded-lg border border-edge bg-overlay p-1 shadow-md"
          >
            <DropdownMenu.Item
              // An account the dialog cannot address has no provider to
              // open. Marked disabled for assistive tech and dimmed, but
              // still selectable: a disabled item swallows the click and
              // says nothing, and the operator is better served by being
              // told why.
              aria-disabled={unaddressable}
              className={cn(menuItem, 'aria-disabled:opacity-50')}
              onSelect={() => {
                if (account.source === 'discovered') {
                  setEditingDiscovered(account);
                  setDiscoveredLabel(account.account_label ?? '');
                } else if (providerOf(account)) {
                  setEditingAccount(account);
                } else {
                  toast.error(
                    `Cannot edit ${displayAccountName(account)} — its provider is not available`,
                  );
                }
              }}
            >
              <Pencil className="size-3.5 text-fg-muted" aria-hidden />
              Edit
            </DropdownMenu.Item>
            {account.source !== 'discovered' ? (
              <>
                <DropdownMenu.Item
                  // Same as Edit: an account the dialog cannot address is
                  // dimmed but still says why, instead of a raw error.
                  aria-disabled={unaddressable}
                  className={cn(menuItem, 'aria-disabled:opacity-50')}
                  disabled={setAccountEnabled.isPending}
                  onSelect={() => {
                    if (unaddressable) {
                      toast.error(
                        `Cannot ${account.enabled ? 'pause' : 'resume'} ${displayAccountName(account)} — its provider is not available`,
                      );
                      return;
                    }
                    setAccountEnabled.mutate({ account, next: !account.enabled });
                  }}
                >
                  {account.enabled ? (
                    <Pause className="size-3.5 text-fg-muted" aria-hidden />
                  ) : (
                    <Play className="size-3.5 text-fg-muted" aria-hidden />
                  )}
                  {account.enabled ? 'Pause collection' : 'Resume collection'}
                </DropdownMenu.Item>
                <DropdownMenu.Item
                  className={cn(menuItem, 'text-critical data-[highlighted]:bg-critical/10')}
                  onSelect={() => setPendingDelete(account)}
                >
                  <Trash2 className="size-3.5" aria-hidden />
                  Remove…
                </DropdownMenu.Item>
              </>
            ) : null}
          </DropdownMenu.Content>
        </DropdownMenu.Portal>
      </DropdownMenu.Root>
    </li>
  );
}
