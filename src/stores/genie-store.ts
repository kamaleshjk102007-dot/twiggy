"use client";

import { create } from "zustand";
import { persist, createJSONStorage } from "zustand/middleware";
import { uid } from "@/lib/utils";
import type { ChatMessage, Conversation } from "@/types";

interface GenieState {
  conversations: Conversation[];
  activeId: string | null;
  hydrated: boolean;
  setHydrated: (v: boolean) => void;
  createConversation: () => string;
  setActive: (id: string | null) => void;
  deleteConversation: (id: string) => void;
  appendMessage: (convId: string, message: ChatMessage) => void;
  updateMessage: (convId: string, messageId: string, updater: (m: ChatMessage) => ChatMessage) => void;
  setRemoteId: (convId: string, remoteId: string) => void;
  clearAll: () => void;
}

export const useGenieStore = create<GenieState>()(
  persist(
    (set) => ({
      conversations: [],
      activeId: null,
      hydrated: false,

      setHydrated: (v) => set({ hydrated: v }),

      createConversation: () => {
        const id = uid("conv");
        const conv: Conversation = { id, title: "New conversation", updatedAt: new Date().toISOString(), messages: [] };
        set((s) => ({ conversations: [conv, ...s.conversations], activeId: id }));
        return id;
      },

      setActive: (id) => set({ activeId: id }),

      deleteConversation: (id) =>
        set((s) => {
          const conversations = s.conversations.filter((c) => c.id !== id);
          return {
            conversations,
            activeId: s.activeId === id ? null : s.activeId,
          };
        }),

      appendMessage: (convId, message) =>
        set((s) => ({
          conversations: s.conversations.map((c) =>
            c.id === convId
              ? {
                  ...c,
                  title:
                    c.title === "New conversation" && message.role === "user"
                      ? message.content.slice(0, 42) + (message.content.length > 42 ? "…" : "")
                      : c.title,
                  updatedAt: new Date().toISOString(),
                  messages: [...c.messages, message],
                }
              : c,
          ),
        })),

      updateMessage: (convId, messageId, updater) =>
        set((s) => ({
          conversations: s.conversations.map((c) =>
            c.id === convId
              ? {
                  ...c,
                  updatedAt: new Date().toISOString(),
                  messages: c.messages.map((m) => (m.id === messageId ? updater(m) : m)),
                }
              : c,
          ),
        })),

      setRemoteId: (convId, remoteId) =>
        set((s) => ({
          conversations: s.conversations.map((c) => (c.id === convId ? { ...c, remoteId } : c)),
        })),

      clearAll: () => set({ conversations: [], activeId: null }),
    }),
    {
      name: "twiggy-genie",
      storage: createJSONStorage(() => localStorage),
      partialize: (s) => ({ conversations: s.conversations.slice(0, 20), activeId: s.activeId }),
      onRehydrateStorage: () => (state) => {
        state?.setHydrated(true);
      },
    },
  ),
);
