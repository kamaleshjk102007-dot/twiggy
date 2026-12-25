import { ApiError, apiFetch, apiJson, parseError } from "@/lib/api/client";
import { ENDPOINTS } from "@/lib/api/config";
import type { GenieChatRequest, GenieStreamEvent } from "@/types";

export interface GenieChatResponse {
  conversationId: string;
  messageId: string;
  content: string;
  toolExecutions: NonNullable<import("@/types").ChatMessage["toolExecutions"]>;
  recommendations: NonNullable<import("@/types").ChatMessage["recommendations"]>;
  confirmation: import("@/types").OrderConfirmation | null;
}

export const genieApi = {
  chat: (input: GenieChatRequest) =>
    apiJson<GenieChatResponse>(ENDPOINTS.genie.chat, { method: "POST", body: input }),

  stream: async (
    input: GenieChatRequest,
    handlers: { onEvent: (event: GenieStreamEvent) => void; signal?: AbortSignal },
  ): Promise<void> => {
    const res = await apiFetch(ENDPOINTS.genie.stream, {
      method: "POST",
      body: input,
      signal: handlers.signal,
    });
    if (!res.ok) throw await parseError(res);
    if (!res.body) throw new ApiError("The server did not return a stream.", 0, "NO_STREAM");

    const reader = res.body.getReader();
    const decoder = new TextDecoder();
    let buffer = "";

    try {
      while (true) {
        const { value, done } = await reader.read();
        if (done) break;
        buffer += decoder.decode(value, { stream: true });

        // SSE frames are separated by a blank line
        let boundary = buffer.indexOf("\n\n");
        while (boundary !== -1) {
          const frame = buffer.slice(0, boundary);
          buffer = buffer.slice(boundary + 2);
          for (const line of frame.split("\n")) {
            const trimmed = line.trim();
            if (!trimmed.startsWith("data:")) continue;
            const payload = trimmed.slice(5).trim();
            if (!payload || payload === "[DONE]") continue;
            try {
              handlers.onEvent(JSON.parse(payload) as GenieStreamEvent);
            } catch {
              // ignore malformed frames
            }
          }
          boundary = buffer.indexOf("\n\n");
        }
      }
    } catch (err) {
      if ((err as { name?: string })?.name === "AbortError") return;
      throw err;
    }
  },
};
