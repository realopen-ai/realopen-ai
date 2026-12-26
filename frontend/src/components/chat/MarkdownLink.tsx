import type { ComponentProps } from "react";
import { answerLink } from "@/lib/answerLink";

/** A link in an answer; other websites open beside the app, not over it. */
export function MarkdownLink({
  node: _node,
  href,
  children,
  ...rest
}: ComponentProps<"a"> & { node?: unknown }) {
  const leads = answerLink(href, window.location.href);
  if (leads === "none") return <>{children}</>;
  return (
    <a
      {...rest}
      href={href}
      {...(leads === "outside" && {
        target: "_blank",
        rel: "noopener noreferrer",
      })}
    >
      {children}
    </a>
  );
}
