import type { CSSProperties } from 'react';

interface ActionIconProps {
  action: string;
  size?: number;
  color?: string;
  className?: string;
}

const ICON_SRC: Record<string, string> = {
  spike:   '/actionlogo/spike.png',
  block:   '/actionlogo/block.png',
  set:     '/actionlogo/set.png',
  receive: '/actionlogo/recieve.png',
  serve:   '/actionlogo/serve.png',
};

export function ActionIcon({ action, size = 16, color, className }: ActionIconProps) {
  const key = action.toLowerCase();
  const src = ICON_SRC[key];
  if (!src) return null;

  const style: CSSProperties = {
    width: size,
    height: size,
    objectFit: 'contain',
    display: 'block',
    flexShrink: 0,
    ...(color === 'white' ? { filter: 'brightness(0) invert(1)' } : {}),
  };

  return (
    <img
      src={src}
      alt={key}
      aria-hidden="true"
      className={className}
      style={style}
    />
  );
}