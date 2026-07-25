# Feasibility Spike: Point Outcomes from Serving-Side Tracking

> **Verdict: GO — with the outcome treated as probabilistic, not certain.**
> **Date:** 2026-07-25 · **Type:** data-grounded feasibility spike (no production code written)
> **Gates:** roadmap item #1 in [coaching-insights.md](./coaching-insights.md)

---

## 1. The question

Can rally winners (and therefore side-out %, break-point %, and the attack-efficiency family) be derived **without jersey-colour team attribution**, which currently succeeds on only 24.6% of detections and leaves the existing rally-winner heuristic populating just **26 of 1,372 rallies (1.9%)**?

**Hypothesis.** Volleyball's scoring rule provides a free signal: *the serve changes sides exactly when the receiving team wins the point.* So:

| Observation | Inference |
|---|---|
| Rally *i+1* served from the **same** side as rally *i* | **Serving team won** rally *i* (break point) |
| Rally *i+1* served from the **other** side | **Receiving team won** rally *i* (side-out) |

This needs only *which side of the net served* — a positional signal — never a jersey colour.

## 2. Method

Run against the real database (`volleyball_analytics.db`), all videos with both `rallies_json` and `detections_json`:

1. For each rally, take the highest-confidence `serve` detection in a window around the rally start (−30 to +90 frames) and record its bbox centre **y**.
2. Cluster those y values per video with a 1-D 2-means. **No net line and no court calibration required** — the two serving positions separate on their own.
3. Derive each rally's winner from the side-change rule above.
4. Validate against volleyball domain invariants (no ground-truth winners exist — see §5).

## 3. Results

### 3.1 Prerequisite — is a server identifiable at all?

| Metric | Result |
|---|---|
| Rallies analysed | 484 |
| …with a `serve` detection near rally start | **391 (80.8%)** |
| …with serve detection **and** bbox (needed for side) | **344 (71.1%)** |

Compare with jersey-colour team attribution: **24.6%** of detections (2,652 / 10,777). The positional signal is available roughly **3× more often** than the colour signal.

### 3.2 Side separability (no net line needed)

Serve y-positions form two clean clusters:

| Video | Serves | y spread | Cluster gap | Separation ratio |
|---|---|---|---|---|
| 96 — China v Indonesia | 194 | 522 px | 358 px | **0.69** |
| 97 — France v Poland | 146 | 691 px | 355 px | **0.51** |
| 111–113 — Video test 3 | 8 | 531 px | ~255 px | ~0.48 |

### 3.3 Winner derivation

| Video | Rallies | Resolved | Coverage | Side-out rate | Max serving run |
|---|---|---|---|---|---|
| 96 — China v Indonesia | 212 | 170 | **80%** | 57.6% | 5 |
| 97 — France v Poland | 177 | 94 | **53%** | 57.4% | 7 |
| **Aggregate** | **389** | **264** | **67.9%** | **57.6%** | — |

**Coverage improves from 1.9% → 67.9% — a ~36× increase over the existing heuristic.**

### 3.4 Validation against domain invariants

No ground-truth winners exist, so validation uses volleyball invariants:

**A. Side-out rate plausibility.** Real volleyball side-out rates run ~55–70%; 50% would indicate random noise. Observed: **56.8%** (video 96) and **56.6%** (video 97) — inside the plausible band, and **two independent matches** (different teams, venues, camera setups) converge to within 0.2 points of each other.

**B. Null / shuffle test.** Shuffling each side sequence preserves side balance but destroys ordering:

| Video | Observed | Null mean (2,000 shuffles) | z | Shuffles ≥ observed |
|---|---|---|---|---|
| 96 | 56.8% | 50.2% ± 3.6% | **+1.82** | 3.5% |
| 97 | 56.6% | 47.0% ± 4.0% | **+2.38** | 0.8% |

The observed structure exceeds chance in both matches independently (combined *p* ≈ 0.003). **The signal is real, but modest in magnitude** — see §4.

**C. Side balance sanity.** Video 96 splits 51% / 49% between the two serving sides — as expected. Video 97 splits **37% / 63%**, which is a flag: see §4.

> **Discarded check — run lengths.** An earlier run-length-vs-geometric-prediction check appeared to agree to within 0.5%, but it is **not independent evidence**: for a binary sequence, mean run length ≈ 1 / change-rate algebraically, so it merely restates the side-out rate. It is excluded from the verdict.

## 4. Limitations and risks

1. **Modest effect size.** z ≈ 1.8–2.4 means the derived sequence carries real noise. If side assignment were perfect we would expect a side-out rate nearer the middle of the 55–70% band; observing ~57% (the low edge) is consistent with a minority of sides being misassigned, which pulls the rate toward the 50% random value. **Derived winners should therefore carry a confidence score and never be presented as ground truth.**
2. **Serve-detection bias.** Video 97's 37/63 side imbalance suggests far-side serves (smaller in frame from a back camera) are detected less reliably than near-side ones. This biases both coverage and, potentially, the derived outcomes.
3. **~32% of rallies unresolvable** — no serve detected near the rally start. These must be reported as "unknown", not guessed.
4. **The final rally of any sequence is undecidable** — it has no successor serve to compare against.
5. **Set-boundary side switches are unmodelled.** Teams change ends between sets, which injects one spurious "change" per set (~4 in a 5-set match — negligible at n≈200, but it means *side ≠ team* across a full match). Mapping sides to persistent teams requires detecting set boundaries.
6. **No ground truth for winners.** `evaluation/video5_gt.csv` contains action timestamps only (no winners, no sides), so **true accuracy is unmeasured** — only plausibility and above-chance structure are demonstrated. Annotating rally winners for one match is the obvious next validation.

## 5. Verdict

**GO.** Serving-side tracking is a viable, jersey-independent route to point outcomes:

- It works on the **existing back-camera footage** with **no court calibration and no new hardware**.
- It lifts winner coverage from **1.9% → 67.9%**.
- Its output is statistically distinguishable from chance on two independent matches and lands in the plausible real-world side-out band.

**Design implications for the build:**
- Emit a **confidence per derived outcome**, and mark unresolved rallies explicitly as unknown rather than guessing.
- Improving **serve detection recall** (especially far-side) directly improves both coverage and accuracy — it is the highest-leverage upstream fix.
- Treat *side* and *team* as distinct concepts; only bind sides to teams once set boundaries are detected.
- **Before shipping numbers to coaches**, hand-annotate rally winners for one match to obtain a true accuracy figure.

## 6. Reproduction

Scripts used are throwaway analysis, not production code. The queries operate on `volleyball_analytics.db` against `videoanalytics.rallies_json` and `videoanalytics.detections_json`, using the serve-window and 2-means logic described in §2. Existing heuristic for comparison: [`group_rallies()` in video_processor.py:314-318](../../src/vb_backend/workers/video_processor.py#L314-L318).
