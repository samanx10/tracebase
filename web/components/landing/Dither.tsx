"use client";

import { useEffect, useRef } from "react";

/**
 * Ordered-dither dot field, drawn in code (no images). Each variant is a light
 * source that carries meaning on the page:
 *   horizon: one thin line of light across the dark = a trace
 *   pane:    an upright edge of light with its reflection = the gate
 *   beam:    a cone of light onto a floor = promote / ship
 * Static and decorative: drawn once per size change, nothing animates.
 */
export type DitherVariant = "horizon" | "pane" | "beam";

type Props = { variant: DitherVariant; className?: string };

const CELL = 4; // CSS px per dither cell
const BAYER = [
  [0, 32, 8, 40, 2, 34, 10, 42],
  [48, 16, 56, 24, 50, 18, 58, 26],
  [12, 44, 4, 36, 14, 46, 6, 38],
  [60, 28, 52, 20, 62, 30, 54, 22],
  [3, 35, 11, 43, 1, 33, 9, 41],
  [51, 19, 59, 27, 49, 17, 57, 25],
  [15, 47, 7, 39, 13, 45, 5, 37],
  [63, 31, 55, 23, 61, 29, 53, 21],
].map((row) => row.map((v) => (v + 0.5) / 64));

const clamp = (v: number) => Math.min(1, Math.max(0, v));

/** Light intensity at (u, v) in [0,1]², aspect = width / height. */
function intensity(variant: DitherVariant, u: number, v: number, aspect: number): number {
  switch (variant) {
    case "horizon": {
      // Bright core line at v = 0.5, soft glow either side, fading toward the edges.
      const d = Math.abs(v - 0.5);
      const across = clamp(1 - Math.pow(Math.abs(u - 0.5) * 2, 2.2) * 0.85);
      const core = Math.exp(-d * 36);
      const glow = Math.exp(-d * 8) * 0.4;
      const hot = Math.exp(-Math.pow((u - 0.5) * 3.2, 2)) * Math.exp(-d * 14) * 0.5;
      return clamp((core + glow + hot) * across);
    }
    case "pane": {
      // An upright edge of light (the gate) at u = 0.6 on a floor at v = 0.78,
      // with the candidate held as a small block on the near side.
      const x = (u - 0.6) * aspect;
      const floor = 0.78;
      const top = 0.12;
      const standing = v > top && v < floor;
      const edge = standing ? Math.exp(-Math.abs(x) * 36) * (0.8 + v * 0.3) : 0;
      const halo = standing ? Math.exp(-Math.abs(x) * 7) * 0.16 * clamp((v - top) * 2) : 0;
      const floorLine = Math.exp(-Math.abs(v - floor) * 120) * clamp(1 - Math.abs(x) * 0.9) * 0.55;
      const reflection = v >= floor ? Math.exp(-Math.abs(x) * 10) * Math.exp(-(v - floor) * 12) * 0.85 : 0;
      const bx = (u - 0.3) * aspect;
      const held = Math.abs(bx) < 0.07 && v > floor - 0.11 && v < floor ? 0.9 : 0;
      return clamp(edge + halo + floorLine + reflection + held);
    }
    case "beam": {
      // A cone from a source above the top-right, landing as a pool on the floor.
      const sx = 0.78;
      const t = clamp(v);
      const centre = sx - t * 0.12;
      const halfWidth = 0.03 + t * 0.16;
      const dx = Math.abs(u - centre) / halfWidth;
      const cone = dx < 1 ? Math.pow(1 - dx, 1.6) * (0.75 - t * 0.35) : 0;
      const pool = Math.exp(-Math.pow((u - (sx - 0.12)) * aspect * 1.6, 2) - Math.pow((v - 0.95) * 14, 2)) * 0.9;
      return clamp(cone + pool);
    }
  }
}

export function Dither({ variant, className = "" }: Props) {
  const ref = useRef<HTMLCanvasElement>(null);

  useEffect(() => {
    const canvas = ref.current;
    if (!canvas) return;

    const draw = () => {
      const { width, height } = canvas.getBoundingClientRect();
      if (width === 0 || height === 0) return;
      const dpr = Math.min(window.devicePixelRatio || 1, 2);
      canvas.width = Math.round(width * dpr);
      canvas.height = Math.round(height * dpr);
      const ctx = canvas.getContext("2d");
      if (!ctx) return;
      ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
      ctx.clearRect(0, 0, width, height);

      const styles = getComputedStyle(canvas);
      const light = styles.getPropertyValue("--dither-light").trim() || "#eceef1";
      const tint = styles.getPropertyValue("--dither-tint").trim() || "#8ad8ff";
      const cols = Math.ceil(width / CELL);
      const rows = Math.ceil(height / CELL);
      const aspect = width / height;
      const dot = 2.4;
      const floor = 0.1; // below this the field is dust, not light: draw nothing

      for (let y = 0; y < rows; y++) {
        for (let x = 0; x < cols; x++) {
          const i = intensity(variant, (x + 0.5) / cols, (y + 0.5) / rows, aspect);
          if (i < floor || i <= BAYER[y % 8][x % 8]) continue;
          // Brightest dots take the accent tint; the rest stay neutral and dimmer.
          ctx.fillStyle = i > 0.72 ? tint : light;
          ctx.globalAlpha = 0.35 + i * 0.65;
          ctx.fillRect(x * CELL + (CELL - dot) / 2, y * CELL + (CELL - dot) / 2, dot, dot);
        }
      }
      ctx.globalAlpha = 1;
    };

    draw();
    const observer = new ResizeObserver(draw);
    observer.observe(canvas);
    return () => observer.disconnect();
  }, [variant]);

  return <canvas ref={ref} aria-hidden="true" className={`pointer-events-none block ${className}`} />;
}
