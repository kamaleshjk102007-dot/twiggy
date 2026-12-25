"use client";

import * as React from "react";
import { renderToStaticMarkup } from "react-dom/server";
import { Bike, Home, Store } from "lucide-react";
import type { LayerGroup, Map as LeafletMap, TileLayer } from "leaflet";
import { useTheme } from "@/components/theme/theme-provider";
import { cn } from "@/lib/utils";
import type { GeoPoint, OrderStatus, OrderTracking } from "@/types";

function markerHtml(inner: React.ReactElement, wrapperClass: string) {
  return `<div class="${wrapperClass}">${renderToStaticMarkup(inner)}</div>`;
}

const ICONS = {
  restaurant: markerHtml(
    <Store className="h-4 w-4" strokeWidth={2.2} />,
    "flex h-9 w-9 items-center justify-center rounded-full border-2 border-white bg-foreground text-brand-foreground shadow-[0_4px_12px_rgba(0,0,0,0.28)]",
  ),
  destination: markerHtml(
    <Home className="h-4 w-4" strokeWidth={2.2} />,
    "flex h-9 w-9 items-center justify-center rounded-full border-2 border-white bg-surface text-foreground shadow-[0_4px_12px_rgba(0,0,0,0.22)] ring-2 ring-foreground/70",
  ),
  courier: `<div class="relative flex h-10 w-10 items-center justify-center">
      <span class="absolute inline-flex h-full w-full animate-ping rounded-full bg-primary opacity-30"></span>
      <span class="relative flex h-9 w-9 items-center justify-center rounded-full border-2 border-white bg-primary text-white shadow-[0_4px_14px_rgba(255,107,53,0.5)]">${renderToStaticMarkup(
        <Bike className="h-4 w-4" strokeWidth={2.2} />,
      )}</span>
    </div>`,
};

function nearestIndex(points: GeoPoint[], target: GeoPoint) {
  let best = 0;
  let bestDist = Infinity;
  points.forEach((p, i) => {
    const dx = p.lng - target.lng;
    const dy = p.lat - target.lat;
    const d = dx * dx + dy * dy;
    if (d < bestDist) {
      bestDist = d;
      best = i;
    }
  });
  return best;
}

const TILE_URL = "https://tile.openstreetmap.org/{z}/{x}/{y}.png";
const CITY_CENTERS: Record<string, GeoPoint> = {
  bengaluru: { lat: 12.9716, lng: 77.5946 },
  bangalore: { lat: 12.9716, lng: 77.5946 },
  mumbai: { lat: 19.076, lng: 72.8777 },
  delhi: { lat: 28.6139, lng: 77.209 },
  "new delhi": { lat: 28.6139, lng: 77.209 },
  hyderabad: { lat: 17.385, lng: 78.4867 },
  chennai: { lat: 13.0827, lng: 80.2707 },
  pune: { lat: 18.5204, lng: 73.8567 },
  coimbatore: { lat: 11.0168, lng: 76.9558 },
};

function stableNumber(value: string, offset = 0) {
  let hash = 2166136261 ^ offset;
  for (let i = 0; i < value.length; i += 1) {
    hash = Math.imul(hash ^ value.charCodeAt(i), 16777619);
  }
  return (hash >>> 0) / 4294967295;
}

function cityCenter(city: string) {
  const normalized = city.trim().toLowerCase();
  const exact = CITY_CENTERS[normalized];
  if (exact) return exact;
  const match = Object.entries(CITY_CENTERS).find(([name]) => normalized.includes(name));
  return match?.[1] ?? CITY_CENTERS.bengaluru;
}

function makeDemoTracking({
  city,
  restaurantLocation,
  orderKey,
  progress,
  status,
}: {
  city: string;
  restaurantLocation?: GeoPoint;
  orderKey: string;
  progress: number;
  status: OrderStatus;
}): OrderTracking {
  const center = restaurantLocation ?? cityCenter(city);
  const angle = stableNumber(orderKey, 3) * Math.PI * 2;
  const radius = 0.012 + stableNumber(orderKey, 5) * 0.015;
  const restaurant = restaurantLocation ?? {
    lat: center.lat + Math.cos(angle) * radius,
    lng: center.lng + Math.sin(angle) * radius,
  };
  const destinationAngle = angle + 0.85 + stableNumber(orderKey, 9) * 1.4;
  const destinationRadius = 0.018 + stableNumber(orderKey, 11) * 0.018;
  const destination = {
    lat: center.lat + Math.cos(destinationAngle) * destinationRadius,
    lng: center.lng + Math.sin(destinationAngle) * destinationRadius,
  };

  // A short, gently turning sample route gives the demo a useful shape while
  // keeping its delivery area approximate and avoiding any use of the address.
  const bend = (stableNumber(orderKey, 17) - 0.5) * 0.012;
  const latDelta = destination.lat - restaurant.lat;
  const lngDelta = destination.lng - restaurant.lng;
  const route: GeoPoint[] = [
    restaurant,
    { lat: restaurant.lat + latDelta * 0.28 - lngDelta * bend, lng: restaurant.lng + lngDelta * 0.28 + latDelta * bend },
    { lat: restaurant.lat + latDelta * 0.7 + lngDelta * bend, lng: restaurant.lng + lngDelta * 0.7 - latDelta * bend },
    destination,
  ];

  let courier: GeoPoint | null = null;
  if (status === "OUT_FOR_DELIVERY") {
    const scaled = Math.max(0, Math.min(0.94, progress));
    const segment = Math.min(route.length - 2, Math.floor(scaled * (route.length - 1)));
    const withinSegment = scaled * (route.length - 1) - segment;
    courier = {
      lat: route[segment].lat + (route[segment + 1].lat - route[segment].lat) * withinSegment,
      lng: route[segment].lng + (route[segment + 1].lng - route[segment].lng) * withinSegment,
    };
  }
  if (status === "DELIVERED") courier = destination;

  return { restaurant, destination, courier, route, simulated: true };
}

/**
 * Real map (CartoDB / OpenStreetMap tiles via Leaflet) with theme-aware tiles,
 * the delivery route, the restaurant, the delivery address and the live
 * delivery-partner position.
 */
export function OrderTrackingMap({
  tracking,
  status,
  city = "",
  restaurantLocation,
  orderKey = "demo-order",
  initialEtaMinutes,
  etaMinutes,
  className,
}: {
  tracking?: OrderTracking;
  status: OrderStatus;
  city?: string;
  restaurantLocation?: GeoPoint;
  orderKey?: string;
  initialEtaMinutes?: number;
  etaMinutes?: number;
  className?: string;
}) {
  const { resolvedTheme } = useTheme();
  const containerRef = React.useRef<HTMLDivElement>(null);
  const mapRef = React.useRef<LeafletMap | null>(null);
  const tileRef = React.useRef<TileLayer | null>(null);
  const layerRef = React.useRef<LayerGroup | null>(null);
  const fittedKeyRef = React.useRef<string>("");
  const [ready, setReady] = React.useState(false);
  const [failed, setFailed] = React.useState(false);
  const [progress, setProgress] = React.useState(0.18);
  const mapTracking = React.useMemo(
    () => tracking ?? makeDemoTracking({ city, restaurantLocation, orderKey, progress, status }),
    [tracking, city, restaurantLocation, orderKey, progress, status],
  );
  const isSimulated = Boolean(mapTracking.simulated || !tracking);

  React.useEffect(() => {
    if (!tracking && status === "OUT_FOR_DELIVERY") {
      const initialProgress =
        initialEtaMinutes && initialEtaMinutes > 0 && typeof etaMinutes === "number"
          ? Math.max(0.08, Math.min(0.84, 1 - etaMinutes / initialEtaMinutes))
          : 0.18;
      setProgress(initialProgress);
      const timer = window.setInterval(() => {
        setProgress((current) => Math.min(0.94, current + 0.008));
      }, 1800);
      return () => window.clearInterval(timer);
    }
    setProgress(0.18);
  }, [tracking, status, orderKey, initialEtaMinutes, etaMinutes]);

  // Create the map once
  React.useEffect(() => {
    let cancelled = false;
    async function init() {
      if (!containerRef.current) return;
      try {
        const L = (await import("leaflet")).default;
        if (cancelled || !containerRef.current || mapRef.current) return;
        const map = L.map(containerRef.current, {
          zoomControl: true,
          scrollWheelZoom: false,
          attributionControl: true,
          zoomAnimation: false,
        }).setView([12.9716, 77.5946], 12);
        tileRef.current = L.tileLayer(TILE_URL, {
          maxZoom: 19,
          attribution:
            '&copy; <a href="https://www.openstreetmap.org/copyright" target="_blank" rel="noreferrer">OpenStreetMap contributors</a>',
        }).addTo(map);
        mapRef.current = map;
        layerRef.current = L.layerGroup().addTo(map);
        setReady(true);
        window.setTimeout(() => map.invalidateSize(), 120);
      } catch {
        if (!cancelled) setFailed(true);
      }
    }
    void init();
    return () => {
      cancelled = true;
      mapRef.current?.remove();
      mapRef.current = null;
      tileRef.current = null;
      layerRef.current = null;
      fittedKeyRef.current = "";
    };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  // Draw / update markers, route and courier position
  React.useEffect(() => {
    if (!ready || !mapRef.current || !layerRef.current) return;
    let cancelled = false;

    async function draw() {
      const L = (await import("leaflet")).default;
      const map = mapRef.current;
      const group = layerRef.current;
      if (cancelled || !map || !group) return;

      group.clearLayers();
      const { restaurant, destination, courier, route } = mapTracking;
      const points: GeoPoint[] = route && route.length > 1 ? route : [restaurant, destination];
      const latlngs = points.map((p) => [p.lat, p.lng] as [number, number]);

      // Remaining route: subtle dotted line
      L.polyline(latlngs, {
        color: resolvedTheme === "dark" ? "#F5F3EF" : "#171717",
        weight: 3,
        opacity: 0.35,
        dashArray: "1 7",
        lineCap: "round",
      }).addTo(group);

      // Travelled part: solid brand orange up to the courier
      if (courier && status !== "CANCELLED") {
        const idx = nearestIndex(points, courier);
        const travelled: [number, number][] = [
          ...latlngs.slice(0, idx + 1),
          [courier.lat, courier.lng],
        ];
        if (travelled.length > 1) {
          L.polyline(travelled, {
            color: "#FF6B35",
            weight: 5,
            opacity: 0.95,
            lineCap: "round",
            lineJoin: "round",
          }).addTo(group);
        }
      }

      const icon = (html: string, size: number, anchor: number) =>
        L.divIcon({
          html,
          className: "tb-map-marker",
          iconSize: [size, size],
          iconAnchor: [anchor, anchor],
        });

      L.marker([restaurant.lat, restaurant.lng], { icon: icon(ICONS.restaurant, 36, 18), title: "Restaurant", keyboard: false })
        .bindTooltip("Restaurant", { direction: "top", offset: [0, -16] })
        .addTo(group);

      L.marker([destination.lat, destination.lng], { icon: icon(ICONS.destination, 36, 18), title: isSimulated ? "Delivery area" : "Delivery address", keyboard: false })
        .bindTooltip(isSimulated ? "Delivery area" : "Delivery address", { direction: "top", offset: [0, -16] })
        .addTo(group);

      if (courier && status !== "CANCELLED") {
        L.marker([courier.lat, courier.lng], {
          icon: L.divIcon({ html: ICONS.courier, className: "tb-map-marker", iconSize: [40, 40], iconAnchor: [20, 20] }),
          title: status === "DELIVERED" ? "Delivered" : "Delivery partner",
          keyboard: false,
          zIndexOffset: 1000,
        })
          .bindTooltip(status === "DELIVERED" ? "Delivered here" : "Delivery partner", {
            direction: "top",
            offset: [0, -18],
          })
          .addTo(group);
      }

      const key = `${points.length}:${points[0]?.lat},${points[0]?.lng}:${points[points.length - 1]?.lat},${points[points.length - 1]?.lng}`;
      if (fittedKeyRef.current !== key) {
        fittedKeyRef.current = key;
        map.fitBounds(L.latLngBounds(latlngs), { padding: [40, 40], animate: false });
      }
    }

    void draw();
    return () => {
      cancelled = true;
    };
  }, [ready, mapTracking, isSimulated, status, resolvedTheme]);

  return (
    <div className={cn("relative isolate z-0 overflow-hidden rounded-2xl border border-border bg-muted", className)}>
      <div ref={containerRef} className="h-[320px] w-full sm:h-[380px]" role="application" aria-label="Delivery tracking map" />

      {!ready && !failed && (
        <div className="absolute inset-0 z-[500] flex items-center justify-center bg-muted">
          <p className="text-sm text-muted-foreground">Loading map…</p>
        </div>
      )}

      {failed && (
        <div className="absolute inset-0 z-[500] flex items-center justify-center bg-muted p-6 text-center">
          <p className="text-sm text-muted-foreground">The map could not load. Check your connection and refresh.</p>
        </div>
      )}

      <div className="pointer-events-none absolute left-3 top-3 z-[500] flex flex-wrap items-center gap-x-3 gap-y-1 rounded-xl border border-border bg-surface/90 px-3 py-2 text-[11px] font-medium text-foreground shadow-soft backdrop-blur-md">
        <span className="inline-flex items-center gap-1.5">
          <span className="h-2.5 w-2.5 rounded-full bg-foreground" aria-hidden /> Restaurant
        </span>
        <span className="inline-flex items-center gap-1.5">
          <span className="h-2.5 w-2.5 rounded-full bg-surface ring-2 ring-foreground" aria-hidden /> {isSimulated ? "Delivery area" : "You"}
        </span>
        {mapTracking.courier && status !== "CANCELLED" && (
          <span className="inline-flex items-center gap-1.5">
            <span className="h-2.5 w-2.5 rounded-full bg-primary" aria-hidden /> Partner
          </span>
        )}
      </div>

      {isSimulated && (
        <div className="pointer-events-none absolute bottom-3 left-3 z-[500] rounded-xl border border-border bg-surface/95 px-3 py-2 text-[11px] font-medium text-foreground shadow-soft backdrop-blur-md">
          Demo route · approximate delivery area
        </div>
      )}

      {status === "CANCELLED" && (
        <div className="pointer-events-none absolute inset-x-3 bottom-7 z-[500] rounded-xl bg-foreground/90 px-3 py-2 text-center text-xs font-medium text-brand-foreground">
          This order was cancelled. The route is no longer active.
        </div>
      )}
    </div>
  );
}
