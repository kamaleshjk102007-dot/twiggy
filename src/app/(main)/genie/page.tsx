import type { Metadata } from "next";
import * as React from "react";
import { GenieChat } from "@/components/genie/genie-chat";

export const metadata: Metadata = {
  title: "Genie",
  description: "Tell Genie what you crave. It searches restaurants, checks your preferences and confirms before ordering.",
};

export default function GeniePage() {
  return (
    <React.Suspense fallback={null}>
      <GenieChat />
    </React.Suspense>
  );
}
