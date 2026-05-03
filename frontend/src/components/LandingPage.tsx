import { useState, useRef, useEffect } from 'react';
import { useNavigate } from 'react-router-dom';
import { gsap } from 'gsap';
import { ScrollTrigger } from 'gsap/ScrollTrigger';
import VolleyballThreeJS from './Volleyball3D_ThreeJS';
import { VoliChat } from './VoliChat';
import '../App.css';

gsap.registerPlugin(ScrollTrigger);

interface LandingPageProps {
  onUploadClick: () => void;
}

// Items ordered clockwise from top so the stagger animation reveals them in that sequence
const REPORT_GUIDE_ITEMS = [
  {
    label: 'Downloadable Report',
    position: 'top' as const,
    accent: '#00e5ff',
    image: '/modal_scshot/dowlodable-report.png',
    description: 'Export a full PDF coach\'s report including stats, timeline summary, and team performance breakdown.',
    highlights: [
      'Full PDF export with all analytics',
      'Action counts, timeline & team stats',
      'Share-ready for coaching sessions',
    ],
  },
  {
    label: 'Rally Breakdown',
    position: 'top-right' as const,
    accent: '#a78bfa',
    image: '/modal_scshot/rally-breakdown.png',
    description: 'Each rally is isolated and color-coded. Cross-validation flags warn when the video classifier and action detector disagree.',
    highlights: [
      'Service-to-service rally segmentation',
      'Action sequence matrix per rally',
      'Cross-validation warning flags',
    ],
  },
  {
    label: 'AI Coach Voli',
    position: 'right' as const,
    accent: '#34d399',
    image: '/modal_scshot/AI-coach-Voli.png',
    description: 'Ask Voli anything about your match. Get context-aware tactical advice, pattern observations, and coaching suggestions powered by AI.',
    highlights: [
      'Match-aware conversational AI',
      'Tactical advice and pattern insights',
      'Available during and after analysis',
    ],
  },
  {
    label: 'Action Stats',
    position: 'bottom-right' as const,
    accent: '#f59e0b',
    image: '/modal_scshot/action-stats.png',
    description: 'See total counts for each action type (spike, block, set, receive, serve) with team attribution when court configuration is set.',
    highlights: [
      'Per-action detection counts',
      'Team-split statistics',
      'Confidence-threshold regulated results',
    ],
  },
  {
    label: 'History Page',
    position: 'bottom' as const,
    accent: '#60a5fa',
    image: '/modal_scshot/history-page.png',
    description: 'All processed videos are saved. Return any time to review, re-configure team attribution, or download previous reports.',
    highlights: [
      'Persistent video library',
      'Re-open any past analysis',
      'Delete or re-configure entries',
    ],
  },
  {
    label: 'Detection Override',
    position: 'bottom-left' as const,
    accent: '#f87171',
    image: '/modal_scshot/detection-override.png',
    description: 'Disagree with a detection? Confirm, reject, or relabel any action directly from the timeline. Overrides are saved to the database.',
    highlights: [
      'Confirm, reject, or relabel detections',
      'Feedback saved to database',
      'Informs future model improvements',
    ],
  },
  {
    label: 'Inferred Actions',
    position: 'left' as const,
    accent: '#fb923c',
    image: '/modal_scshot/detection-inferred.jpeg',
    description: 'When detections are missing, inference rules fill the gaps using game logic — set → spike, serve → receive, and more.',
    highlights: [
      '10 context-aware inference rules',
      'Skill-level scaled confidence',
      'Shown distinctly in the timeline',
    ],
  },
  {
    label: 'Action Timeline',
    position: 'top-left' as const,
    accent: '#e879f9',
    image: '/modal_scshot/action-timeline.png',
    description: 'The timeline shows the full match broken into play, no-play, and service segments. Click any segment or event to jump to that moment.',
    highlights: [
      'Game state band (play / no-play / service)',
      'Clickable events seek the video',
      'Manual segment correction tool',
    ],
  },
];

const ACKNOWLEDGMENTS = [
  { name: 'Ultralytics YOLOv8 & YOLO11n-pose', desc: 'Action detection & player tracking',    category: 'ML MODEL', accent: '#00e5ff' },
  { name: 'VideoMAE (Microsoft Research)',       desc: 'Game state video classification',       category: 'ML MODEL', accent: '#00e5ff' },
  { name: 'Norfair',                             desc: 'Multi-object tracking across segments', category: 'TOOLING',  accent: '#a78bfa' },
  { name: 'SuperAnnotate',                       desc: 'Annotation tooling & dataset prep',     category: 'TOOLING',  accent: '#a78bfa' },
  { name: 'University of East London',           desc: 'Academic institution',                  category: 'ACADEMIC', accent: '#f59e0b' },
  { name: 'Lucian Duta',                         desc: 'Thesis supervisor',                     category: 'ACADEMIC', accent: '#f59e0b' },
];

// ── Particle field config (S4 decoration) ────────────────────────────────────
// Generated once at module level — deterministic so there's no re-render churn.
// Each particle orbits the ball at a unique radius, speed, and phase offset.
const PARTICLE_COUNT = 36;
const PARTICLES = Array.from({ length: PARTICLE_COUNT }, (_, i) => {
  // Knuth multiplicative hash for cheap deterministic pseudo-random per index
  const h1 = ((i * 2654435761) >>> 0);
  const h2 = ((i * 40503 + 1) >>> 0);
  const h3 = ((i * 134775813 + 97531) >>> 0);
  return {
    r:     60  + (h1 % 190),              // orbit radius 60–250 px
    angle: (h2 % 360),                    // starting angle 0–359 deg
    dur:   6   + (h3 % 11),              // orbit period 6–16 s
    delay: -((h1 ^ h2) % 16),            // negative delay starts mid-orbit
    size:  2   + (h2 % 4),               // dot size 2–5 px
    op:    0.25 + ((h3 & 0x7F) / 127) * 0.45, // opacity 0.25–0.70
  };
});

const splitWords = (text: string) =>
  text.split(' ').map((w, i) => (
    <span key={i} className="word">
      {w}
    </span>
  ));

// SVG line endpoints — one per REPORT_GUIDE_ITEMS entry, same clockwise order.
// Values beyond 0–520 reach outside the orbit container (SVG has overflow="visible").
// The outer gap in each label's CSS transform must match these offsets exactly.
const LINE_ENDPOINTS = [
  { x: 260, y: -24  }, // top          — 24px above container
  { x: 544, y: 80   }, // top-right    — 24px right of container
  { x: 564, y: 260  }, // right        — 44px right (extra gap for AI Coach)
  { x: 544, y: 440  }, // bottom-right — 24px right of container
  { x: 260, y: 544  }, // bottom       — 24px below container
  { x: -24, y: 440  }, // bottom-left  — 24px left of container
  { x: -44, y: 260  }, // left         — 44px left (extra gap for Inferred Actions)
  { x: -24, y: 80   }, // top-left     — 24px left of container
];

export default function LandingPage({ onUploadClick }: LandingPageProps) {
  const navigate = useNavigate();
  const [activeModal, setActiveModal] = useState<number | null>(null);
  const [hoveredItem, setHoveredItem] = useState<number | null>(null);
  const [currentSection, setCurrentSection] = useState(1);
  const containerRef = useRef<HTMLDivElement>(null);
  const goToSectionRef = useRef<(idx: number) => void>(() => {});
  const [spinMultiplier, setSpinMultiplier] = useState(1.0);
  const ballWrapperRef = useRef<HTMLDivElement>(null);
  const particleCanvasRef = useRef<HTMLCanvasElement>(null);
  // eslint-disable-next-line @typescript-eslint/no-explicit-any
  const particleTickerRef = useRef<((...args: any[]) => void) | null>(null);
  const particleActiveRef = useRef(false);

  // GSAP ScrollTrigger animations
  useEffect(() => {
    const scroller = containerRef.current;
    if (!scroller) return;

    ScrollTrigger.defaults({ scroller });

    // ── Initial states ─────────────────────────────────────────────────────
    // xPercent/yPercent: -50 shifts the wrapper left/up by 50% of its own size,
    // centering it on the viewport. This replaces the old CSS margin-left/-top approach
    // and ensures all positioning goes through a single transform (no sub-pixel drift).
    gsap.set(ballWrapperRef.current, { x: 48, y: -60, scale: 0.75, opacity: 0 });
    gsap.set('.landing-nav',           { autoAlpha: 0, y: -30 });
    gsap.set('.landing-hero-bg-text',  { autoAlpha: 0, scale: 1.1 });
    gsap.set('.hero-cta',              { autoAlpha: 0, y: 20, xPercent: -50 });
    gsap.set('.landing-dot-nav',       { autoAlpha: 0, x: 20 });
    gsap.set('.hero-tagline',          { autoAlpha: 0, y: 16 });
    gsap.set(['.particle-dot', '.particle-glow', '.particle-mesh-canvas', '.particle-data-lines'], { autoAlpha: 0 });
    // Hide all section content so it's invisible until goToSection plays the reveal
    gsap.set(['.section-label-2', '.section-heading-2 .word', '.feature-stat'], { autoAlpha: 0 });
    gsap.set(['.spec-label', '.spec-heading .word', '.spec-metric'], { autoAlpha: 0 });
    gsap.set(['.section-4-heading', '.section-4-subtitle', '.report-guide-label'], { autoAlpha: 0 });
    gsap.set(['.section-5-heading', '.section-5-sub', '.section-5-cta'], { autoAlpha: 0 });
    gsap.set(['.ack-heading .word', '.acknowledgment-item'], { autoAlpha: 0 });

    // ── Hero entrance (S1, plays once on page load) ────────────────────────
    const heroTl = gsap.timeline({ delay: 0.2 });
    heroTl
      .fromTo('.landing-hero-bg-text',
        { autoAlpha: 0, scale: 1.1 },
        { autoAlpha: 1, scale: 1, duration: 1.2, ease: 'power3.out' })
      .fromTo('.landing-nav',
        { autoAlpha: 0, y: -30 },
        { autoAlpha: 1, y: 0, duration: 0.6, ease: 'power2.out' }, '-=1')
      .fromTo('.hero-cta',
        { autoAlpha: 0, y: 20, xPercent: -50 },
        { autoAlpha: 1, y: 0, xPercent: -50, duration: 0.5, ease: 'power2.out' }, '-=0.3')
      .fromTo('.hero-tagline',
        { autoAlpha: 0, y: 16 },
        { autoAlpha: 1, y: 0, duration: 0.6, ease: 'power2.out' }, '-=0.2')
      .fromTo('.landing-dot-nav',
        { autoAlpha: 0, x: 20 },
        { autoAlpha: 1, x: 0, duration: 0.5 }, '-=0.4');

    // Fade the ball in after the hero headline settles (matches original 0.6s delay)
    const ballTimer = setTimeout(() => {
      const wrapper = ballWrapperRef.current;
      if (wrapper) {
        gsap.set(wrapper, { x: 48, y: -60, scale: 0.75, opacity: 0 });
        gsap.to(wrapper, { opacity: 1, duration: 0.6, ease: 'power2.out' });
      }
    }, 800);

    // ── Per-section content timelines (paused — played by goToSection) ─────
    // Each timeline reveals content for one section. goToSection resets the
    // previous section's timeline (hiding its content) and restarts the next.

    const s2Tl = gsap.timeline({ paused: true })
      .fromTo('.section-label-2',
        { autoAlpha: 0, x: -30 }, { autoAlpha: 1, x: 0, duration: 0.5, ease: 'power2.out' })
      .fromTo('.section-accent-line-2',
        { width: 0 }, { width: 80, duration: 0.55, ease: 'power2.out' }, '-=0.2')
      .fromTo('.section-heading-2 .word',
        { autoAlpha: 0, y: 60 }, { autoAlpha: 1, y: 0, duration: 0.7, ease: 'power3.out', stagger: 0.15 }, '-=0.1')
      .fromTo('.feature-stat',
        { autoAlpha: 0, y: 40 }, { autoAlpha: 1, y: 0, duration: 0.6, ease: 'power2.out', stagger: 0.18 }, '-=0.3')
      .fromTo('.stat-number-actions',
        { textContent: 0 }, { textContent: 6, duration: 1.5, ease: 'power2.out', snap: { textContent: 1 } }, '-=0.8');

    const s3Tl = gsap.timeline({ paused: true })
      .fromTo('.spec-label',
        { autoAlpha: 0, x: 20 }, { autoAlpha: 1, x: 0, duration: 0.4 })
      .fromTo('.section-accent-line-3',
        { width: 0 }, { width: 80, duration: 0.55, ease: 'power2.out' }, '-=0.1')
      .fromTo('.spec-heading .word',
        { autoAlpha: 0, y: 80 }, { autoAlpha: 1, y: 0, duration: 0.8, ease: 'power4.out', stagger: 0.2 }, '-=0.2')
      .fromTo('.spec-metric',
        { autoAlpha: 0, x: 40 }, { autoAlpha: 1, x: 0, duration: 0.5, ease: 'power2.out', stagger: 0.2 }, '-=0.4')
      .fromTo('.stat-map',
        { textContent: 0 }, { textContent: 78, duration: 2, ease: 'power2.out', snap: { textContent: 1 } }, '-=0.6')
      .fromTo('.stat-accuracy',
        { textContent: 0 }, { textContent: 85, duration: 2, ease: 'power2.out', snap: { textContent: 1 } }, '<');

    const s4Tl = gsap.timeline({ paused: true })
      .fromTo('.particle-glow',
        { autoAlpha: 0 }, { autoAlpha: 1, duration: 0.6, ease: 'power2.out' })
      .fromTo('.particle-dot',
        { autoAlpha: 0, scale: 0.2 },
        { autoAlpha: 1, scale: 1, duration: 0.8, ease: 'back.out(1.3)', stagger: { amount: 0.5, from: 'random' } }, '-=0.3')
      .fromTo(['.particle-mesh-canvas', '.particle-data-lines'],
        { autoAlpha: 0 }, { autoAlpha: 1, duration: 0.5, ease: 'power2.out' }, '-=0.4')
      .fromTo('.section-4-heading',
        { autoAlpha: 0, y: -20 }, { autoAlpha: 1, y: 0, duration: 0.6, ease: 'power3.out' }, '-=0.3')
      .fromTo('.section-4-subtitle',
        { autoAlpha: 0 }, { autoAlpha: 1, duration: 0.4, ease: 'power2.out' }, '-=0.3')
      .fromTo('.report-guide-label',
        { autoAlpha: 0, y: 6 },
        { autoAlpha: 1, y: 0, duration: 0.4, ease: 'power2.out', stagger: 0.08 }, '-=0.2');

    const s5Tl = gsap.timeline({ paused: true, delay: 0.6 })
      .fromTo('.section-5-heading',
        { autoAlpha: 36, y: 30 }, { autoAlpha: 36, y: 0, duration: 0.6, ease: 'power2.out' })
      .fromTo('.section-5-sub',
        { autoAlpha: 36, y: 20 }, { autoAlpha: 36, y: 0, duration: 0.5, ease: 'power2.out' }, '-=0.2')
      .fromTo('.section-5-cta',
        { autoAlpha: 36, scale: 0.9 }, { autoAlpha: 36, scale: 1, duration: 0.5, ease: 'back.out(1.3)' }, '-=0.2');

    const s6Tl = gsap.timeline({ paused: true })
      .fromTo('.ack-heading .word',
        { autoAlpha: 0, y: 50 }, { autoAlpha: 1, y: 0, duration: 0.7, ease: 'power3.out', stagger: 0.15 })
      .fromTo('.acknowledgment-item',
        { autoAlpha: 0, x: -30 }, { autoAlpha: 1, x: 0, duration: 0.5, ease: 'power2.out', stagger: 0.1 }, '-=0.3');

    const sectionTls = [null, s2Tl, s3Tl, s4Tl, s5Tl, s6Tl] as const;

    // ── Particle mesh ticker (runs ~10 fps when S4 is active) ──────────────
    let lastMeshTick = 0;
    const drawMesh = () => {
      if (!particleActiveRef.current) return;
      const canvas = particleCanvasRef.current;
      if (!canvas) return;
      const now = performance.now();
      if (now - lastMeshTick < 100) return;
      lastMeshTick = now;

      const ctx = canvas.getContext('2d');
      if (!ctx) return;

      // Sync canvas pixel dimensions to CSS size once per draw
      const container = canvas.parentElement;
      if (!container) return;
      const cw = container.offsetWidth;
      const ch = container.offsetHeight;
      if (canvas.width !== cw || canvas.height !== ch) {
        canvas.width  = cw;
        canvas.height = ch;
      }
      ctx.clearRect(0, 0, cw, ch);

      const cRect  = container.getBoundingClientRect();
      const dots   = Array.from(container.querySelectorAll('.particle-dot')) as HTMLElement[];
      const pts    = dots.map(d => {
        const r = d.getBoundingClientRect();
        return { x: r.left + r.width / 2 - cRect.left, y: r.top + r.height / 2 - cRect.top };
      });

      const THRESH = 120;
      for (let i = 0; i < pts.length; i++) {
        for (let j = i + 1; j < pts.length; j++) {
          const dx = pts[i].x - pts[j].x;
          const dy = pts[i].y - pts[j].y;
          const dist = Math.sqrt(dx * dx + dy * dy);
          if (dist < THRESH) {
            ctx.beginPath();
            ctx.strokeStyle = `rgba(0,220,255,${((1 - dist / THRESH) * 0.18).toFixed(3)})`;
            ctx.lineWidth = 0.8;
            ctx.moveTo(pts[i].x, pts[i].y);
            ctx.lineTo(pts[j].x, pts[j].y);
            ctx.stroke();
          }
        }
      }
    };
    gsap.ticker.add(drawMesh);
    particleTickerRef.current = drawMesh;

    // Background color for each section — tweened on transition for smooth crossfade
    const SECTION_BG = ['#0a0a0a', '#0c1018', '#070d18', '#0a0d14', '#0a0a0a', '#050505'] as const;

    // ── Section controller ─────────────────────────────────────────────────
    const isTransitioning = { current: false };
    const sectionRef = { current: 0 }; // 0-indexed: S1=0 … S6=5

    const triggerShockwave = () => {
      const shockwave = document.querySelector('.shockwave-container');
      if (!shockwave) return;
      shockwave.classList.remove('shockwave--active');
      // Force reflow to restart animation
      void (shockwave as HTMLElement).offsetWidth;
      shockwave.classList.add('shockwave--active');
    };

    // ── Ball positions ────────────────────────────────────────────────────────
    //
    // THIS IS THE SINGLE SOURCE OF TRUTH for where the ball sits in each section.
    // Both the transition animator and the resize snap use this same function.
    //
    // The ball wrapper is a fixed 500×500px box whose CENTER starts at the
    // exact center of the viewport. GSAP translates from that center point:
    // - x: 0, y: 0 → ball is centered on screen
  
    const getBallPosition = (section: number) => {
      const vw = window.innerWidth;
      const positions = [
        { x: 48,       y: -60, scale: 0.75 }, // S1 — hero, slightly above center
        { x: (vw / 2) + 100,  y:  100, scale: 1.6 }, // S2 — right edge, half clipped
        { x: (-vw / 2) + 100, y:  100 , scale: 1.6 }, // S3 — left edge,  half clipped
        { x: 40,       y:  78, scale: 0.65 }, // S4 — center, slightly below (inside HUD)
        { x: 36,       y: -90, scale: 0.65 }, // S5 — above "READY TO ANALYZE?" heading
      ];
      return positions[section];
    };

    // `from` is the section index being left. Direction + sequential flag are
    // derived here so every branch is unambiguous (no shared mutable state).
    const animateBall = (target: number, from: number) => {
      const wrapper = ballWrapperRef.current;
      if (!wrapper) return;

      if (target >= 5) {
        // S6: fade out
        gsap.to(wrapper, { opacity: 0, duration: 0.4, ease: 'power2.out' });
        return;
      }

      const isForward  = target > from;
      const sequential = Math.abs(target - from) === 1;
      const t = getBallPosition(target);

      const currentOpacity = parseFloat(gsap.getProperty(wrapper, 'opacity') as string);
      const isHidden = currentOpacity < 0.1;

      if (isHidden) {
        // Snap to target position while invisible, then fade in — no cross-section slide
        gsap.set(wrapper, { x: t.x, y: t.y, scale: t.scale, opacity: 0 });
        gsap.to(wrapper, { opacity: 1, duration: 0.4, ease: 'power2.out' });
        if (target === 4) triggerShockwave();
        return;
      }

      // ── Signature transitions ────────────────────────────────────────────────
      if (target === 4 && sequential && isForward) {
        // Spike-slam: S4 → S5 (forward only, from=3)
        setSpinMultiplier(8.0);
        const launchY = -window.innerHeight * 0.55;
        const tl = gsap.timeline({
          onComplete: () => {
            setSpinMultiplier(1.0);
            triggerShockwave();
          },
        });
        tl.to(wrapper, { y: launchY, duration: 0.4, ease: 'power2.in' })
          .to(wrapper, { y: launchY, duration: 0.15, ease: 'none' })   // apex hang
          .to(wrapper, { x: 36, y: t.y, scale: t.scale, duration: 0.35, ease: 'power3.in' });
      } else if (target === 3 && sequential && !isForward) {
        // Smooth lift-back: S5 → S4 (backward only, from=4)
        gsap.to(wrapper, { x: t.x, y: t.y, scale: t.scale, opacity: 1, duration: 0.7, ease: 'power2.inOut' });
      } else if (target === 0 && sequential && !isForward) {
        // S2→S1 reverse: ball is large at the right edge — shrink first, then slide to center.
        // Doing both simultaneously makes the ball huge and partially off-screen mid-tween.
        gsap.timeline()
          .to(wrapper, { scale: t.scale, opacity: 1, duration: 0.28, ease: 'power2.out' })
          .to(wrapper, { x: t.x, y: t.y, duration: 0.42, ease: 'power2.inOut' });
      } else {
        // All other sequential and non-sequential transitions
        gsap.to(wrapper, { x: t.x, y: t.y, scale: t.scale, opacity: 1, duration: 0.7, ease: 'power2.out' });
        if (target === 4) triggerShockwave();
      }
    };

    // Resize: snap ball instantly to the current section's recalculated position.
    // Uses getBallPosition() — same source of truth as animateBall().
    const snapBallNow = (section: number) => {
      const wrapper = ballWrapperRef.current;
      if (!wrapper || section >= 5) return;
      gsap.killTweensOf(wrapper);
      gsap.set(wrapper, getBallPosition(section));
    };

    const goToSection = (idx: number) => {
      const target = Math.max(0, Math.min(idx, 5));
      if (target === sectionRef.current || isTransitioning.current) return;

      isTransitioning.current = true;

      // Reset previous section content — pause at progress 0 to hide elements
      const prevTl = sectionTls[sectionRef.current];
      if (prevTl) prevTl.pause(0);

      // Clean up shockwave when leaving S5
      if (sectionRef.current === 4) {
        document.querySelector('.shockwave-container')?.classList.remove('shockwave--active');
      }

      // Kill in-flight ball tweens and reset any stale spin from an interrupted spike-slam
      gsap.killTweensOf(ballWrapperRef.current);
      setSpinMultiplier(1.0);

      const prevSection = sectionRef.current;
      const isSequential = Math.abs(target - prevSection) === 1;
      const isForwardMove = target > prevSection;
      sectionRef.current = target;
      particleActiveRef.current = (target === 3); // 0-indexed: S4 = 3
      setCurrentSection(target + 1);

      // Snap container scroll to the target section (instant, no browser animation)
      scroller.scrollTop = target * scroller.clientHeight;

      // Crossfade the container background to the new section's colour
      gsap.to(scroller, { backgroundColor: SECTION_BG[target], duration: 0.65, ease: 'power2.inOut' });

      // Animate ball to its position for this section
      animateBall(target, prevSection);

      // Play the section's content reveal timeline
      const nextTl = sectionTls[target];
      if (nextTl) nextTl.restart();

      // Spike-slam (sequential S4→S5) needs a longer lock for the full arc.
      const isSpikeSlamTransition = target === 4 && isSequential && isForwardMove;
      setTimeout(() => { isTransitioning.current = false; }, isSpikeSlamTransition ? 1500 : 900);
    };

    // Expose via ref so nav buttons and dot clicks can call goToSection
    goToSectionRef.current = goToSection;

    // ── Input handlers ─────────────────────────────────────────────────────
    const handleWheel = (e: WheelEvent) => {
      e.preventDefault();
      if (isTransitioning.current) return;
      if (e.deltaY > 0) goToSection(sectionRef.current + 1);
      else if (e.deltaY < 0) goToSection(sectionRef.current - 1);
    };

    let touchStartY = 0;
    const handleTouchStart = (e: TouchEvent) => { touchStartY = e.touches[0].clientY; };
    const handleTouchEnd = (e: TouchEvent) => {
      const delta = touchStartY - e.changedTouches[0].clientY;
      if (Math.abs(delta) > 40) goToSection(sectionRef.current + (delta > 0 ? 1 : -1));
    };

    const handleKeyDown = (e: KeyboardEvent) => {
      if (e.key === 'ArrowDown' || e.key === 'PageDown') {
        e.preventDefault(); goToSection(sectionRef.current + 1);
      }
      if (e.key === 'ArrowUp' || e.key === 'PageUp') {
        e.preventDefault(); goToSection(sectionRef.current - 1);
      }
    };

    const handleResize = () => {
      scroller.scrollTop = sectionRef.current * scroller.clientHeight;
      snapBallNow(sectionRef.current);
    };

    scroller.addEventListener('wheel', handleWheel, { passive: false });
    scroller.addEventListener('touchstart', handleTouchStart, { passive: true });
    scroller.addEventListener('touchend', handleTouchEnd, { passive: true });
    window.addEventListener('keydown', handleKeyDown);
    window.addEventListener('resize', handleResize);

    return () => {
      heroTl.kill();
      clearTimeout(ballTimer);
      gsap.killTweensOf(ballWrapperRef.current);
      if (particleTickerRef.current) gsap.ticker.remove(particleTickerRef.current);
      particleActiveRef.current = false;
      ScrollTrigger.getAll().forEach(t => t.kill());
      [s2Tl, s3Tl, s4Tl, s5Tl, s6Tl].forEach(tl => tl.kill());
      scroller.removeEventListener('wheel', handleWheel);
      scroller.removeEventListener('touchstart', handleTouchStart);
      scroller.removeEventListener('touchend', handleTouchEnd);
      window.removeEventListener('keydown', handleKeyDown);
      window.removeEventListener('resize', handleResize);
    };
  }, []);

  const scrollToSection = (index: number) => {
    goToSectionRef.current(index);
  };

  // Close modal on Escape key
  useEffect(() => {
    if (activeModal === null) return;
    const onKey = (e: KeyboardEvent) => { if (e.key === 'Escape') setActiveModal(null); };
    document.addEventListener('keydown', onKey);
    return () => document.removeEventListener('keydown', onKey);
  }, [activeModal]);

  return (
    <div className="landing-page" ref={containerRef}>
      {/* -- Fixed Nav -- */}
      <nav className="landing-nav">
        <div className="landing-nav-left">
          <button type="button" className="nav-logo-btn" onClick={() => scrollToSection(0)}>
            <img src="/logo.png" alt="VOLITIX" className="landing-nav-icon" />
          </button>
          <span className="landing-nav-wordmark">VOLITIX</span>
        </div>
        <div className="landing-nav-center">
          <button type="button" className="landing-nav-link" onClick={() => scrollToSection(1)}>
            Features
          </button>
          <button type="button" className="landing-nav-link" onClick={() => scrollToSection(2)}>
            Model
          </button>
          <button type="button" className="landing-nav-link" onClick={() => navigate('/history')}>
            History
          </button>
          <button type="button" className="landing-nav-link" onClick={() => scrollToSection(5)}>
            About
          </button>
        </div>
        <div className="landing-nav-right">
          <button type="button" className="landing-nav-cta" onClick={onUploadClick}>
            Upload Video
          </button>
        </div>
      </nav>

      {/* -- Section 1: Hero -- */}
      <section className="landing-section landing-section-1 landing-hero-section">
        <div className="hero-orb" aria-hidden="true" />
        <span className="landing-hero-bg-text" aria-hidden="true">VOLITIX</span>
        <button type="button" className="landing-hero-cta hero-cta" onClick={onUploadClick}>
          Upload Video
        </button>
        <p className="hero-tagline">AI-powered volleyball match analysis</p>
        <div className="landing-scroll-hint" aria-hidden="true">
          <span className="landing-scroll-arrow" />
        </div>
      </section>

      {/* -- Section 2: Features -- */}
      <section className="landing-section landing-section-2 landing-features-section">
        <div className="s2-scan-lines" aria-hidden="true">
          <span /><span /><span /><span /><span />
        </div>
        <div className="landing-features-grid">
          <div className="landing-features-left">
            <div className="landing-section-label section-label-2">
              <span className="landing-label-dot" />
              PLATFORM FEATURES
            </div>
            <div className="section-accent-line section-accent-line-2" />
            <h2 className="landing-section-heading section-heading-2">
              {splitWords('EMPOWER YOUR TRAINING')}
            </h2>
            <div className="landing-feature-stats">
              <div className="feature-stat">
                <span className="feature-stat-number stat-number-actions">6</span>
                <span className="feature-stat-title">ACTION CLASSES</span>
                <span className="feature-stat-desc">
                  Ball, block, receive, set, spike &amp; serve
                </span>
              </div>
              <div className="feature-stat">
                <span className="feature-stat-number">3-PASS</span>
                <span className="feature-stat-title">PIPELINE</span>
                <span className="feature-stat-desc">
                  VideoMAE · YOLO · player tracking
                </span>
              </div>
              <div className="feature-stat">
                <span className="feature-stat-number">TEAM</span>
                <span className="feature-stat-title">ATTRIBUTION</span>
                <span className="feature-stat-desc">
                  Jersey color clustering &amp; court position
                </span>
              </div>
            </div>
          </div>
          {/* Layout spacer — persistent ball appears here visually */}
          <div className="landing-features-right section-2-ball" />
        </div>
      </section>

      {/* -- Section 3: Model Specs -- */}
      <section className="landing-section landing-section-3 landing-specs-section">
        <div className="landing-specs-grid">
          {/* Layout spacer — persistent ball appears here visually */}
          <div className="landing-specs-left section-3-ball" />
          <div className="landing-specs-right">
            <div className="landing-specs-pill spec-label">MODEL SPECS</div>
            <div className="section-accent-line section-accent-line-3" />
            <h2 className="landing-section-heading landing-heading-right spec-heading">
              {splitWords('BUILT ON REAL DATA')}
            </h2>
            <div className="landing-specs-metrics">
              <div className="spec-metric">
                <div className="spec-metric-row">
                  <span className="spec-metric-value stat-map">78</span>
                  <span className="spec-metric-percent">%</span>
                </div>
                <span className="spec-metric-label">DETECTION ACCURACY</span>
              </div>
              <div className="spec-metric">
                <div className="spec-metric-row">
                  <span className="spec-metric-value stat-accuracy">85</span>
                  <span className="spec-metric-percent">%</span>
                </div>
                <span className="spec-metric-label">GAME STATE ACCURACY</span>
              </div>
            </div>
            <p className="landing-specs-note">
              Trained on real amateur and professional volleyball footage. Three-pass pipeline:
              game state classification, action detection, and player pose tracking. Best results
              on stable camera angles with good lighting.
            </p>
          </div>
        </div>
      </section>

      {/* -- Section 4: Report Guide -- */}
      <section className="landing-section landing-section-4 landing-guide-section">
        <h2 className="landing-guide-title section-4-heading">EXPLORE THE REPORT</h2>
        <p className="landing-guide-subtitle section-4-subtitle">Click any label to explore what's inside</p>

        <div className="orbit-container">
          {/* Floating particle field — 36 individually orbiting dots */}
          <div className="particle-field" aria-hidden="true">
            {PARTICLES.map((p, i) => (
              <div
                key={i}
                className="particle-orbit-arm"
                style={{
                  '--angle': `${p.angle}deg`,
                  animationDuration: `${p.dur}s`,
                  animationDelay: `${p.delay}s`,
                } as React.CSSProperties}
              >
                <div
                  className="particle-dot"
                  style={{
                    '--r': `${p.r}px`,
                    width:  p.size,
                    height: p.size,
                    opacity: p.op,
                  } as React.CSSProperties}
                />
              </div>
            ))}
          </div>
          {/* Canvas — proximity connection mesh drawn at ~10fps by GSAP ticker */}
          <canvas className="particle-mesh-canvas" ref={particleCanvasRef} aria-hidden="true" />
          {/* Persistent data-lines from ball center to each label — accent-colored on hover */}
          <svg className="particle-data-lines" viewBox="0 0 520 520" overflow="visible" xmlns="http://www.w3.org/2000/svg" aria-hidden="true">
            <defs>
              <filter id="data-line-glow">
                <feGaussianBlur stdDeviation="1.5" result="blur" />
                <feMerge><feMergeNode in="blur" /><feMergeNode in="SourceGraphic" /></feMerge>
              </filter>
              <filter id="data-line-glow-bright">
                <feGaussianBlur stdDeviation="2.5" result="blur" />
                <feMerge><feMergeNode in="blur" /><feMergeNode in="SourceGraphic" /></feMerge>
              </filter>
            </defs>
            {REPORT_GUIDE_ITEMS.map((item, i) => {
              const pt = LINE_ENDPOINTS[i];
              const lit = hoveredItem === i || activeModal === i;
              return (
                <line
                  key={item.label}
                  className="data-line"
                  x1="260" y1="260"
                  x2={pt.x} y2={pt.y}
                  stroke={lit ? item.accent : 'rgba(0,220,255,0.35)'}
                  strokeWidth={lit ? 1.8 : 1}
                  strokeDasharray="4 8"
                  filter={lit ? 'url(#data-line-glow-bright)' : 'url(#data-line-glow)'}
                />
              );
            })}
          </svg>
          {/* Ambient glow behind ball */}
          <div className="particle-glow" aria-hidden="true" />
          {/* Labels — positioned around the orbit */}
          {REPORT_GUIDE_ITEMS.map((item, i) => (
            <button
              key={item.label}
              type="button"
              className={`report-guide-label report-guide-label--${item.position}${activeModal === i || hoveredItem === i ? ' report-guide-label--active' : ''}`}
              style={{ '--accent': item.accent } as React.CSSProperties}
              aria-haspopup="dialog"
              onMouseEnter={() => setHoveredItem(i)}
              onMouseLeave={() => setHoveredItem(null)}
              onClick={() => setActiveModal(i)}
            >
              <span className="report-guide-label-text">{item.label}</span>
              <span className="report-guide-label-line" aria-hidden="true" />
            </button>
          ))}
        </div>

        {/* Modal */}
        {activeModal !== null && (
          <div
            className="report-modal-overlay"
            onClick={(e) => { if (e.target === e.currentTarget) setActiveModal(null); }}
          >
            <div
              className="report-modal-card"
              role="dialog"
              aria-modal="true"
              aria-label={REPORT_GUIDE_ITEMS[activeModal].label}
              style={{ '--accent': REPORT_GUIDE_ITEMS[activeModal].accent } as React.CSSProperties}
            >
              <div className="report-modal-accent-bar" />
              <div className="report-modal-screenshot">
                <img
                  src={REPORT_GUIDE_ITEMS[activeModal].image}
                  alt={REPORT_GUIDE_ITEMS[activeModal].label}
                />
              </div>
              <div className="report-modal-body">
                <div className="report-modal-header-row">
                  <span className="report-modal-badge">
                    {String(activeModal + 1).padStart(2, '0')}
                  </span>
                  <h3 className="report-modal-title">
                    {REPORT_GUIDE_ITEMS[activeModal].label}
                  </h3>
                  <button
                    type="button"
                    className="report-modal-close"
                    onClick={() => setActiveModal(null)}
                    aria-label="Close"
                  >
                    &#10005;
                  </button>
                </div>
                <p className="report-modal-desc">
                  {REPORT_GUIDE_ITEMS[activeModal].description}
                </p>
                <ul className="report-modal-highlights">
                  {REPORT_GUIDE_ITEMS[activeModal].highlights.map((h, i) => (
                    <li key={i}>{h}</li>
                  ))}
                </ul>
                <div className="report-modal-nav">
                  <button
                    type="button"
                    className="report-modal-nav-btn"
                    onClick={() => setActiveModal((activeModal - 1 + REPORT_GUIDE_ITEMS.length) % REPORT_GUIDE_ITEMS.length)}
                  >
                    ← Prev
                  </button>
                  <span className="report-modal-nav-counter">
                    {activeModal + 1} / {REPORT_GUIDE_ITEMS.length}
                  </span>
                  <button
                    type="button"
                    className="report-modal-nav-btn"
                    onClick={() => setActiveModal((activeModal + 1) % REPORT_GUIDE_ITEMS.length)}
                  >
                    Next →
                  </button>
                </div>
              </div>
            </div>
          </div>
        )}
      </section>

      {/* -- Section 5: Upload CTA -- */}
      <section className="landing-section landing-section-5 landing-upload-section">
        <div className="landing-upload-glow" aria-hidden="true" />
        <div className="landing-upload-content">
          {/* Shockwave rings — triggered by CSS class on spike-slam impact */}
          <div className="shockwave-container" aria-hidden="true">
            <div className="shockwave-ring shockwave-ring-1" />
            <div className="shockwave-ring shockwave-ring-2" />
            <div className="shockwave-ring shockwave-ring-3" />
          </div>
          <h2 className="landing-upload-heading section-5-heading">READY TO ANALYZE?</h2>
          <p className="landing-upload-sub section-5-sub">
            Upload your match footage and get a full breakdown in minutes.
          </p>
          <button type="button" className="landing-hero-cta section-5-cta" onClick={onUploadClick}>
            Upload Video
          </button>
        </div>
      </section>

      {/* -- Persistent ball: fixed overlay, GSAP-driven across sections 1-5 -- */}
      <div className="persistent-ball-wrapper" ref={ballWrapperRef}>
        <VolleyballThreeJS mode="hero" size={500} cameraZ={3.2} section={Math.max(0, currentSection - 1)} spinMultiplier={spinMultiplier} />
      </div>

      {/* -- Section 6: Acknowledgments -- */}
      <section className="landing-section landing-section-6 landing-ack-section">
        <div className="landing-ack-content">
          <div className="landing-section-label">
            <span className="landing-label-dot" />
            BUILT WITH
          </div>
          <h2 className="landing-section-heading ack-heading">
            {splitWords('HONORABLE MENTIONS')}
          </h2>
          <div className="landing-ack-list">
            {ACKNOWLEDGMENTS.map((a) => (
              <div
                key={a.name}
                className="acknowledgment-item"
                style={{ '--ack-accent': a.accent } as React.CSSProperties}
              >
                <span className="acknowledgment-category">{a.category}</span>
                <span className="acknowledgment-name">{a.name}</span>
                <span className="acknowledgment-desc">{a.desc}</span>
              </div>
            ))}
          </div>
          <div className="landing-footer">
            &copy; 2025 Volitix
          </div>
        </div>
      </section>

      {/* Fixed dot navigation — always visible, reflects currentSection */}
      <nav className="landing-dot-nav" aria-label="Section navigation">
        {[1, 2, 3, 4, 5, 6].map((n) => (
          <button
            key={n}
            type="button"
            className={`landing-dot${currentSection === n ? ' landing-dot--active' : ''}`}
            onClick={() => scrollToSection(n - 1)}
            aria-label={`Go to section ${n}`}
          />
        ))}
      </nav>
      
      {/* Voli AI Coach — floating chat */}
      <VoliChat mode="general" />
    </div>
  );
}
