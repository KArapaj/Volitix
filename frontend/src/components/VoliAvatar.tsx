/**
 * Voli — animated SVG mascot character.
 * A cute round alien blob with volleyball panel lines, big blinking eyes,
 * rosy cheeks and a gentle floating animation.
 */
import { useId } from 'react';

interface VoliAvatarProps {
  size?: number;
  animated?: boolean;
  className?: string;
}

export function VoliAvatar({ size = 40, animated = true, className = '' }: VoliAvatarProps) {
  const uid = useId().replace(/:/g, '');
  const gBody  = `va-body-${uid}`;
  const gShine = `va-shine-${uid}`;
  const gEar   = `va-ear-${uid}`;

  return (
    <svg
      viewBox="0 0 60 68"
      width={size}
      height={Math.round(size * 68 / 60)}
      style={{ display: 'block', flexShrink: 0, overflow: 'visible' }}
      className={`${animated ? 'va-float' : ''} ${className}`.trim()}
      aria-hidden="true"
    >
      <defs>
        {/* Body gradient: indigo-violet → deep indigo */}
        <radialGradient id={gBody} cx="38%" cy="28%" r="70%">
          <stop offset="0%"   stopColor="#a5b4fc" />
          <stop offset="45%"  stopColor="#6366f1" />
          <stop offset="100%" stopColor="#3730a3" />
        </radialGradient>
        {/* Ear gradient: slightly darker */}
        <radialGradient id={gEar} cx="40%" cy="30%" r="65%">
          <stop offset="0%"   stopColor="#818cf8" />
          <stop offset="100%" stopColor="#4338ca" />
        </radialGradient>
        {/* Specular shine */}
        <radialGradient id={gShine} cx="32%" cy="22%" r="55%">
          <stop offset="0%"   stopColor="rgba(255,255,255,0.38)" />
          <stop offset="100%" stopColor="rgba(255,255,255,0)" />
        </radialGradient>
      </defs>

      {/* Drop shadow blob */}
      <ellipse cx="30" cy="64" rx="15" ry="3.5" fill="rgba(0,0,0,0.18)" />

      {/* Ear nubs (behind body) */}
      <ellipse cx="16" cy="17" rx="8.5" ry="8"   fill={`url(#${gEar})`} />
      <ellipse cx="44" cy="17" rx="8.5" ry="8"   fill={`url(#${gEar})`} />

      {/* Antenna dots on ears */}
      <circle cx="13" cy="11" r="2.5" fill="#c7d2fe" />
      <circle cx="47" cy="11" r="2.5" fill="#c7d2fe" />

      {/* Main body */}
      <ellipse cx="30" cy="38" rx="25" ry="24" fill={`url(#${gBody})`} />

      {/* Volleyball arc lines */}
      <path d="M6,38 Q30,30 54,38"  fill="none" stroke="rgba(255,255,255,0.17)" strokeWidth="1.3" />
      <path d="M6,38 Q30,46 54,38"  fill="none" stroke="rgba(255,255,255,0.17)" strokeWidth="1.3" />
      <path d="M30,14 Q22,38 30,62" fill="none" stroke="rgba(255,255,255,0.17)" strokeWidth="1.3" />

      {/* Body specular shine */}
      <ellipse cx="22" cy="25" rx="10" ry="6.5" fill={`url(#${gShine})`} />

      {/* ── Left eye ── */}
      <g
        className={animated ? 'va-eye' : ''}
        style={{ transformBox: 'fill-box', transformOrigin: 'center' } as React.CSSProperties}
      >
        <ellipse cx="21.5" cy="35.5" rx="6"   ry="7"   fill="white" />
        <circle  cx="22.5" cy="37"   r="4.2"  fill="#0f172a" />
        {/* iris shimmer */}
        <circle  cx="22.5" cy="37"   r="2.8"  fill="#1e3a8a" />
        {/* main highlight */}
        <circle  cx="20.8" cy="34.8" r="1.5"  fill="white" />
        {/* small secondary highlight */}
        <circle  cx="23.8" cy="38.2" r="0.8"  fill="rgba(255,255,255,0.55)" />
      </g>

      {/* ── Right eye ── */}
      <g
        className={animated ? 'va-eye va-eye--r' : ''}
        style={{ transformBox: 'fill-box', transformOrigin: 'center' } as React.CSSProperties}
      >
        <ellipse cx="38.5" cy="35.5" rx="6"   ry="7"   fill="white" />
        <circle  cx="39.5" cy="37"   r="4.2"  fill="#0f172a" />
        <circle  cx="39.5" cy="37"   r="2.8"  fill="#1e3a8a" />
        <circle  cx="37.8" cy="34.8" r="1.5"  fill="white" />
        <circle  cx="40.8" cy="38.2" r="0.8"  fill="rgba(255,255,255,0.55)" />
      </g>

      {/* Rosy cheeks */}
      <ellipse cx="12.5" cy="41" rx="6"   ry="3.8" fill="rgba(251,113,133,0.38)" />
      <ellipse cx="47.5" cy="41" rx="6"   ry="3.8" fill="rgba(251,113,133,0.38)" />

      {/* Smile */}
      <path
        d="M23,45 Q30,52 37,45"
        fill="none"
        stroke="#0f172a"
        strokeWidth="2.2"
        strokeLinecap="round"
      />
      {/* Smile cheek-dimple dots */}
      <circle cx="22.5" cy="45.5" r="1.2" fill="#4338ca" opacity="0.5" />
      <circle cx="37.5" cy="45.5" r="1.2" fill="#4338ca" opacity="0.5" />
    </svg>
  );
}