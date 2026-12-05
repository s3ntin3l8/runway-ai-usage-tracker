// Settings shell: desktop = two-pane (section nav + content), mobile =
// iOS-style list → subpage. Sections are nested routes for deep links.

import { Navigate, NavLink, Route, Routes, useLocation, useNavigate } from 'react-router';
import {
  ArrowLeft,
  ChevronRight,
  FileClock,
  HeartPulse,
  Info,
  KeyRound,
  KeySquare,
  Palette,
  Plug,
  Settings2,
  Webhook as WebhookIcon,
  type LucideIcon,
} from 'lucide-react';
import { Button } from '@/components/ui/Button';
import { PageHeader } from '@/components/layout/PageHeader';
import { useIsDesktop } from '@/hooks/useMediaQuery';
import { cn } from '@/lib/cn';
import { AboutSection } from './sections/AboutSection';
import { ApiKeysSection } from './sections/ApiKeysSection';
import { AuditSection } from './sections/AuditSection';
import { CredentialsSection } from './sections/credentials/CredentialsSection';
import { DataHealthSection } from './sections/DataHealthSection';
import { DisplaySection } from './sections/DisplaySection';
import { ProvidersSection } from './sections/ProvidersSection';
import { SystemSection } from './sections/SystemSection';
import { WebhooksSection } from './sections/WebhooksSection';

interface Section {
  slug: string;
  label: string;
  description: string;
  icon: LucideIcon;
  element: React.ReactNode;
}

const SECTIONS: Section[] = [
  {
    slug: 'providers',
    label: 'Providers',
    description: 'API keys, cookies, collection strategies',
    icon: Plug,
    element: <ProvidersSection />,
  },
  {
    slug: 'credentials',
    label: 'Credentials',
    description: 'Where each account\'s credentials and data come from',
    icon: KeyRound,
    element: <CredentialsSection />,
  },
  {
    slug: 'api-keys',
    label: 'API keys',
    description: 'Read-only keys for scripts and schedulers',
    icon: KeySquare,
    element: <ApiKeysSection />,
  },
  {
    slug: 'webhooks',
    label: 'Alerts',
    description: 'Discord / Slack threshold & credential alerts',
    icon: WebhookIcon,
    element: <WebhooksSection />,
  },
  {
    slug: 'system',
    label: 'System',
    description: 'Polling, timezone, maintenance',
    icon: Settings2,
    element: <SystemSection />,
  },
  {
    slug: 'display',
    label: 'Display',
    description: 'Theme',
    icon: Palette,
    element: <DisplaySection />,
  },
  {
    slug: 'audit',
    label: 'Audit log',
    description: 'Recorded admin mutations',
    icon: FileClock,
    element: <AuditSection />,
  },
  {
    slug: 'data-health',
    label: 'Data health',
    description: 'Database checks and in-app fixes',
    icon: HeartPulse,
    element: <DataHealthSection />,
  },
  {
    slug: 'about',
    label: 'About',
    description: 'Version and collector status',
    icon: Info,
    element: <AboutSection />,
  },
];

export function SettingsPage() {
  const isDesktop = useIsDesktop();
  const location = useLocation();
  const navigate = useNavigate();
  const atIndex = /\/settings\/?$/.test(location.pathname);

  // On mobile subpages: show the section label as the title and a back button.
  const activeSection = !atIndex
    ? SECTIONS.find((s) => location.pathname.endsWith(`/${s.slug}`))
    : undefined;
  const showBack = !isDesktop && !atIndex;

  // The section links, shared by the desktop pane and the mobile index list.
  const sectionLinks = SECTIONS.map((s) => (
    <NavLink
      key={s.slug}
      to={`/settings/${s.slug}`}
      className={({ isActive }) =>
        cn(
          'flex min-h-11 items-center gap-3 rounded-sm px-2.5 py-2 transition-colors duration-150',
          isActive && isDesktop
            ? 'bg-surface-3 text-fg'
            : 'text-fg-muted hover:bg-surface-2 hover:text-fg',
        )
      }
    >
      <s.icon className="size-4 shrink-0" aria-hidden />
      <span className="min-w-0 flex-1">
        <span className="block text-[13px] font-medium text-fg">{s.label}</span>
        <span className="block truncate text-[11px] text-fg-subtle lg:hidden">
          {s.description}
        </span>
      </span>
      <ChevronRight className="size-4 text-fg-subtle lg:hidden" aria-hidden />
    </NavLink>
  ));

  return (
    <>
      <PageHeader
        title={showBack && activeSection ? activeSection.label : 'Settings'}
        leading={
          showBack ? (
            <Button
              variant="ghost"
              size="icon-sm"
              onClick={() => void navigate('/settings')}
              className="-ml-1"
              aria-label="Back to Settings"
            >
              <ArrowLeft className="size-4" aria-hidden />
            </Button>
          ) : undefined
        }
      />
      <div className="lg:flex">
        {/* Desktop: a persistent section pane beside the content. */}
        {isDesktop ? (
          <nav
            aria-label="Settings sections"
            className="flex flex-col gap-0.5 p-3 lg:w-60 lg:shrink-0 lg:border-r lg:border-edge lg:p-4"
          >
            {sectionLinks}
          </nav>
        ) : null}

        <div className="min-w-0 flex-1">
          <Routes>
            {/* Mobile: the index route IS the list, so the section list lives in
                the content pane rather than beside an empty one. The desktop
                pane and this list are never both on screen, so the
                "Settings sections" navigation landmark stays unique. */}
            <Route
              index
              element={
                isDesktop ? (
                  <Navigate to="/settings/providers" replace />
                ) : (
                  <div className="p-4 lg:p-8">
                    <nav aria-label="Settings sections" className="flex flex-col gap-0.5">
                      {sectionLinks}
                    </nav>
                  </div>
                )
              }
            />
            {/* Token health became the Credentials section; keep old deep links alive. */}
            <Route path="tokens" element={<Navigate to="/settings/credentials" replace />} />
            {SECTIONS.map((s) => (
              <Route
                key={s.slug}
                path={s.slug}
                element={<div className="p-4 lg:p-8">{s.element}</div>}
              />
            ))}
            <Route path="*" element={<Navigate to="/settings" replace />} />
          </Routes>
        </div>
      </div>
    </>
  );
}
