"use client";

import { AlertCircle, Sparkles } from "lucide-react";
import { ToolExecutionCard } from "./tool-execution-card";
import { RecommendationCard } from "./recommendation-card";
import { ConfirmationCard } from "./confirmation-card";
import { useCartStore } from "@/stores/cart-store";
import { cn } from "@/lib/utils";
import type { ChatMessage as ChatMessageType } from "@/types";

export function StreamingMessage({ content, streaming }: { content: string; streaming: boolean }) {
  if (!content) {
    return streaming ? (
      <span className="inline-flex items-center gap-1.5 py-1" aria-label="Genie is thinking">
        <span className="h-1.5 w-1.5 rounded-full bg-primary animate-blinking" />
        <span className="h-1.5 w-1.5 rounded-full bg-primary animate-blinking [animation-delay:150ms]" />
        <span className="h-1.5 w-1.5 rounded-full bg-primary animate-blinking [animation-delay:300ms]" />
      </span>
    ) : null;
  }
  return (
    <div className="whitespace-pre-wrap text-sm leading-relaxed text-foreground">
      {content}
      {streaming && <span className="ml-0.5 inline-block h-4 w-[2px] translate-y-0.5 bg-primary animate-blinking" aria-hidden />}
    </div>
  );
}

export function ChatMessage({
  message,
  onDismissConfirmation,
  onConfirmationPlaced,
  isNewestConfirmation = true,
}: {
  message: ChatMessageType;
  onDismissConfirmation?: () => void;
  onConfirmationPlaced?: (orderId: string) => void;
  /** Older previews in the same conversation are replaced by the newest one. */
  isNewestConfirmation?: boolean;
}) {
  const refreshCart = useCartStore((s) => s.load);

  if (message.role === "user") {
    return (
      <div className="flex justify-end animate-fade-up">
        <div className="max-w-[85%] rounded-2xl rounded-br-md bg-foreground px-4 py-2.5 text-sm leading-relaxed text-brand-foreground shadow-soft">
          {message.content}
        </div>
      </div>
    );
  }

  const streaming = message.status === "streaming";
  const tools = message.toolExecutions ?? [];
  const recommendations = message.recommendations ?? [];

  return (
    <div className="flex gap-3 animate-fade-up">
      <span
        aria-hidden
        className="mt-0.5 flex h-7 w-7 shrink-0 items-center justify-center rounded-lg bg-primary-soft text-primary"
      >
        <Sparkles className="h-4 w-4" />
      </span>
      <div className="min-w-0 flex-1 space-y-3">
        <p className="text-xs font-medium text-muted-foreground">Genie</p>

        {tools.length > 0 && (
          <div className="space-y-1.5" aria-label="Actions Genie took">
            {tools.map((tool) => (
              <ToolExecutionCard key={tool.id} tool={tool} />
            ))}
          </div>
        )}

        {(message.content || streaming) && (
          <div
            className={cn(
              message.status === "error" &&
                "rounded-xl border border-danger/25 bg-danger-soft p-3 text-danger-text",
            )}
          >
            {message.status === "error" && message.content ? (
              <div className="flex items-start gap-2 text-sm">
                <AlertCircle className="mt-0.5 h-4 w-4 shrink-0" aria-hidden />
                <p className="leading-relaxed">{message.content}</p>
              </div>
            ) : (
              <StreamingMessage content={message.content} streaming={streaming} />
            )}
          </div>
        )}

        {recommendations.length > 0 && (
          <div className={cn("grid gap-2.5", recommendations.length > 1 && "sm:grid-cols-2")}>
            {recommendations.map((rec) => (
              <RecommendationCard key={rec.dishId} recommendation={rec} onAdded={() => void refreshCart()} />
            ))}
          </div>
        )}

        {message.confirmation &&
          (isNewestConfirmation ? (
            <ConfirmationCard
              confirmation={message.confirmation}
              onDismiss={onDismissConfirmation}
              onPlaced={onConfirmationPlaced}
            />
          ) : (
            <p className="rounded-xl border border-border bg-background px-3.5 py-2.5 text-xs text-muted-foreground">
              This order preview was replaced by a newer update in this conversation.
            </p>
          ))}
      </div>
    </div>
  );
}
