import { useState, useEffect } from 'react';

export type ActionKey = 'spike' | 'block' | 'set' | 'receive' | 'serve';
export type ActionColors = Record<ActionKey, string>;

const ACTION_KEYS: ActionKey[] = ['spike', 'block', 'set', 'receive', 'serve'];
const STORAGE_KEY = 'vb-action-colors';

export const DEFAULT_COLORS: ActionColors = {
  spike:   '#ef4444',
  block:   '#f97316',
  set:     '#8b5cf6',
  receive: '#06b6d4',
  serve:   '#3b82f6',
};

export const PALETTES: Record<string, { label: string; colors: ActionColors }> = {
  default: {
    label: 'Default',
    colors: { spike: '#ef4444', block: '#f97316', set: '#8b5cf6', receive: '#06b6d4', serve: '#3b82f6' },
  },
  neon: {
    label: 'Neon',
    colors: { spike: '#ff2d2d', block: '#ff6a00', set: '#c084fc', receive: '#00e5ff', serve: '#60a5fa' },
  },
  pastel: {
    label: 'Pastel',
    colors: { spike: '#fca5a5', block: '#fdba74', set: '#c4b5fd', receive: '#67e8f9', serve: '#93c5fd' },
  },
  mono: {
    label: 'Mono',
    colors: { spike: '#1e3a5f', block: '#1d4ed8', set: '#3b82f6', receive: '#60a5fa', serve: '#93c5fd' },
  },
  fire: {
    label: 'Fire',
    colors: { spike: '#dc2626', block: '#ea580c', set: '#d97706', receive: '#ca8a04', serve: '#a16207' },
  },
  ocean: {
    label: 'Ocean',
    colors: { spike: '#164e63', block: '#0e7490', set: '#0891b2', receive: '#22d3ee', serve: '#67e8f9' },
  },
  forest: {
    label: 'Forest',
    colors: { spike: '#166534', block: '#15803d', set: '#16a34a', receive: '#4ade80', serve: '#86efac' },
  },
  dusk: {
    label: 'Dusk',
    colors: { spike: '#be185d', block: '#9333ea', set: '#7c3aed', receive: '#a78bfa', serve: '#f0abfc' },
  },
};

function applyToDom(colors: ActionColors) {
  const root = document.documentElement;
  for (const key of ACTION_KEYS) {
    root.style.setProperty(`--action-color-${key}`, colors[key]);
  }
}

function load(): ActionColors {
  try {
    const raw = localStorage.getItem(STORAGE_KEY);
    if (raw) {
      const parsed = JSON.parse(raw) as Partial<ActionColors>;
      return { ...DEFAULT_COLORS, ...parsed };
    }
  } catch {
    // ignore
  }
  return { ...DEFAULT_COLORS };
}

const PALETTE_KEY = 'vb-active-palette';

function loadActivePalette(): string {
  return localStorage.getItem(PALETTE_KEY) ?? 'default';
}

export function useActionColors() {
  const [colors, setColors] = useState<ActionColors>(load);
  const [activePalette, setActivePalette] = useState<string>(loadActivePalette);

  useEffect(() => {
    applyToDom(colors);
    localStorage.setItem(STORAGE_KEY, JSON.stringify(colors));
  }, [colors]);

  const setColor = (action: ActionKey, hex: string) => {
    setActivePalette('');
    setColors(prev => ({ ...prev, [action]: hex }));
  };

  const applyPalette = (paletteKey: string) => {
    const palette = PALETTES[paletteKey];
    if (palette) {
      setColors({ ...palette.colors });
      setActivePalette(paletteKey);
      localStorage.setItem(PALETTE_KEY, paletteKey);
    }
  };

  const resetColors = () => {
    setColors({ ...DEFAULT_COLORS });
    setActivePalette('default');
    localStorage.setItem(PALETTE_KEY, 'default');
  };

  return { colors, setColor, applyPalette, resetColors, activePalette };
}
