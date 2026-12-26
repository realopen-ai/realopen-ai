import { Fragment, useId, useState, type ReactNode } from "react";
import * as SelectPrimitive from "@radix-ui/react-select";
import { Check, ChevronDown, ChevronUp } from "lucide-react";

import { cn } from "@/lib/utils";
import { useDirection } from "@/store/settingsStore";

export interface SelectOption<T extends string | number> {
  value: T;
  label: string;
  /** Quiet second line, shown in the open menu only. */
  description?: ReactNode;
  /** Sits before the label in the menu and in the closed control. */
  icon?: ReactNode;
  disabled?: boolean;
  /** Options next to each other with the same group share a heading. */
  group?: string;
}

/** Radix reserves the empty string for "nothing chosen". */
const EMPTY = "__empty__";
const toKey = (value: string | number) =>
  value === "" ? EMPTY : String(value);

const scrollButton =
  "flex h-6 items-center justify-center text-muted-foreground [&_svg]:size-3.5";

/** The app's own menu for choosing one value, in place of the system one. */
export function Select<T extends string | number>({
  value,
  options,
  onValueChange,
  placeholder,
  size = "default",
  disabled,
  id,
  className,
  "aria-label": ariaLabel,
}: {
  value: T;
  options: SelectOption<T>[];
  onValueChange: (value: T) => void;
  placeholder?: string;
  size?: "default" | "sm";
  disabled?: boolean;
  id?: string;
  className?: string;
  "aria-label"?: string;
}) {
  const dir = useDirection();
  const base = useId();
  // In full screen, only what is inside the full-screen element is visible.
  const [container, setContainer] = useState<HTMLElement>();
  const current = options.find((option) => option.value === value);
  const groups: { label?: string; options: SelectOption<T>[] }[] = [];
  for (const option of options) {
    const last = groups[groups.length - 1];
    if (last && last.label === option.group) last.options.push(option);
    else groups.push({ label: option.group, options: [option] });
  }

  return (
    <SelectPrimitive.Root
      dir={dir}
      value={current ? toKey(current.value) : ""}
      disabled={disabled}
      onOpenChange={(open) => {
        if (open)
          setContainer(
            (document.fullscreenElement as HTMLElement | null) ?? undefined,
          );
      }}
      onValueChange={(key) => {
        const next = options.find((option) => toKey(option.value) === key);
        if (next) onValueChange(next.value);
      }}
    >
      <SelectPrimitive.Trigger
        id={id}
        aria-label={ariaLabel}
        className={cn(
          "flex w-full min-w-0 items-center gap-2 rounded-lg border border-border/70 bg-background/70 text-start font-normal text-foreground outline-none transition-colors hover:border-border hover:bg-surface-hover focus-visible:ring-2 focus-visible:ring-ring/60 disabled:pointer-events-none disabled:opacity-50 data-[state=open]:border-primary/50",
          size === "sm" ? "h-8 px-2.5 text-xs" : "h-9 px-3 text-[13px]",
          className,
        )}
      >
        {current?.icon}
        <span dir="auto" className="align-interface min-w-0 flex-1 truncate">
          <SelectPrimitive.Value
            placeholder={
              <span className="text-muted-foreground">{placeholder}</span>
            }
          >
            {current?.label}
          </SelectPrimitive.Value>
        </span>
        <ChevronDown className="size-3.5 shrink-0 text-muted-foreground" />
      </SelectPrimitive.Trigger>
      <SelectPrimitive.Portal container={container}>
        <SelectPrimitive.Content
          position="popper"
          sideOffset={4}
          collisionPadding={8}
          className="dropdown-menu-fade z-50 max-h-[min(20rem,var(--radix-select-content-available-height))] w-max min-w-(--radix-select-trigger-width) max-w-[min(22rem,calc(100vw-1rem))] overflow-hidden rounded-xl border border-border bg-popover text-popover-foreground shadow-lg shadow-black/40"
        >
          <SelectPrimitive.ScrollUpButton className={scrollButton}>
            <ChevronUp />
          </SelectPrimitive.ScrollUpButton>
          <SelectPrimitive.Viewport className="p-1">
            {groups.map((group, index) => {
              const items = group.options.map((option) => (
                <SelectPrimitive.Item
                  key={option.value}
                  value={toKey(option.value)}
                  disabled={option.disabled}
                  textValue={option.label}
                  aria-describedby={
                    option.description
                      ? `${base}-${toKey(option.value)}`
                      : undefined
                  }
                  className="relative flex min-h-8 cursor-default select-none items-center gap-2 rounded-lg py-1.5 pe-8 ps-2 text-[13px] outline-none data-[disabled]:text-muted-foreground data-[highlighted]:bg-accent"
                >
                  {option.icon}
                  <span className="min-w-0 flex-1">
                    <span
                      dir="auto"
                      className="align-interface line-clamp-2 break-words"
                    >
                      <SelectPrimitive.ItemText>
                        {option.label}
                      </SelectPrimitive.ItemText>
                    </span>
                    {option.description && (
                      <span
                        id={`${base}-${toKey(option.value)}`}
                        className="mt-0.5 block text-[11px] leading-snug text-muted-foreground"
                      >
                        {option.description}
                      </span>
                    )}
                  </span>
                  <SelectPrimitive.ItemIndicator className="absolute end-2">
                    <Check className="size-3.5 text-primary" />
                  </SelectPrimitive.ItemIndicator>
                </SelectPrimitive.Item>
              ));
              return group.label ? (
                <SelectPrimitive.Group key={index}>
                  <SelectPrimitive.Label className="px-2 pb-1 pt-2 text-[11px] font-medium text-muted-foreground">
                    {group.label}
                  </SelectPrimitive.Label>
                  {items}
                </SelectPrimitive.Group>
              ) : (
                <Fragment key={index}>{items}</Fragment>
              );
            })}
          </SelectPrimitive.Viewport>
          <SelectPrimitive.ScrollDownButton className={scrollButton}>
            <ChevronDown />
          </SelectPrimitive.ScrollDownButton>
        </SelectPrimitive.Content>
      </SelectPrimitive.Portal>
    </SelectPrimitive.Root>
  );
}
