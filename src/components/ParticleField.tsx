"use client";

import { useEffect, useRef } from "react";

/**
 * Subtle gold dust and violet sparks drifting behind the UI. Pure canvas, no
 * dependencies. Disabled automatically for reduced-motion users.
 */
export function ParticleField({ density = 60 }: { density?: number }) {
  const ref = useRef<HTMLCanvasElement>(null);

  useEffect(() => {
    const canvas = ref.current;
    if (!canvas) return;
    const ctx = canvas.getContext("2d");
    if (!ctx) return;
    if (window.matchMedia("(prefers-reduced-motion: reduce)").matches) return;

    let raf = 0;
    let w = 0;
    let h = 0;
    type P = { x: number; y: number; r: number; vy: number; vx: number; a: number; gold: boolean; t: number };
    let particles: P[] = [];

    const make = (): P => ({
      x: Math.random() * w,
      y: Math.random() * h,
      r: Math.random() * 1.6 + 0.4,
      vy: -(Math.random() * 0.18 + 0.05),
      vx: (Math.random() - 0.5) * 0.12,
      a: Math.random() * 0.6 + 0.2,
      gold: Math.random() < 0.7,
      t: Math.random() * Math.PI * 2,
    });

    const resize = () => {
      const dpr = Math.min(window.devicePixelRatio || 1, 2);
      w = window.innerWidth;
      h = window.innerHeight;
      canvas.width = w * dpr;
      canvas.height = h * dpr;
      canvas.style.width = `${w}px`;
      canvas.style.height = `${h}px`;
      ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
      particles = Array.from({ length: Math.round(density * Math.min(1.4, (w * h) / 400_000 + 0.5)) }, make);
    };

    const frame = () => {
      ctx.clearRect(0, 0, w, h);
      for (const p of particles) {
        p.t += 0.02;
        p.x += p.vx + Math.sin(p.t) * 0.1;
        p.y += p.vy;
        if (p.y < -4) { p.y = h + 4; p.x = Math.random() * w; }
        const alpha = p.a * (0.6 + 0.4 * Math.sin(p.t * 1.7));
        ctx.beginPath();
        ctx.fillStyle = p.gold ? `rgba(245,197,66,${alpha})` : `rgba(180,156,255,${alpha * 0.8})`;
        ctx.shadowColor = p.gold ? "rgba(245,197,66,0.8)" : "rgba(180,156,255,0.6)";
        ctx.shadowBlur = p.r * 4;
        ctx.arc(p.x, p.y, p.r, 0, Math.PI * 2);
        ctx.fill();
      }
      raf = requestAnimationFrame(frame);
    };

    resize();
    window.addEventListener("resize", resize);
    raf = requestAnimationFrame(frame);
    return () => {
      cancelAnimationFrame(raf);
      window.removeEventListener("resize", resize);
    };
  }, [density]);

  return <canvas ref={ref} aria-hidden className="pointer-events-none fixed inset-0 z-0 opacity-80" />;
}
