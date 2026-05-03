import { useRef, useMemo, Suspense } from 'react';
import { Canvas, useFrame } from '@react-three/fiber';
import { OrbitControls, useGLTF } from '@react-three/drei';
import * as THREE from 'three';

interface VolleyballThreeProps {
  mode: 'hero' | 'bounce' | 'spin';
  size?: number;
  autoRotate?: boolean;
  /** Distance from camera to scene origin. Larger = ball smaller relative to canvas.
   *  Default 2.8 fills ~78% of canvas. Use ~4.5 with size=500 to fill ~48% (more transparent padding). */
  cameraZ?: number;
  /** Optional text rendered as a glowing overlay centered on the ball */
  text?: string;
  /** Text color — defaults to white */
  textColor?: string;
  /** Landing section index (0–5). Drives dynamic lighting transitions. */
  section?: number;
  /** Multiplier for base spin speed (default 1.0). Lerped at 5% per frame. */
  spinMultiplier?: number;
}

useGLTF.preload('/models/volleyball.glb');

const TARGET_RADIUS = 0.9;
const BASE_SPIN = 0.004;

// ── Per-section light intensity targets ──────────────────────────────────────
// Lerped in useFrame so lights smoothly cross-fade as the user scrolls.
// key   = main directional (top-right-front)
// rim   = back-left rim light
// fill  = warm below fill
// point = close specular pop
const LIGHT_CONFIGS = [
  { key: 2.8, rim: 1.2, fill: 0.50, point: 1.8 }, // S1 hero       — neutral bright
  { key: 3.5, rim: 0.6, fill: 0.30, point: 2.8 }, // S2 features   — high-contrast key
  { key: 2.2, rim: 2.4, fill: 0.40, point: 1.4 }, // S3 specs      — strong rim from left
  { key: 4.2, rim: 0.3, fill: 0.15, point: 3.8 }, // S4 radar      — hard spotlight drama
  { key: 1.6, rim: 0.8, fill: 0.90, point: 0.9 }, // S5 upload     — soft wrap
  { key: 1.2, rim: 0.5, fill: 0.70, point: 0.5 }, // S6 ack        — dim ambient
] as const;

// ── VolleyballScene ───────────────────────────────────────────────────────────
// Owns the GLB mesh, all lights, rotation, and per-frame animations so every
// effect shares a single useFrame call — no redundant RAF loops.
function VolleyballScene({
  mode,
  section = 0,
  spinMultiplier = 1.0,
}: {
  mode: 'hero' | 'bounce' | 'spin';
  section: number;
  spinMultiplier: number;
}) {
  const groupRef  = useRef<THREE.Group>(null);
  const keyRef    = useRef<THREE.DirectionalLight>(null);
  const rimRef    = useRef<THREE.DirectionalLight>(null);
  const fillRef   = useRef<THREE.DirectionalLight>(null);
  const pointRef  = useRef<THREE.PointLight>(null);

  // Lerp state for the "decoupled tilt" — mimics a lagged camera lookAt target
  // without touching the actual camera (safe with OrbitControls).
  const tiltTarget  = useRef(0);
  const tiltCurrent = useRef(0);
  // Smoothly lerp toward the incoming spinMultiplier prop at 5% per frame
  const spinMultiplierCurrent = useRef(1.0);

  const { scene } = useGLTF('/models/volleyball.glb');

  const { normalizedScene, scale } = useMemo(() => {
    const clone = scene.clone(true);
    const box   = new THREE.Box3().setFromObject(clone);
    const sz    = new THREE.Vector3();
    box.getSize(sz);
    const maxDim = Math.max(sz.x, sz.y, sz.z);
    const s      = maxDim > 0 ? (TARGET_RADIUS * 2) / maxDim : 1;
    const center = new THREE.Vector3();
    box.getCenter(center);
    clone.position.sub(center);
    return { normalizedScene: clone, scale: s };
  }, [scene]);

  useFrame(({ clock }) => {
    const t  = clock.getElapsedTime();
    const si = Math.max(0, Math.min(Math.round(section), 5));

    if (groupRef.current) {
      // ── Continuous spin ──
      spinMultiplierCurrent.current += (spinMultiplier - spinMultiplierCurrent.current) * 0.05;
      groupRef.current.rotation.y += mode === 'spin' ? 0.018 : BASE_SPIN * spinMultiplierCurrent.current;

      // ── Decoupled tilt (simulates lagged camera lookAt) ──────────────────
      // The X-axis tilt target shifts slightly per section (-0.12 → +0.18 rad).
      // tiltCurrent follows at 2.5 % per frame — visually ~1.5 s lag at 60 fps.
      // This gives the illusion of the "camera catching up" to the ball's new
      // orientation as sections change, without conflicting with OrbitControls.
      tiltTarget.current  = (si - 2) * 0.055;
      tiltCurrent.current += (tiltTarget.current - tiltCurrent.current) * 0.025;

      // Add a very small sinusoidal sway so the ball feels alive when still.
      groupRef.current.rotation.x = tiltCurrent.current + Math.sin(t * 0.38) * 0.008;

      // Gentle floating in Y — subtle breathing motion.
      groupRef.current.position.y = Math.sin(t * 0.42) * 0.018;
    }

    // ── Dynamic lighting lerp ─────────────────────────────────────────────
    // Interpolate at 5 % per frame (~600 ms transition at 60 fps) so light
    // changes are never abrupt.
    const cfg = LIGHT_CONFIGS[si];
    const L   = 0.05;
    if (keyRef.current)   keyRef.current.intensity   += (cfg.key   - keyRef.current.intensity)   * L;
    if (rimRef.current)   rimRef.current.intensity   += (cfg.rim   - rimRef.current.intensity)   * L;
    if (fillRef.current)  fillRef.current.intensity  += (cfg.fill  - fillRef.current.intensity)  * L;
    if (pointRef.current) pointRef.current.intensity += (cfg.point - pointRef.current.intensity) * L;
  });

  return (
    <>
      <ambientLight intensity={0.25} />
      {/* Lights use refs so useFrame can lerp their intensities each tick */}
      <directionalLight ref={keyRef}   position={[3,  5,  4]}  intensity={2.8} color="#ffffff" />
      <directionalLight ref={rimRef}   position={[-4, 3, -3]}  intensity={1.2} color="#aad4ff" />
      <directionalLight ref={fillRef}  position={[1, -3,  2]}  intensity={0.5} color="#ffe8b0" />
      <pointLight       ref={pointRef} position={[2,  2,  3]}  intensity={1.8} color="#ffffff" distance={8} />
      <group ref={groupRef} scale={scale}>
        <primitive object={normalizedScene} />
      </group>
    </>
  );
}

// ── VolleyballThreeJS (public export) ─────────────────────────────────────────
export default function VolleyballThreeJS({
  mode,
  size = 300,
  autoRotate,
  cameraZ = 2.8,
  text,
  textColor = '#ffffff',
  section = 0,
  spinMultiplier = 1.0,
}: VolleyballThreeProps) {
  const canvasContent = (
    <Canvas
      style={{ width: size, height: size, background: 'transparent' }}
      camera={{ position: [0, 0, cameraZ], fov: 45 }}
      gl={{ antialias: true, alpha: true }}
      onCreated={({ gl }) => {
        // Three.js setSize() normally also updates canvas.style.width/height.
        // When GSAP scales the parent wrapper, R3F's ResizeObserver reads
        // getBoundingClientRect (= CSS size × all ancestor transforms) and
        // calls setSize with the scaled value, permanently baking the transform
        // into canvas.style.width. Patch setSize to never touch the CSS style
        // so React's explicit style stays authoritative and GSAP is the sole
        // authority on visual sizing.
        const _origSetSize = gl.setSize.bind(gl);
        (gl as any).setSize = (w: number, h: number) => _origSetSize(w, h, false);
      }}
    >
      <Suspense fallback={null}>
        <VolleyballScene mode={mode} section={section} spinMultiplier={spinMultiplier} />
      </Suspense>

      {mode === 'hero' && (
        <OrbitControls
          enableZoom={false}
          enablePan={false}
          autoRotate={autoRotate}
          autoRotateSpeed={1.2}
        />
      )}
    </Canvas>
  );

  // Dynamic sizing expressed as CSS custom properties so static rules live in CSS
  const textCssVars = text ? ({
    '--vb-text-color': textColor,
    '--vb-text-size': `${Math.round(size * 0.13)}px`,
    '--vb-glow-near': `${Math.round(size * 0.06)}px`,
    '--vb-glow-far':  `${Math.round(size * 0.12)}px`,
  } as React.CSSProperties) : undefined;

  const textOverlay = text ? (
    <div className="vb3d-text-overlay">
      <span className="vb3d-text-label" style={textCssVars}>
        {text}
      </span>
    </div>
  ) : null;

  if (mode === 'bounce') {
    return (
      <div className={`vb3d-threejs-bounce${text ? ' vb3d-threejs-bounce--has-text' : ''}`}>
        {canvasContent}
        {textOverlay}
      </div>
    );
  }

  if (text) {
    return (
      <div className="vb3d-canvas-wrap">
        {canvasContent}
        {textOverlay}
      </div>
    );
  }

  return canvasContent;
}
