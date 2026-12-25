import { Flame, Leaf, ShieldAlert, ShieldCheck, Sparkles } from "lucide-react";
import { Badge } from "@/components/ui/badge";
import { ALLERGEN_LABELS, SPICE_LABELS } from "@/constants";
import type { Allergen, SpiceLevel } from "@/types";
import { cn } from "@/lib/utils";

/** Indian FSSAI-style veg / non-veg mark */
export function VegMark({ isVeg, className }: { isVeg: boolean; className?: string }) {
  return (
    <span
      role="img"
      aria-label={isVeg ? "Vegetarian" : "Non-vegetarian"}
      title={isVeg ? "Vegetarian" : "Non-vegetarian"}
      className={cn(
        "inline-flex h-4 w-4 shrink-0 items-center justify-center rounded-[3px] border-[1.5px]",
        isVeg ? "border-success" : "border-danger",
        className,
      )}
    >
      <span className={cn("h-1.5 w-1.5 rounded-full", isVeg ? "bg-success" : "bg-danger")} />
    </span>
  );
}

export function SpiceIndicator({ level }: { level: SpiceLevel }) {
  if (level === 0) {
    return <span className="text-xs text-muted-foreground">Mild</span>;
  }
  return (
    <span className="inline-flex items-center gap-0.5" title={SPICE_LABELS[level]} aria-label={`Spice level: ${SPICE_LABELS[level]}`}>
      {Array.from({ length: level }).map((_, i) => (
        <Flame key={i} className="h-3.5 w-3.5 text-primary" aria-hidden />
      ))}
      <span className="ml-0.5 text-xs text-muted-foreground">{SPICE_LABELS[level]}</span>
    </span>
  );
}

export function AllergenList({ allergens }: { allergens: Allergen[] }) {
  if (!allergens.length) {
    return <span className="text-xs text-muted-foreground">No major allergens listed</span>;
  }
  return (
    <div className="flex flex-wrap gap-1.5">
      {allergens.map((a) => (
        <Badge key={a} variant="warning">
          Contains: {ALLERGEN_LABELS[a]}
        </Badge>
      ))}
    </div>
  );
}

/**
 * Safety badges. A dish is only marked safe when the backend has verified the
 * dietary classification and allergen data. Otherwise we show an explicit
 * "not verified" warning instead of assuming it is safe.
 */
export function SafetyBadges({
  isVeg,
  isJainFriendly,
  allergens,
  dietaryVerified,
  allergenInfoVerified,
  className,
}: {
  isVeg: boolean;
  isJainFriendly: boolean;
  allergens: Allergen[];
  dietaryVerified: boolean;
  allergenInfoVerified: boolean;
  className?: string;
}) {
  return (
    <div className={cn("flex flex-wrap items-center gap-1.5", className)}>
      <Badge variant={dietaryVerified ? "success" : "danger"}>
        {dietaryVerified ? <ShieldCheck className="h-3 w-3" aria-hidden /> : <ShieldAlert className="h-3 w-3" aria-hidden />}
        {dietaryVerified ? (isVeg ? "Veg verified" : "Non-veg verified") : "Diet not verified"}
      </Badge>
      {isJainFriendly && (
        <Badge variant="success">
          <Leaf className="h-3 w-3" aria-hidden /> Jain friendly
        </Badge>
      )}
      {allergenInfoVerified ? (
        allergens.length === 0 && (
          <Badge variant="success">
            <ShieldCheck className="h-3 w-3" aria-hidden /> Allergen data verified
          </Badge>
        )
      ) : (
        <Badge variant="danger">
          <ShieldAlert className="h-3 w-3" aria-hidden /> Allergens not verified
        </Badge>
      )}
      {allergenInfoVerified &&
        allergens.map((a) => (
          <Badge key={a} variant="warning">
            <Sparkles className="h-3 w-3" aria-hidden /> Contains {ALLERGEN_LABELS[a]}
          </Badge>
        ))}
    </div>
  );
}
