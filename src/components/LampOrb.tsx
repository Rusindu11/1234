"use client";

/**
 * The Genie's lamp: a glowing SVG oil lamp with a flickering flame, a halo and
 * floating sparks. `state` changes the intensity while the Genie works.
 */
export function LampOrb({
  size = 120,
  state = "idle",
  className = "",
}: {
  size?: number;
  state?: "idle" | "thinking" | "speaking";
  className?: string;
}) {
  const active = state !== "idle";
  return (
    <div className={`relative grid place-items-center ${className}`} style={{ width: size, height: size }} aria-hidden>
      <span
        className="lamp-halo absolute inset-0 rounded-full"
        style={{ opacity: active ? 1 : 0.6, animationDuration: active ? "1.8s" : "3.6s" }}
      />
      {active &&
        [0, 1, 2, 3].map((i) => (
          <span
            key={i}
            className="absolute h-1.5 w-1.5 rounded-full bg-gold-soft shadow-[0_0_8px_#f5c542]"
            style={{
              left: `${50 + Math.cos((i * Math.PI) / 2) * 44}%`,
              top: `${50 + Math.sin((i * Math.PI) / 2) * 44}%`,
              animation: `float ${2.4 + i * 0.3}s ease-in-out ${i * 0.2}s infinite`,
            }}
          />
        ))}
      <svg viewBox="0 0 64 64" width={size * 0.62} height={size * 0.62} className="relative drop-shadow-[0_0_14px_rgba(245,197,66,0.65)] animate-float">
        <defs>
          <linearGradient id="lamp-gold" x1="0" y1="0" x2="1" y2="1">
            <stop offset="0" stopColor="#ffe9a8" />
            <stop offset="0.55" stopColor="#f5c542" />
            <stop offset="1" stopColor="#a86b10" />
          </linearGradient>
          <radialGradient id="lamp-flame" cx="50%" cy="65%" r="60%">
            <stop offset="0" stopColor="#fffbe6" />
            <stop offset="0.45" stopColor="#f5c542" />
            <stop offset="1" stopColor="#ff8a3d" stopOpacity="0" />
          </radialGradient>
        </defs>
        {/* spout + handle */}
        <path d="M12 36 Q4 32 6 26 Q13 28 17 33 Z" fill="url(#lamp-gold)" />
        <path d="M48 34 Q60 22 54 16 Q47 22 42 30" fill="none" stroke="url(#lamp-gold)" strokeWidth="3.2" strokeLinecap="round" />
        {/* body */}
        <path d="M12 36 C12 52 52 52 52 36 Z" fill="url(#lamp-gold)" />
        <path d="M14 36 C16 40 48 40 50 36" fill="none" stroke="#fff3c4" strokeOpacity="0.5" strokeWidth="1" />
        {/* base */}
        <rect x="22" y="50" width="20" height="5" rx="2" fill="url(#lamp-gold)" />
        {/* flame */}
        <ellipse className="lamp-flame" cx="32" cy="27" rx="7" ry="11" fill="url(#lamp-flame)" />
        <ellipse cx="32" cy="31" rx="2.2" ry="4" fill="#fffbe6" opacity="0.9" />
      </svg>
    </div>
  );
}
