import type { ReactNode } from "react";
import { Link } from "react-router-dom";
import {
  ArrowLeft,
  Loader2,
  Plus,
  Search,
  type LucideIcon,
} from "lucide-react";

import { MobileMenuButton } from "@/components/layout/Sidebar";
import { Button } from "@/components/ui/button";
import {
  cardClass,
  PageContainer,
  PageHeader,
  PageTabs,
  SectionHeader,
} from "@/components/ui/primitives";
import { cn } from "@/lib/utils";
import { useT } from "@/store/settingsStore";

export type LearnTab =
  "overview" | "notebooks" | "flashcards" | "notes" | "quizzes";

/** Title and tabs of every Learn page. They stay in place between views. */
export function LearnShell({
  active,
  children,
}: {
  active: LearnTab;
  children: ReactNode;
}) {
  const t = useT();
  return (
    <div className="h-full overflow-y-auto bg-background [scrollbar-gutter:stable]">
      <PageContainer>
        <PageHeader
          leading={<MobileMenuButton />}
          title={t("learn.title")}
          description={t("learn.subtitle")}
        />
        <PageTabs
          label={t("learn.title")}
          active={active}
          className="mb-6"
          tabs={(
            ["overview", "notebooks", "flashcards", "notes", "quizzes"] as const
          ).map((key) => ({
            key,
            label: t(`learn.${key}`),
            to: key === "overview" ? "/learn" : `/learn/${key}`,
          }))}
        />
        {children}
      </PageContainer>
    </div>
  );
}

/** One kind of study material: a block of the overview or a whole tab. */
export function LearnCollection({
  recent,
  title,
  search,
  onSearch,
  searchLabel,
  action,
  error,
  children,
}: {
  recent: boolean;
  title: string;
  search: string;
  onSearch: (value: string) => void;
  searchLabel: string;
  action: ReactNode;
  error?: string;
  children: ReactNode;
}) {
  return (
    <section>
      {recent ? (
        <SectionHeader title={title} actions={action} />
      ) : (
        <div className="mb-5 flex items-center gap-2">
          <h2 className="sr-only">{title}</h2>
          <div className="relative min-w-0 flex-1">
            <Search className="pointer-events-none absolute start-3 top-1/2 size-4 -translate-y-1/2 text-muted-foreground" />
            <input
              type="search"
              aria-label={searchLabel}
              placeholder={searchLabel}
              maxLength={200}
              className="h-9 w-full rounded-lg border border-border/70 bg-background ps-9 pe-3 text-[13px] outline-none transition-colors placeholder:text-muted-foreground focus-visible:ring-2 focus-visible:ring-ring/60 [&::-webkit-search-cancel-button]:hidden"
              value={search}
              onChange={(event) => onSearch(event.target.value)}
            />
          </div>
          {action}
        </div>
      )}
      {error && (
        <p role="alert" className="mb-4 text-sm text-danger">
          {error}
        </p>
      )}
      {children}
    </section>
  );
}

/** Main action of a tab; a quiet one inside the overview. */
export function CreateButton({
  recent,
  label,
  busy = false,
  onClick,
}: {
  recent: boolean;
  label: string;
  busy?: boolean;
  onClick: () => void;
}) {
  return (
    <Button
      size={recent ? "sm" : "default"}
      variant={recent ? "outline" : "default"}
      className={cn("shrink-0", !recent && "sm:min-w-38")}
      disabled={busy}
      onClick={onClick}
    >
      {busy ? <Loader2 className="animate-spin" /> : <Plus />}
      {label}
    </Button>
  );
}

const cardSize = "min-h-32";

export function LearnGrid({ children }: { children: ReactNode }) {
  return <div className="grid gap-4 sm:grid-cols-2">{children}</div>;
}

/** The whole card opens the item; `action` stays a control of its own. */
export function LearnCard({
  to,
  icon: Icon,
  title,
  description,
  meta,
  badge,
  action,
}: {
  to: string;
  icon: LucideIcon;
  title: string;
  description?: ReactNode;
  meta: ReactNode;
  badge?: ReactNode;
  action?: ReactNode;
}) {
  return (
    <article
      className={cn(
        cardClass,
        cardSize,
        "relative flex flex-col p-4 transition-colors hover:border-primary/40 focus-within:border-primary/40",
      )}
    >
      <div className="flex items-center gap-2.5">
        <Icon className="size-4 shrink-0 text-muted-foreground" />
        <h3 className="min-w-0 flex-1 truncate text-[13.5px] font-medium">
          <Link
            to={to}
            dir="auto"
            className="outline-none after:absolute after:inset-0 after:rounded-2xl focus-visible:after:ring-2 focus-visible:after:ring-ring/60"
          >
            {title}
          </Link>
        </h3>
        {badge}
      </div>
      {description && (
        <p
          dir="auto"
          className="mt-2 line-clamp-2 text-[13px] leading-relaxed text-muted-foreground"
        >
          {description}
        </p>
      )}
      <div className="mt-auto flex min-h-11 items-end justify-between gap-3 pt-3">
        <div className="min-w-0 text-xs leading-relaxed text-muted-foreground">
          {meta}
        </div>
        {action && <div className="relative shrink-0">{action}</div>}
      </div>
    </article>
  );
}

/** Holds the place of the cards while they load. */
export function LearnCardsLoading({ count = 4 }: { count?: number }) {
  const t = useT();
  return (
    <div role="status">
      <span className="sr-only">{t("learn.loading")}</span>
      <LearnGrid>
        {Array.from({ length: count }, (_, index) => (
          <div
            key={index}
            aria-hidden="true"
            className={cn(cardClass, cardSize, "motion-safe:animate-pulse")}
          />
        ))}
      </LearnGrid>
    </div>
  );
}

export function LearnBack({
  label,
  onClick,
}: {
  label: string;
  onClick: () => void;
}) {
  return (
    <Button
      variant="ghost"
      size="sm"
      className="-ms-2.5 mb-3 text-muted-foreground"
      onClick={onClick}
    >
      <ArrowLeft className="rtl:rotate-180" />
      {label}
    </Button>
  );
}

/** Top of a single deck, note or quiz. */
export function LearnDetailHeader({
  back,
  onBack,
  title,
  description,
  meta,
  actions,
}: {
  back: string;
  onBack: () => void;
  title: ReactNode;
  description?: ReactNode;
  meta?: ReactNode;
  actions?: ReactNode;
}) {
  return (
    <header className="mb-6">
      <LearnBack label={back} onClick={onBack} />
      <div className="flex flex-wrap items-start justify-between gap-x-4 gap-y-3">
        <div className="min-w-0 flex-1 basis-60">
          <h2
            dir="auto"
            className="break-words text-lg font-semibold leading-8"
          >
            {title}
          </h2>
          {description && (
            <p
              dir="auto"
              className="mt-1 text-sm leading-relaxed text-muted-foreground"
            >
              {description}
            </p>
          )}
        </div>
        {actions && (
          <div className="flex shrink-0 items-center gap-2">{actions}</div>
        )}
      </div>
      {meta && (
        <div className="mt-2 flex flex-wrap items-center gap-x-3 gap-y-1 text-xs text-muted-foreground">
          {meta}
        </div>
      )}
    </header>
  );
}

/** Loading or failed state of a single deck, note or quiz. */
export function LearnDetailPending({
  back,
  onBack,
  error,
}: {
  back: string;
  onBack: () => void;
  error?: string;
}) {
  const t = useT();
  return (
    <>
      <LearnBack label={back} onClick={onBack} />
      {error ? (
        <p role="alert" className="text-sm text-danger">
          {error}
        </p>
      ) : (
        <div role="status">
          <span className="sr-only">{t("learn.loading")}</span>
          <div
            aria-hidden="true"
            className="h-8 w-60 max-w-full rounded-lg bg-card motion-safe:animate-pulse"
          />
          <div
            aria-hidden="true"
            className={cn(cardClass, "mt-8 h-60 motion-safe:animate-pulse")}
          />
        </div>
      )}
    </>
  );
}
