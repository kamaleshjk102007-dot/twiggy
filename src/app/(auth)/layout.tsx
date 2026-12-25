import Link from "next/link";
import { Sparkles, ShieldCheck, Timer } from "lucide-react";
import { Logo } from "@/components/layout/logo";
import { AuthRedirect } from "@/components/auth/auth-redirect";
import { ThemeToggle } from "@/components/theme/theme-toggle";

export default function AuthLayout({ children }: { children: React.ReactNode }) {
  return (
    <div className="grid min-h-dvh lg:grid-cols-[1.05fr_1fr]">
      <AuthRedirect />
      <aside className="relative hidden flex-col justify-between overflow-hidden bg-showcase p-12 text-white lg:flex">
        <img
          src="/images/hero.jpg"
          alt=""
          aria-hidden
          className="pointer-events-none absolute inset-0 h-full w-full object-cover opacity-25"
        />
        <div
          aria-hidden
          className="pointer-events-none absolute inset-0 bg-gradient-to-br from-showcase/95 via-showcase/80 to-showcase/60"
        />
        <div
          aria-hidden
          className="pointer-events-none absolute -bottom-32 -right-32 h-96 w-96 rounded-full bg-primary/20 blur-3xl"
        />

        <Link href="/" aria-label="Twiggy home" className="relative w-fit [&_span:last-child]:text-white">
          <Logo />
        </Link>

        <div className="relative max-w-md">
          <p className="mb-4 inline-flex items-center gap-1.5 rounded-full border border-white/15 bg-white/5 px-3 py-1 text-xs font-medium text-white/85 backdrop-blur-sm">
            <Sparkles className="h-3.5 w-3.5 text-primary" aria-hidden /> Meet Genie, your food AI
          </p>
          <h1 className="text-balance font-display text-4xl font-semibold leading-[1.12] tracking-[-0.025em]">
            Good food starts with a conversation.
          </h1>
          <p className="mt-4 text-balance text-base leading-relaxed text-white/70">
            Tell Genie what you&apos;re craving. It searches real menus, checks your dietary needs and
            allergens, and only places an order when you approve it.
          </p>

          <ul className="mt-10 space-y-4 text-sm text-white/80">
            <li className="flex items-start gap-3">
              <span className="mt-0.5 flex h-7 w-7 shrink-0 items-center justify-center rounded-lg border border-white/10 bg-white/10">
                <Sparkles className="h-3.5 w-3.5 text-primary" aria-hidden />
              </span>
              <span>
                <strong className="font-medium text-white">Natural requests.</strong> “Spicy under ₹300,
                no peanuts, vegetarian.”
              </span>
            </li>
            <li className="flex items-start gap-3">
              <span className="mt-0.5 flex h-7 w-7 shrink-0 items-center justify-center rounded-lg border border-white/10 bg-white/10">
                <ShieldCheck className="h-3.5 w-3.5 text-primary" aria-hidden />
              </span>
              <span>
                <strong className="font-medium text-white">Safety first.</strong> Dietary and allergen
                data is verified by the backend before Genie recommends a dish.
              </span>
            </li>
            <li className="flex items-start gap-3">
              <span className="mt-0.5 flex h-7 w-7 shrink-0 items-center justify-center rounded-lg border border-white/10 bg-white/10">
                <Timer className="h-3.5 w-3.5 text-primary" aria-hidden />
              </span>
              <span>
                <strong className="font-medium text-white">You stay in control.</strong> Every action is
                shown, and no order is placed without your confirmation.
              </span>
            </li>
          </ul>
        </div>

        <p className="relative text-xs text-white/45">Your cravings. Your AI. Your choice.</p>
      </aside>

      <main className="relative flex flex-col bg-background">
        <div className="flex h-16 items-center justify-between px-6 lg:justify-end">
          <Link href="/" aria-label="Twiggy home" className="lg:hidden">
            <Logo />
          </Link>
          <ThemeToggle />
        </div>
        <div className="flex flex-1 items-center justify-center px-5 py-8 sm:px-10">
          <div className="w-full max-w-[400px]">{children}</div>
        </div>
      </main>
    </div>
  );
}
