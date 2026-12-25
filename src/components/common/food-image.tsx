"use client";

import * as React from "react";
import { getLocalFallbackImage } from "@/lib/food-images";
import { cn } from "@/lib/utils";

export interface FoodImageProps extends Omit<React.ImgHTMLAttributes<HTMLImageElement>, "src"> {
  src: string;
  fallbackId?: string | number;
}

/**
 * Renders a food or restaurant photograph with automatic fallback to local
 * assets if a remote image fails to load.
 */
export function FoodImage({ src, fallbackId, alt = "", className, loading = "lazy", ...props }: FoodImageProps) {
  const [failed, setFailed] = React.useState(false);

  React.useEffect(() => {
    setFailed(false);
  }, [src]);

  const resolvedSrc = failed ? getLocalFallbackImage(fallbackId ?? src) : src;

  return (
    <img
      src={resolvedSrc}
      alt={alt}
      loading={loading}
      decoding="async"
      onError={() => {
        if (!failed) setFailed(true);
      }}
      className={cn("bg-muted object-cover", className)}
      {...props}
    />
  );
}
