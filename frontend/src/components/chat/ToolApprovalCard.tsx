import { useId, useState } from "react";
import { ShieldQuestion } from "lucide-react";
import {
  answerApproval,
  type ApprovalDecision,
  type ToolApproval,
} from "@/api/approvalsClient";
import { Button } from "@/components/ui/button";
import { useT } from "@/store/settingsStore";

export function ApprovalDetails({
  details,
  label,
}: {
  details: string;
  label: string;
}) {
  return (
    <div>
      <p className="text-[11.5px] text-muted-foreground">{label}</p>
      <pre
        dir="ltr"
        tabIndex={0}
        className="mt-1 max-h-64 overflow-auto whitespace-pre-wrap wrap-anywhere rounded-lg border border-border/60 bg-secondary/40 p-2.5 text-start font-mono text-[12px] text-foreground outline-none focus-visible:ring-2 focus-visible:ring-ring/60"
      >
        {details}
      </pre>
    </div>
  );
}

/** Asks before an action outside the app runs. The answer waits for it. */
export function ToolApprovalCard({ approval }: { approval: ToolApproval }) {
  const t = useT();
  const title = useId();
  const [sent, setSent] = useState<ApprovalDecision | null>(null);
  const [problem, setProblem] = useState<"closed" | "failed" | null>(null);

  const answer = async (decision: ApprovalDecision) => {
    if (!approval.id) return;
    setSent(decision);
    setProblem(null);
    try {
      // The card goes away when the chat reports the answer.
      if (!(await answerApproval(approval.id, decision))) setProblem("closed");
    } catch {
      setSent(null);
      setProblem("failed");
    }
  };

  return (
    <section
      aria-labelledby={title}
      className="my-2 rounded-xl border border-border/70 bg-card p-4"
    >
      <div className="flex items-start gap-2.5">
        <ShieldQuestion className="mt-0.5 size-4 shrink-0 text-primary" />
        <div className="min-w-0 flex-1">
          <h3 id={title} className="text-[13.5px] font-medium text-foreground">
            {t("approval.title")}
          </h3>
          <p className="mt-0.5 wrap-anywhere text-[13px] text-foreground">
            <bdi>{approval.action}</bdi>
            <span className="text-muted-foreground">
              {" · "}
              <bdi>{approval.service}</bdi>
            </span>
          </p>
        </div>
      </div>
      <div className="mt-3">
        <ApprovalDetails
          details={approval.details}
          label={t("approval.details")}
        />
      </div>
      <div className="mt-3 flex flex-wrap gap-2">
        <Button
          size="sm"
          disabled={sent !== null}
          onClick={() => void answer("once")}
        >
          {t("approval.once")}
        </Button>
        <Button
          size="sm"
          variant="outline"
          disabled={sent !== null}
          onClick={() => void answer("always")}
        >
          {t("approval.always")}
        </Button>
        <Button
          size="sm"
          variant="outline"
          disabled={sent !== null}
          onClick={() => void answer("denied")}
        >
          {t("approval.deny")}
        </Button>
      </div>
      <p className="mt-2 text-[11.5px] text-muted-foreground">
        {t("approval.alwaysHint")}
      </p>
      {problem && (
        <p role="alert" className="mt-2 text-[12px] text-danger">
          {t(`approval.${problem}`)}
        </p>
      )}
    </section>
  );
}
