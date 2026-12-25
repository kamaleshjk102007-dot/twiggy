import { cn } from "@/lib/utils";

export function Logo({ className, showText = true }: { className?: string; showText?: boolean }) {
  return (
    <span className={cn("inline-flex items-center gap-2.5", className)}>
      <span
        aria-hidden
        className="flex h-8 w-8 items-center justify-center rounded-[10px] bg-primary text-white shadow-soft"
      >
        <svg viewBox="0 0 24 24" fill="none" className="h-[18px] w-[18px]" stroke="currentColor" strokeWidth="2.2" strokeLinecap="round" strokeLinejoin="round">
          <path d="M5 19c0-8 5-13 14-13 0 9-5 14-14 13Z" />
          <path d="M5 19c2.5-4 5.5-7 10-9" />
        </svg>
      </span>
      {showText && (
        <span className="text-[19px] font-semibold tracking-[-0.02em] text-foreground">
          Twiggy
        </span>
      )}
    </span>
  );
}
