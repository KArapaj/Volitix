# Design: Team Attribution — the Ball-Possession Spine

> **Status:** Design agreed (via grill session, 2026-07-25). Not yet implemented.
> **Resolves:** [logic-state.md](logic-state.md) §6.1 — the team-attribution linchpin.
> **Related:** [spike-serving-side-outcomes.md](../research/spike-serving-side-outcomes.md) · [coaching-insights.md](../research/coaching-insights.md)

---

## 1. The problem

The logic state needs *which team performed each action*. Both existing mechanisms fail (measured, see logic-state.md §3):

- **Jersey-colour K-means** — 24.6% detection coverage, accuracy never measured, silhouette gate self-destructs on amateur footage.
- **Geometric side assignment** — 19% correct on video 97 (worse than chance): spikes/sets/blocks happen within pixels of the net line, where image-y cannot separate sides.

The original §6.1 proposal was to propagate sides through the detected action sequence (grammar-primary). That was rejected this session on evidence: the grammar's inputs are the *weakest* signals in the pipeline (whole rallies detect as `['receive','receive','receive']`, most spikes are absent, `set` is 67% precise) — there is nothing reliable to propagate along.

## 2. The design in one paragraph

The ball decides *who*; the rulebook decides *whether that's believable and what's missing*. The stored ball trajectory (un-deferred from logic-state.md §5) segments each rally into alternating **possession intervals** via a serve-anchored two-state HMM decoded over the rally's touch sequence. Action detections inherit the side of their interval (`block` inverts). The sequence grammar runs on top as a consistency checker and gap-finder — never as the side-assigner. Jersey colour is demoted to a post-hoc audit signal. Detections store abstract **side IDs**; team names are bound at read time.

## 3. Evidence base (measured 2026-07-25, videos 96 & 97)

### The ball signal is the strongest in the pipeline
| Measurement | video 96 | video 97 |
|---|---|---|
| Ball detections with bbox (already stored) | 10,307 | 13,868 |
| Rallies with ≥2 ball detections | **212/212 (100%)** | **177/177 (100%)** |
| Median ball fixes per rally | 46 | 73 |
| Median gap between consecutive fixes | 3 frames (= every processed frame) | 3 frames |

### Naive readings of it fail — decoding must be joint
| Approach | Result | Verdict |
|---|---|---|
| Per-touch y-threshold | touch-y separation ratio **0.32 / 0.40**, continuum not bimodal (853 / 1,792 touch candidates, median 4 / 9 per rally) | ❌ dead |
| Per-pair Δy crossing threshold | **68% / 46%** of rallies show *zero* crossings (impossible — every serve crosses); detected crossing directions alternate only **90%** (physics demands 100%) | ❌ dead |
| Whole-rally joint decode (HMM) | uses all touches + alternation constraint + serve anchor together | ✅ the design |

Every local, commit-immediately rule breaks; the evidence is only decisive when the whole rally is decoded at once. Ball bbox size is a weak auxiliary depth cue (near-third ~1.3× wider than far-third).

### The anchor ladder is fully covered
| Measurement | video 96 | video 97 |
|---|---|---|
| Rallies with serve-bbox anchor near start | 191/212 | 130/177 |
| Anchor-less rallies rescued by a VideoMAE `service` segment with ball detections inside | **21/21 (100%)** | **47/47 (100%)** |
| Rescued-anchor ball-depth separation | 0.42 | 0.56 (serve-bbox benchmark: 0.69 / 0.51) |

## 4. Architecture

```
detections_json (ball, serve) + game_segments + rallies
        │
        ▼
 1. Touch extraction        local y-maxima with prominence + trajectory-gap guards
        │
        ▼
 2. Anchor resolution       rung 1: serve bbox near rally start (71% of rallies)
    (3-rung ladder)         rung 2: ball depth inside VideoMAE service segment
                                    + match-state side-out prediction as soft prior
                            rung 3: (after decode) margin too thin → rally unattributed
        │
        ▼
 3. Possession decode       two-state HMM over the touch sequence, Viterbi.
                            Emissions: touch y (+ bbox size), self-calibrated per video
                            from serve→reception pairs of anchored rallies.
                            Transitions: enforce alternation; single-touch possessions
                            legal (blocked-back balls).
                            Output: possession intervals + crossings + margin.
        │
        ▼
 4. Side inheritance        action side = containing interval's side
                            block → OPPOSITE side (inversion)
                            within ~15 frames of a crossing → confidence discount
                                                             + near_crossing flag
        │
        ▼
 5. Grammar check (verifier, not assigner)
                            contradictions flagged (e.g. receive attributed to the
                            serving side); crossings with no touch on the far side
                            = located missed action (gap-finding)
        │
        ▼
 6. Jersey audit            agreement rate between jersey-attributed subset (24.6%)
                            and possession-derived sides → per-video health metric.
                            Jersey gets ZERO votes in the decode.
```

### Self-calibration (no manual net line)
Every anchored rally hands the system a labeled near-touch/far-touch pair: the serve is on a known side and the first touch after it is on the opposite side. The per-video emission model (near/far depth distributions) is learned from these pairs alone — no per-venue tuning, no user-drawn net line, and unanchored rallies are *not* mirror-symmetric to the decoder because the calibrated emissions break the tie.

### Failure mode (pre-registered rule honoured)
Rung 3 is the only failure mode: if the best possession timeline does not beat the runner-up by a margin, every action in that rally gets `side: null, reason: low_confidence`. Coverage is sacrificed; accuracy never is. Guessing does not happen.

## 5. Storage: side IDs, late binding

Attribution writes **abstract side IDs** (`near` / `far`, scoped to a set-segment), never team names. Name binding is applied at read time:

- **v1 binding source:** existing court-config UI (user names teams and picks their starting side).
- **Upgrade path:** scoreboard OCR (item C) infers binding automatically (score-column increment + side-change rule identifies which physical side each named team is on).
- **Set switches:** user-configured switch frames (existing mechanism) for v1; logic-state score model or OCR infers them later.

Consequence: renames, binding corrections, and switch fixes are metadata edits — no re-attribution pass, unlike today's `court-config PUT → full re-run` coupling.

## 6. Per-action export (unblocks item A — schema redesign)

Each attributed action carries:

| Field | Values |
|---|---|
| `side` | `near` / `far` / `null` |
| `side_confidence` | decoder-derived, discounted near crossings |
| `anchor` | `serve_bbox` / `service_segment` / `match_state` |
| `derivation` | `interval` / `block_inverted` |
| `flags` | `near_crossing`, `low_confidence`, grammar-contradiction flags |

Each rally carries: the possession timeline (intervals + crossing frames), decoder margin, anchor rung used, jersey-agreement rate.

## 7. Validation plan (what the 85% rule judges)

Two tiers, each doing the job only it can:

1. **OCR tier (item C, sequenced first):** scoreboard GT on ~389 rallies validates serving-side anchors and side→team binding automatically. Cannot see per-action errors.
2. **Human tier — the headline number:** stratified sample of ~200 actions, one question each ("near team or far team?"). Stratification **over-samples `block` and `near_crossing` cases** so the net-adjacent failure mode cannot hide in the easy majority. Human verdict column mandatory (the `video5_gt.csv` lesson). Measures attribution accuracy of detected actions only — never recall.

Pre-registered rule applies to the human-tier number: **≥85%** build as headline · **70–85%** ship with prominent confidence · **<70%** park and pivot to court calibration. Reported alongside **coverage** (fraction of actions attributed after rung-3 drop-outs) — the two-number honesty rule. Self-consistency metrics (alternation violations, grammar flags, jersey agreement) are diagnostics, never the headline.

## 8. Placement

A **pure, idempotent module in the logic-state layer** — its first inhabitant. Consumes only stored data (no frames, no models, no GPU):

- Auto-runs at the end of `video_processor` post-processing for new videos.
- Re-runnable on demand for existing videos — the whole library becomes attributable retroactively, and decoder iteration takes seconds, not video-reprocess cycles.

## 9. Decision log (grill session, 2026-07-25)

| # | Decision | Choice | Killed alternative(s) |
|---|---|---|---|
| 1 | Camera setup | **Single view only** | Second synchronized camera (hardware/sync burden; the wanted signal already stored; cross-view validation solves recall, not attribution) |
| 2 | Backbone | **Ball-possession spine; grammar = verifier** | Grammar-primary (§6.1 original — inputs too sparse/noisy); day-one joint fusion (complexity before evidence) |
| 3 | Decoder | **Serve-anchored 2-state HMM, per-video self-calibration** | Per-touch thresholds (0.32/0.40 separation); Δy thresholds + repair rules (50%+ broken at birth); trained classifier (no labels) |
| 4 | Side inheritance | **Hard + block inversion + near-crossing discount, full provenance** | Pure inheritance (100% wrong on blocks); fully probabilistic per-action posteriors (machinery without a consumer) |
| 5 | No-anchor path | **3-rung ladder** (serve bbox → service-segment ball anchor + match-state prior → unattributed) | Anchor-or-nothing (caps coverage ~71%); always-output (ships coin flips) |
| 6 | Jersey signal | **Audit only — zero votes in decode** | Fuse now (unvalidated signal into core inference); delete (loses a free independent canary) |
| 7 | Binding | **Side IDs stored; names bound at read time; court-config v1, OCR upgrade** | Bake names in (status quo — rename ⇒ full re-run); OCR-first (couples ship date to item C) |
| 8 | Validation | **OCR tier (anchors, ~389 rallies) + stratified ~200-action human sample (headline)** | OCR-only (per-action errors invisible); human-only (discards free GT) |
| 9 | Placement | **Logic-state module; auto-run post-processing; re-runnable on demand** | Worker-only wiring (iteration rides reprocess cycle); on-demand only (new uploads unattributed) |

## 10. Deliberately deferred to implementation

- Exact touch-extraction parameters (prominence, gap guards) — tune against the OCR/human GT, not by feel.
- Whether ball x and bbox size join the emission model — measure their marginal value once the decoder exists.
- Grammar-checker rule inventory — lives with the logic-state build (item B), consumes this module's output.
- Jersey fusion into the decoder — reconsider only after OCR measures jersey accuracy per cluster.
