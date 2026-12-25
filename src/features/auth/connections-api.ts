import { apiJson } from "@/lib/api/client";
import { ENDPOINTS } from "@/lib/api/config";

export interface AccountConnectionStatus {
  chatgpt: {
    connected: boolean;
    connectedAt: string | null;
  };
}

export const accountConnectionsApi = {
  get: () =>
    apiJson<AccountConnectionStatus>(ENDPOINTS.accountConnections.status, {
      credentials: "include",
    }),

  startChatGPT: () =>
    apiJson<{ authorizationUrl: string }>(ENDPOINTS.accountConnections.startChatGPT, {
      method: "POST",
      credentials: "include",
    }),

  completeChatGPT: () =>
    apiJson<AccountConnectionStatus>(ENDPOINTS.accountConnections.completeChatGPT, {
      method: "POST",
      credentials: "include",
    }),

  unlinkChatGPT: (password: string) =>
    apiJson<AccountConnectionStatus>(ENDPOINTS.accountConnections.unlinkChatGPT, {
      method: "DELETE",
      body: { password },
      credentials: "include",
    }),
};
