import {
  useRef,
  useState,
  type KeyboardEvent,
  type ReactNode,
  type RefObject,
} from "react";
import { ChevronDown, History, ImageOff, Images, Search } from "lucide-react";
import { Button } from "@/components/ui/button";
import {
  Popover,
  PopoverContent,
  PopoverTrigger,
} from "@/components/ui/popover";
import { cn } from "@/lib/utils";
import { textDirection } from "@/lib/textDirection";
import { useDirection, useT } from "@/store/settingsStore";

export interface MediaItem {
  id: string;
  label: string;
  thumbnail: string;
  /** Short fact in the corner of the thumbnail, such as a duration. */
  meta?: string;
}

/** Below this many items, looking is faster than searching. */
const SEARCH_FROM = 9;

function Thumbnail({ src, className }: { src: string; className?: string }) {
  const [failed, setFailed] = useState(false);
  return failed ? (
    <span
      className={cn(
        "flex items-center justify-center bg-secondary text-muted-foreground",
        className,
      )}
    >
      <ImageOff className="size-4" />
    </span>
  ) : (
    <img
      src={src}
      alt=""
      loading="lazy"
      className={cn("bg-secondary object-cover", className)}
      onError={() => setFailed(true)}
    />
  );
}

/** Search when the list is long, and arrow keys between the items. */
function PickerList({
  items,
  columns,
  label,
  header,
  className,
  children,
}: {
  items: MediaItem[];
  columns: number;
  label: string;
  header?: ReactNode;
  className?: string;
  children: (item: MediaItem) => ReactNode;
}) {
  const t = useT();
  const rtl = useDirection() === "rtl";
  const [query, setQuery] = useState("");
  const list = useRef<HTMLDivElement>(null);
  const search = useRef<HTMLInputElement>(null);
  const typed = useRef({ text: "", at: 0 });
  const words = query.trim().toLocaleLowerCase();
  const shown = words
    ? items.filter((item) => item.label.toLocaleLowerCase().includes(words))
    : items;

  /** Typing jumps to an item, or goes to the search field if there is one. */
  function type(event: KeyboardEvent, buttons: HTMLButtonElement[]) {
    if (event.key.length !== 1) return;
    if (event.ctrlKey || event.metaKey || event.altKey) return;
    const { text, at } = typed.current;
    const fresh = event.timeStamp - at > 1000;
    // A space presses the focused item unless it continues a word.
    if (event.key === " " && (fresh || !text)) return;
    if (search.current) {
      // Focus moves before the character lands, so the field receives it.
      search.current.focus();
      return;
    }
    event.preventDefault();
    const word = (fresh ? "" : text) + event.key.toLocaleLowerCase();
    typed.current = { text: word, at: event.timeStamp };
    // The same letter again steps through the items that start with it.
    const repeat = [...word].every((letter) => letter === word[0]);
    const from =
      buttons.indexOf(document.activeElement as HTMLButtonElement) +
      (repeat ? 1 : 0);
    const prefix = repeat ? word[0] : word;
    for (let i = 0; i < buttons.length; i++) {
      const at = (Math.max(from, 0) + i) % buttons.length;
      if (shown[at].label.trim().toLocaleLowerCase().startsWith(prefix)) {
        buttons[at].focus();
        return;
      }
    }
  }

  function move(event: KeyboardEvent) {
    const buttons = Array.from(
      list.current?.querySelectorAll<HTMLButtonElement>("button") ?? [],
    );
    if (event.key.length === 1) return type(event, buttons);
    const at = buttons.indexOf(document.activeElement as HTMLButtonElement);
    const inline = columns > 1 ? (rtl ? -1 : 1) : 0;
    const step = {
      ArrowDown: columns,
      ArrowUp: -columns,
      ArrowRight: inline,
      ArrowLeft: -inline,
    }[event.key];
    const next =
      event.key === "Home"
        ? 0
        : event.key === "End"
          ? buttons.length - 1
          : step
            ? at + step
            : -1;
    if (!buttons[next]) return;
    event.preventDefault();
    buttons[next].focus();
  }

  return (
    <>
      {header}
      {items.length >= SEARCH_FROM && (
        <div className="flex h-10 shrink-0 items-center gap-2 border-b border-border/60 px-3">
          <Search className="size-3.5 shrink-0 text-muted-foreground" />
          <input
            ref={search}
            type="search"
            value={query}
            aria-label={t("studio.searchList")}
            placeholder={t("studio.searchList")}
            onChange={(event) => setQuery(event.target.value)}
            onKeyDown={(event) => {
              // Enter must not submit the form this list opened from.
              if (event.key === "Enter") event.preventDefault();
              if (event.key !== "ArrowDown") return;
              event.preventDefault();
              list.current?.querySelector("button")?.focus();
            }}
            className="min-w-0 flex-1 bg-transparent text-[13px] outline-none placeholder:text-muted-foreground"
          />
        </div>
      )}
      {words && (
        <p role="status" className="sr-only">
          {t("studio.searchCount", { count: shown.length })}
        </p>
      )}
      {shown.length ? (
        <div
          ref={list}
          role="group"
          aria-label={label}
          onKeyDown={move}
          className={cn("min-h-0 overflow-y-auto", className)}
        >
          {shown.map(children)}
        </div>
      ) : (
        <p className="p-6 text-center text-xs text-muted-foreground">
          {t("studio.searchEmpty")}
        </p>
      )}
    </>
  );
}

/** Chooses a picture or video by how it looks. */
export function MediaPicker({
  items,
  value = "",
  onSelect,
  onClear,
  placeholder,
  disabled,
  "aria-label": ariaLabel,
}: {
  items: MediaItem[];
  value?: string;
  onSelect: (id: string) => void;
  /** Allows going back to no choice. */
  onClear?: () => void;
  placeholder: string;
  disabled?: boolean;
  "aria-label"?: string;
}) {
  const t = useT();
  const [open, setOpen] = useState(false);
  const current = items.find((item) => item.id === value);
  const name = ariaLabel ?? placeholder;
  return (
    <Popover open={open} onOpenChange={setOpen}>
      <PopoverTrigger asChild>
        <button
          type="button"
          disabled={disabled || !items.length}
          aria-label={current ? `${name}: ${current.label}` : name}
          className="flex h-9 w-full min-w-0 items-center gap-2 rounded-lg border border-border/70 bg-background/70 px-3 text-start text-[13px] font-normal text-foreground outline-none transition-colors hover:border-border hover:bg-surface-hover focus-visible:ring-2 focus-visible:ring-ring/60 disabled:pointer-events-none disabled:opacity-50 data-[state=open]:border-primary/50"
        >
          {current ? (
            <Thumbnail
              key={current.id}
              src={current.thumbnail}
              className="-ms-1.5 size-6 shrink-0 rounded"
            />
          ) : (
            <Images className="size-4 shrink-0 text-muted-foreground" />
          )}
          <span
            dir="auto"
            className={cn(
              "align-interface min-w-0 flex-1 truncate",
              !current && "text-muted-foreground",
            )}
          >
            {current?.label ?? placeholder}
          </span>
          <ChevronDown className="size-3.5 shrink-0 text-muted-foreground" />
        </button>
      </PopoverTrigger>
      <PopoverContent aria-label={name}>
        <PickerList
          items={items}
          columns={3}
          label={name}
          className="grid auto-rows-max grid-cols-3 gap-2 p-2"
          header={
            onClear &&
            current && (
              <div className="flex shrink-0 justify-end border-b border-border/60 p-1.5">
                <Button
                  type="button"
                  variant="ghost"
                  size="xs"
                  onClick={() => {
                    onClear();
                    setOpen(false);
                  }}
                >
                  {t("studio.clearChoice")}
                </Button>
              </div>
            )
          }
        >
          {(item) => (
            <button
              key={item.id}
              type="button"
              title={item.label}
              aria-label={
                item.meta ? `${item.label}, ${item.meta}` : item.label
              }
              aria-pressed={item.id === value}
              onClick={() => {
                onSelect(item.id);
                setOpen(false);
              }}
              className={cn(
                "min-w-0 overflow-hidden rounded-lg border text-start outline-none transition-colors focus-visible:ring-2 focus-visible:ring-ring",
                item.id === value
                  ? "border-primary bg-primary/10"
                  : "border-border/70 hover:border-primary/40 hover:bg-surface-hover",
              )}
            >
              <span className="relative block">
                <Thumbnail src={item.thumbnail} className="aspect-4/3 w-full" />
                {item.meta && (
                  <span className="absolute bottom-1 end-1 rounded bg-black/75 px-1 text-[11px] tabular-nums text-white">
                    {item.meta}
                  </span>
                )}
              </span>
              <span
                dir="auto"
                className="align-interface block truncate px-1.5 py-1 text-[11px] text-muted-foreground"
              >
                {item.label}
              </span>
            </button>
          )}
        </PickerList>
      </PopoverContent>
    </Popover>
  );
}

/** Reuses an earlier prompt. Focus moves to the prompt, ready to edit. */
export function RecentPrompts({
  items,
  onSelect,
  disabled,
  promptRef,
}: {
  items: MediaItem[];
  onSelect: (id: string) => void;
  disabled?: boolean;
  promptRef: RefObject<HTMLTextAreaElement | null>;
}) {
  const t = useT();
  const [open, setOpen] = useState(false);
  const chosen = useRef(false);
  return (
    <Popover open={open} onOpenChange={setOpen}>
      <PopoverTrigger asChild>
        <Button
          type="button"
          variant="ghost"
          size="sm"
          disabled={disabled}
          aria-label={t("images.recentPrompts")}
        >
          <History className="size-3.5" />
          {t("images.recent")}
        </Button>
      </PopoverTrigger>
      <PopoverContent
        aria-label={t("images.recentPrompts")}
        onCloseAutoFocus={(event) => {
          if (!chosen.current) return;
          chosen.current = false;
          event.preventDefault();
          promptRef.current?.focus();
        }}
      >
        <PickerList
          items={items}
          columns={1}
          label={t("images.recentPrompts")}
          className="p-1"
        >
          {(item) => (
            <button
              key={item.id}
              type="button"
              title={item.label}
              onClick={() => {
                chosen.current = true;
                onSelect(item.id);
                setOpen(false);
              }}
              className="flex w-full items-center gap-2.5 rounded-lg p-1.5 text-start text-[13px] leading-snug outline-none transition-colors hover:bg-surface-hover focus-visible:bg-accent focus-visible:ring-2 focus-visible:ring-inset focus-visible:ring-ring/60"
            >
              <Thumbnail
                src={item.thumbnail}
                className="size-10 shrink-0 rounded-md"
              />
              <span
                dir={textDirection(item.label)}
                className="align-interface line-clamp-2"
              >
                {item.label}
              </span>
            </button>
          )}
        </PickerList>
      </PopoverContent>
    </Popover>
  );
}
