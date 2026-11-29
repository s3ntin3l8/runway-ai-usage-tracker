import { cn } from '@/lib/cn';

interface PageHeaderProps {
  /** @deprecated Prefer children for custom layouts; retained for existing page headers. */
  title?: string;
  /** @deprecated Prefer children for custom layouts; retained for existing page headers. */
  description?: string;
  /** @deprecated Prefer children for custom layouts; retained for existing page headers. */
  leading?: React.ReactNode;
  /** @deprecated Prefer children for custom layouts; retained for existing page headers. */
  actions?: React.ReactNode;
  className?: string;
  sticky?: boolean;
  children?: React.ReactNode;
}

/**
 * The page title and its one-line description, as every page header shows
 * them. Exported for pages that lay their header out with `children` (to wrap
 * their controls on a phone) and still want the standard title.
 */
export function PageHeaderTitle({
  title,
  description,
}: {
  title: string;
  description?: string;
}) {
  return (
    <div className="min-w-0">
      <h1 className="truncate text-[15px] font-semibold tracking-tight">{title}</h1>
      {description ? <p className="truncate text-xs text-fg-subtle">{description}</p> : null}
    </div>
  );
}

export function PageHeader({
  title,
  description,
  leading,
  actions,
  className,
  sticky = true,
  children,
}: PageHeaderProps) {
  return (
    <header
      className={cn(
        // The optional position lets pages keep the shared header structure
        // while opting out of pinning when embedded in a scroll region.
        // min-h-14, not h-14: the box is border-box, so a fixed height would
        // SUBTRACT the safe-area inset instead of adding to it — on a notched
        // iPhone in standalone PWA mode (inset ~47px) the title and the action
        // row would overflow the 56px band and collide with the page. A
        // minimum lets the band grow to fit the inset plus its content.
        // pt-[env(safe-area-inset-top)] covers the notch in standalone iOS.
        cn(
          'flex min-h-14 items-center justify-between gap-3 border-b border-edge bg-canvas/90 px-4 pt-[env(safe-area-inset-top)] backdrop-blur-sm lg:px-8',
          sticky && 'sticky top-0 z-20',
        ),
        className,
      )}
    >
      {children ?? (title ? (
        <>
          <div className="flex min-w-0 items-center gap-3">
            {leading}
            <PageHeaderTitle title={title} description={description} />
          </div>
          {actions ? (
            <div className="min-w-0 max-w-[72vw] shrink-0 overflow-x-auto lg:max-w-none">
              <div className="flex w-max items-center gap-2">{actions}</div>
            </div>
          ) : null}
        </>
      ) : null)}
    </header>
  );
}
