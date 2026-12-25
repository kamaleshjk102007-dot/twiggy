"use client";

import * as React from "react";
import { CheckCircle2, Link2, ShieldCheck, Unlink } from "lucide-react";
import { useRouter, useSearchParams } from "next/navigation";
import { accountConnectionsApi } from "@/features/auth/connections-api";
import { ApiError } from "@/lib/api/client";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { Badge } from "@/components/ui/badge";

function messageFrom(error: unknown, fallback: string) {
  return error instanceof ApiError ? error.message : fallback;
}

export function AccountConnections() {
  const router = useRouter();
  const searchParams = useSearchParams();
  const callbackResult = searchParams.get("chatgpt_link");
  const callbackHandled = React.useRef(false);
  const [connected, setConnected] = React.useState<boolean | null>(null);
  const [loading, setLoading] = React.useState(true);
  const [starting, setStarting] = React.useState(false);
  const [disconnecting, setDisconnecting] = React.useState(false);
  const [showReauthentication, setShowReauthentication] = React.useState(false);
  const [password, setPassword] = React.useState("");
  const [notice, setNotice] = React.useState<{ kind: "success" | "error"; text: string } | null>(null);

  React.useEffect(() => {
    if (callbackResult === "complete" && !callbackHandled.current) {
      callbackHandled.current = true;
      setLoading(false);
      setNotice(null);
      accountConnectionsApi
        .completeChatGPT()
        .then(() => {
          setConnected(true);
          setNotice({ kind: "success", text: "ChatGPT is connected to your Twiggy account." });
        })
        .catch((error: unknown) => {
          setNotice({ kind: "error", text: messageFrom(error, "We could not finish connecting ChatGPT. Start again.") });
        })
        .finally(() => router.replace("/profile", { scroll: false }));
      return;
    }

    if (callbackResult) {
      setNotice({
        kind: "error",
        text:
          callbackResult === "cancelled"
            ? "Logto sign-in was cancelled. Your Twiggy account was not changed."
            : "We could not verify that Logto account. Start again from Profile.",
      });
      router.replace("/profile", { scroll: false });
      return;
    }

    let active = true;
    accountConnectionsApi
      .get()
      .then((data) => {
        if (active) setConnected(data.chatgpt.connected);
      })
      .catch((error: unknown) => {
        if (active) {
          setNotice({ kind: "error", text: messageFrom(error, "Connection status could not be loaded.") });
        }
      })
      .finally(() => {
        if (active) setLoading(false);
      });
    return () => {
      active = false;
    };
  }, [callbackResult, router]);

  async function connect() {
    setStarting(true);
    setNotice(null);
    try {
      const result = await accountConnectionsApi.startChatGPT();
      window.location.assign(result.authorizationUrl);
    } catch (error) {
      setNotice({ kind: "error", text: messageFrom(error, "ChatGPT could not be connected right now.") });
      setStarting(false);
    }
  }

  async function refreshStatus() {
    setLoading(true);
    setNotice(null);
    try {
      const data = await accountConnectionsApi.get();
      setConnected(data.chatgpt.connected);
    } catch (error) {
      setNotice({ kind: "error", text: messageFrom(error, "Connection status could not be loaded.") });
    } finally {
      setLoading(false);
    }
  }

  async function disconnect(event: React.FormEvent<HTMLFormElement>) {
    event.preventDefault();
    setDisconnecting(true);
    setNotice(null);
    try {
      await accountConnectionsApi.unlinkChatGPT(password);
      setConnected(false);
      setPassword("");
      setShowReauthentication(false);
      setNotice({ kind: "success", text: "ChatGPT has been disconnected from your Twiggy account." });
    } catch (error) {
      setNotice({ kind: "error", text: messageFrom(error, "ChatGPT could not be disconnected.") });
    } finally {
      setDisconnecting(false);
    }
  }

  return (
    <div className="rounded-xl border border-border p-4 sm:p-5">
      <div className="flex flex-wrap items-start justify-between gap-4">
        <div className="flex min-w-0 items-start gap-3">
          <span className="flex h-10 w-10 shrink-0 items-center justify-center rounded-xl bg-primary-soft text-primary-text">
            <Link2 aria-hidden />
          </span>
          <div className="min-w-0">
            <div className="flex flex-wrap items-center gap-2">
              <h3 className="text-sm font-semibold text-foreground">ChatGPT</h3>
              {!loading && connected === true && (
                <Badge variant="success"><CheckCircle2 className="h-3 w-3" aria-hidden /> Connected</Badge>
              )}
              {!loading && connected === false && <Badge>Not connected</Badge>}
              {loading && <span className="text-xs text-muted-foreground" role="status">Checking connection…</span>}
            </div>
            <p className="mt-1 max-w-xl text-sm text-muted-foreground">
              Connect your Twiggy account to use your own cart and orders through ChatGPT.
            </p>
          </div>
        </div>

        {!loading && connected === false && (
          <Button onClick={connect} loading={starting} disabled={starting}>
            <ShieldCheck aria-hidden /> Connect ChatGPT
          </Button>
        )}
        {!loading && connected === true && !showReauthentication && (
          <Button variant="outline" onClick={() => setShowReauthentication(true)}>
            <Unlink aria-hidden /> Disconnect
          </Button>
        )}
        {!loading && connected === null && (
          <Button variant="outline" onClick={refreshStatus}>Check status again</Button>
        )}
      </div>

      {showReauthentication && connected && (
        <form onSubmit={disconnect} className="mt-4 rounded-xl bg-muted/60 p-4">
          <label htmlFor="connection-password" className="text-sm font-medium text-foreground">
            Confirm your Twiggy password to disconnect
          </label>
          <div className="mt-2 flex flex-col gap-2 sm:flex-row">
            <Input
              id="connection-password"
              type="password"
              autoComplete="current-password"
              value={password}
              onChange={(event) => setPassword(event.target.value)}
              minLength={8}
              maxLength={72}
              required
              className="sm:max-w-sm"
            />
            <Button type="submit" variant="destructive" loading={disconnecting} disabled={disconnecting || !password}>
              Confirm disconnect
            </Button>
            <Button type="button" variant="ghost" onClick={() => { setShowReauthentication(false); setPassword(""); }}>
              Keep connected
            </Button>
          </div>
        </form>
      )}

      {notice && (
        <p
          className={`mt-4 rounded-lg px-3 py-2 text-sm ${
            notice.kind === "success" ? "bg-success-soft text-success-text" : "bg-danger-soft text-danger-text"
          }`}
          role={notice.kind === "error" ? "alert" : "status"}
          aria-live="polite"
        >
          {notice.text}
        </p>
      )}
    </div>
  );
}
