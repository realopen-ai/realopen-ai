import type { InputHTMLAttributes } from "react";
import { Upload } from "lucide-react";
import { cn } from "@/lib/utils";
import { useT } from "@/store/settingsStore";
import { buttonVariants } from "./button";

/** The browser's own file field speaks its language, not the app's. */
export function FileButton({
  label,
  className,
  ...input
}: { label?: string } & Omit<
  InputHTMLAttributes<HTMLInputElement>,
  "type" | "size"
>) {
  const t = useT();
  return (
    <label
      className={cn(
        buttonVariants({ variant: "secondary", size: "sm" }),
        "relative shrink-0 focus-within:ring-2 focus-within:ring-ring/60",
        input.disabled && "opacity-50",
        className,
      )}
    >
      <Upload aria-hidden />
      {label ??
        t(input.multiple ? "models.local.chooseFiles" : "common.chooseFile")}
      {/* It covers the button, so a file can also be dropped on it. */}
      <input
        {...input}
        type="file"
        title=""
        className="absolute inset-0 w-full cursor-pointer text-[0] opacity-0 disabled:cursor-default"
      />
    </label>
  );
}
