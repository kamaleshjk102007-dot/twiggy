"use client";

import * as React from "react";
import { AlertCircle, CheckCircle2, ChevronDown, Loader2, Wrench } from "lucide-react";
import { cn } from "@/lib/utils";
import type { ToolExecution } from "@/types";

function formatDuration(ms?: number) {
  if (typeof ms !== "number") return null;
  return ms < 1000 ? `${ms} ms` : `${(ms / 1000).toFixed(1)} s`;
}

export function ToolExecutionCard({ tool }: { tool: ToolExecution }) {
  const [open, setOpen] = React.useState(false);
  const running = tool.status === "running";
  const failed = tool.status === "error";
  const duration = formatDuration(tool.durationMs);

  return (
    <div
      className={cn(
        "overflow-hidden rounded-xl border text-xs transition-colors",
        failed ? "border-danger/25 bg-danger-soft" : "border-border bg-background",
      )}
    >
      <button
        type="button"
        onClick={() => setOpen((v) => !v)}
        aria-expanded={open}
        className="flex w-full items-center gap-2.5 px-3 py-2.5 text-left"
      >
        <span
          className={cn(
            "flex h-5 w-5 shrink-0 items-center justify-center rounded-md",
            running && "text-primary",
            tool.status === "success" && "text-success",
            failed && "text-danger",
          )}
        >
          {running ? (
            <Loader2 className="h-4 w-4 animate-spin" aria-hidden />
          ) : failed ? (
            <AlertCircle className="h-4 w-4" aria-hidden />
          ) : (
            <CheckCircle2 className="h-4 w-4" aria-hidden />
          )}
        </span>
        <span className="min-w-0 flex-1">
          <span className="block font-medium text-foreground">
            {tool.label}
            <span className="font-normal text-muted-foreground">…</span>
          </span>
          <span className={cn("block truncate", failed ? "text-danger-text" : "text-muted-foreground")}>
            {tool.description}
          </span>
        </span>
        {duration && <span className="shrink-0 tabular-nums text-muted-foreground">{duration}</span>}
        <ChevronDown
          className={cn("h-3.5 w-3.5 shrink-0 text-muted-foreground transition-transform", open && "rotate-180")}
          aria-hidden
        />
      </button>

      {open && (
        <dl className="grid grid-cols-[88px_1fr] gap-x-3 gap-y-1.5 border-t border-border/70 px-3 py-2.5 text-[11px]">
          <dt className="text-muted-foreground">Tool</dt>
          <dd className="flex items-center gap-1.5 font-mono text-foreground">
            <Wrench className="h-3 w-3 text-muted-foreground" aria-hidden /> {tool.name}
          </dd>
          <dt className="text-muted-foreground">Status</dt>
          <dd className={cn("font-medium capitalize", failed ? "text-danger" : tool.status === "success" ? "text-success" : "text-primary")}>
            {running ? "running" : tool.status}
          </dd>
          <dt className="text-muted-foreground">Result</dt>
          <dd className="text-foreground">{tool.description}</dd>
          {duration && (
            <>
              <dt className="text-muted-foreground">Duration</dt>
              <dd className="tabular-nums text-foreground">{duration}</dd>
            </>
          )}
        </dl>
      )}
    </div>
  );
}
