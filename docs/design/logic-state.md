# Design: The Logic State

> **Status:** Design agreed (via grill session, 2026-07-25). Not yet implemented.
> **Depends on:** ~~two open items~~ — *team-attribution strategy* **resolved 2026-07-25** ([team-attribution.md](team-attribution.md)); *schema definition* (item A) now unblocked.
> **Related:** [team-attribution.md](team-attribution.md) · [coaching-insights.md](../research/coaching-insights.md) · [spike-serving-side-outcomes.md](../research/spike-serving-side-outcomes.md)

---

## 1. What the logic state is

A belief-maintaining layer sitting **between raw detections and the application**. Instead of the app consuming per-frame detections directly, it consumes a coherent, rule-checked model of the match.

It maintains **two belief layers**:

| Layer | Holds | Example |
|---|---|---|
| **Match state** | score, serving side, set number, each team's rotation, side→team binding | "Set 2, CHN serving, 11–13, CHN in rotation 1" |
| **Action belief** | what happened, confidence, provenance, what it was derived from | "spike by side B at f1075, conf 0.58, *inferred* from set→block gap" |

The core idea: **volleyball's rules are a strong prior that does inference work.** A match is one of the most tightly-constrained state machines in sport:

- Score advances by exactly 1 per rally, never more
- The serve changes side **only** on a side-out
- Sets end at 25 (win by 2); fifth set at 15
- Teams switch ends between sets
- A team rotates **exactly when it wins the serve back**

Because the reachable state space is so constrained, contradictions between detections and rules become **information**, not noise:

| Contradiction | What the logic state concludes |
|---|---|
| Score jumps by 2 | A rally was missed |
| Block by A, then set by B, no serve between | **A spike occurred** and was not detected |
| Serve detected from the side that shouldn't be serving | Either the state or the detection is wrong — weigh by confidence, flag |

That second row is the key insight: **the sequence grammar exposes missing actions.** A rally that never stopped must contain the touches required to keep it alive. Missing detections become explicit, locatable gaps rather than silent absences.

## 2. Why the current representation is insufficient

Detections currently live as a frame-keyed JSON blob (`detections_json`), with rallies, cross-validation, and inference warnings in separate, differently-shaped columns. To answer "who did what, in what order, in rally 5" the application must join these in code. There is no consistent per-action record carrying team, ordering, provenance, and confidence together — which is exactly what rule-based inference requires.

## 3. Evidence base (measured 2026-07-25, not assumed)

All figures from the live database and real processed videos.

### What works
| Signal | Measurement |
|---|---|
| Serve present near rally start | **80.8%** of rallies (391/484); **71.1%** with a bbox |
| Serve side separability (no net line needed) | separation ratio **0.69** (video 96), **0.51** (video 97) |
| Rally-winner coverage via side-change rule | **67.9%** (264/389) vs **1.9%** for the existing jersey heuristic |
| Side-out rate | **57.6% / 57.4%** — two independent matches, inside the real-world 55–70% band |
| Detection precision (79 human verdicts) | **78%** overall — block 100%, receive 82%, spike 77%, serve 73%, **set 67%** |

### What does not work
| Signal | Measurement |
|---|---|
| Per-action outcome attribution ("last spike by the winner") | **46%** (v96) and **19%** (v97) vs 50% chance — no signal / anti-correlated |
| Rally-ending action detected | Rallies ending on `receive`: **63%** (v96), **71%** (v97). True endings (spike/block) are being missed |
| Spike recall | **151 raw** detections across a 212-rally match — model-limited, *not* a filtering problem (62% of raw spikes are kept, the highest keep-rate of any class) |
| `receive` precision at volume | **3,782 raw** detections in one match (25× spikes) — heavily over-predicted |
| Team attribution (jersey colour) | **24.6%** of detections (2,652/10,777) |
| Geometric side assignment near the net | Fails — spikes/sets/blocks occur within pixels of the net line |

### Consequence: precision-over-recall is the correct trade
Post-processing keeps only **17–29%** of raw detections, producing **high precision, low recall**. For grammar-based inference this is the right direction: a *false* action corrupts the sequence, whereas a *missing* action can be reconstructed from the rules. The weak link is therefore `set` (67% precision), because `set` is both frequent and a load-bearing element of the sequence grammar.

## 4. Derivations the logic state unlocks

**Rotation without player tracking.** A team rotates exactly when it wins the serve back, so:

```
rotation_A(t) = (rotation_A(0) + sideouts_by_A_so_far) mod 6
```

This needs only the rally-winner sequence plus a starting rotation. The earlier feasibility matrix marked rotation ❌ *"needs player ID + court positions"* — **that was wrong**.

**Court switches without seeing them.** Score reset ⇒ set boundary ⇒ ends swap by rule. The side→team binding can be maintained across switches even when the switch is never visible on camera.

**Point outcomes.** Side-out % and break-point % — genuine semi-pro metrics — follow from rally winners alone, without per-action attribution.

## 5. Scope boundaries

**In scope:** match state, action belief, rule-based error flagging, gap inference, rotation derivation, court-switch inference, a consistent detection schema.

**~~Deferred~~ — ball trajectory.** *(Superseded 2026-07-25: un-deferred for team attribution — see [team-attribution.md](team-attribution.md).)* The ball model **already runs and its output is already stored** (10,307 detections in video 96; 13,868 in video 97 — 68× more numerous than spikes, the densest signal in the pipeline). Originally deferred by choice to keep the first version focused; the team-attribution grill measured 100% rally coverage and reversed the deferral — trajectory inflections (touches) and net crossings are now the *primary* possession/attribution signal. Still deferred from the ball's roster: rally-end ball position as an outcome signal independent of the serve-side rule.

**Out of scope for now:** per-action success/failure attribution (kill/error). Blocked by spike recall and net-adjacent side assignment — revisit after detection recall improves.

## 6. Open items (must be resolved before building)

### 6.1 Team-attribution strategy — **resolved 2026-07-25**

Full design: **[team-attribution.md](team-attribution.md)**. Summary of the resolution:

The original proposal here — propagate sides through the detected action sequence (grammar-primary) — was **rejected on evidence**: the grammar's inputs are the weakest signals in the pipeline (receive-flooded sequences, absent spikes, 67%-precise sets). The agreed design inverts it:

- **Ball-possession spine:** the already-stored ball trajectory (100% rally coverage, every processed frame) segments each rally into possession intervals via a serve-anchored two-state HMM, self-calibrated per video from serve→reception pairs. Actions inherit their interval's side; `block` inverts.
- **Grammar demoted to verifier:** consistency checking and gap-finding (its measured strength), never side assignment.
- **3-rung anchor ladder:** serve bbox → ball depth inside the VideoMAE service segment (+ match-state side-out prior) → unattributed. Measured: rung 2 rescues 100% of anchor-less rallies.
- **Jersey = audit only; side IDs stored, team names bound at read time.**
- Naive alternatives measured dead: per-touch thresholds (separation 0.32/0.40), Δy crossing thresholds (zero crossings in 46–68% of rallies, 10% alternation violations).

### 6.2 Human-in-the-loop tolerance — **resolved**
The correction loop (`DetectionFeedback` + `GET/POST/DELETE /api/analytics/{id}/feedback`) already exists and is barely used (79 entries). Resolution: **the accuracy targets stand.** Correction is a safety net, not a licence to ship low accuracy — the feature is not advertised, and the goal is a standard at which it is rarely needed.

## 7. Decision log

| Decision | Choice |
|---|---|
| Purpose | Better inference **and** real validation — self-consistency ≠ accuracy |
| Domain handling | Report **two numbers**: logic accuracy (domain-independent) vs detection coverage (domain-specific) |
| Sequencing | **C** scoreboard validation → **A** schema → **B** inference |
| Accuracy rule (pre-registered) | ≥85% build as headline · 70–85% build with prominent confidence · **<70% park and pivot to court calibration** |
| Model ambition | Rules-as-inference (probabilistic belief), not deterministic bookkeeping |
| Schema primitive | **Detection-centric** with full provenance (team, time, ordering, predecessor/successor) |
| Ball trajectory | ~~Deferred~~ **Un-deferred 2026-07-25** — primary attribution signal ([team-attribution.md](team-attribution.md)); rally-end position as outcome signal still deferred |
| Team attribution (2026-07-25) | **Ball-possession spine** — serve-anchored HMM over touch sequence; grammar = verifier; jersey = audit; side IDs + late binding ([team-attribution.md](team-attribution.md)) |
| OCR method | OpenCV template matching — no new dependency, no runtime downloads |

## 8. Validation asset: broadcast scoreboards

Videos 96 and 97 carry an identical burned-in overlay:

```
CHN | Z5 (1) 06-06 (0) Z2 | IDN        (video 96, t=600s)
Fra | Z4 (1) 02-03 (0) Z4 | Pol        (video 97, t=700s)

{TEAM_L} Z{rotation} ({sets_L}) {score_L}-{score_R} ({sets_R}) Z{rotation} {TEAM_R}
```

White-on-black, fixed position, consistent format — highly OCR-able, giving **~389 rallies of free ground truth**: rally winners (score increments), set boundaries, side→team binding, and **rotation zones to validate the rotation derivation in §4**.

Build the score timeline **independently of rally detection** — since the scoreboard gives the true point count, it also measures rally-detection recall, not just winner accuracy.

> ⚠️ **`evaluation/video5_gt.csv` is NOT ground truth.** All 164 rows carry a system confidence, zero rows were human-added, and there is no verdict column. It is a review worksheet exported from system output — it cannot measure recall (missed actions leave no row) and cannot measure precision (no verdicts). Do not use it as an evaluation set.
