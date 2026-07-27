# Item C: Scoreboard OCR — Ground Truth for 314 Rallies

> **Status: DELIVERED.** Build item **C** of the C→A→B sequence.
> **Date:** 2026-07-26 · **Code:** [`scripts/evaluation/`](../../scripts/evaluation/) · **Data:** [`evaluation/scoreboard/`](../../evaluation/scoreboard/)
> **Gates:** the possession decoder (`src/vb_backend/logic/possession.py`), per [team-attribution.md](../design/team-attribution.md) §7.

---

## 1. What was built

Videos 96 and 97 carry a burned-in overlay ([logic-state.md](../design/logic-state.md) §8). Reading it per sampled frame turns it into the measuring stick everything downstream is judged against.

| Artifact | What it is |
|---|---|
| `scripts/evaluation/scoreboard_ocr.py` | OCR engine, video scan, score timeline, rally-GT derivation, spot-check worksheet |
| `scripts/evaluation/build_digit_atlas.py` | Reproducible atlas build, with automatic validation of the one human step |
| `scripts/evaluation/test_scoreboard_ocr.py` | 22 tests, stdlib `unittest` (the project has no pytest; no dependency added) |
| `scripts/evaluation/measure_serving_side.py` | Scores the serving-side→winner chain against the GT |
| `evaluation/scoreboard/video{96,97}_reads.json` | Full per-sample read timeline with confidences and margins |
| `evaluation/scoreboard/video{96,97}_rallies.csv` | Derived rally GT — the human-inspectable deliverable |

GT lives in files under `evaluation/`, deliberately **not** in a `videoanalytics` column: ground truth must not share a table with system output (the `video5_gt.csv` lesson), and it must survive video reprocessing.

## 2. The overlay is easier than expected — and identical across both videos

The decisive measurement: the overlay's **ink column-runs are byte-identical in videos 96 and 97** despite 720p vs 1080p. It is rendered at a *fixed pixel size*, horizontally centred and top-anchored — not scaled with resolution. So a single geometry spec and a single 10-glyph atlas serve both videos, and `x_offset(width) = (width - 1280) // 2` is the only per-video parameter.

| Property | Value |
|---|---|
| Digit body rows | 8–36 (cells sampled 6–38) |
| Digit pitch | 21.5 px (hence a half-pixel phase on the units cells — see §3) |
| Score fields | zero-padded to 2 digits, fixed cells |
| Overlay present | **200/200 sampled frames, both videos** — no replay/timeout dropouts |

## 3. One bug worth recording: the half-pixel phase

Fixed-cell template matching with one template per digit **silently misread every `3` in a score as an `8`**. Cause: the units-digit cells sit at a half-pixel offset (centre 622 vs a true 622.5), which blurs them; a blurred `3` scored 0.820 against template `8` and 0.814 against `3` — a **0.006 margin decided by noise**, while genuine `8`s scored 0.999.

It was caught not by eye but by a semantic check: digit `3` never appeared in either score-units field across 2,400 sampled cells, which is impossible.

| Strategy | min margin | frac margin<0.05 | digit 3 in units |
|---|---|---|---|
| single template, tight ROI | 0.0009 | 2.9% | ❌ |
| **single template, 3× upsample** | **0.157** | **0%** | ✅ |
| multi-prototype (17 clusters) | 0.175 | 0% | ✅ |

3× upsampling was chosen over multi-prototype: it is phase-agnostic, so it survives an overlay at a different sub-pixel offset, whereas multi-prototype only ties here because both videos happen to share phases.

**Guard now in place:** `build_digit_atlas.py` fails the build unless the finished atlas satisfies constraints it cannot know — rotation digits ∈ 1..6, set digits ∈ 0..3, score-tens ∈ 0..3. That is the automated check on the one human step (labelling the cluster montage).

## 4. Discovery: the overlay carries a serving indicator

An 18px underscore sits beneath one score's units digit, at rows 45–47. Measured across 500 sampled frames in both videos it is under **exactly one** of the two scores — never both, never neither.

Its meaning was then established empirically rather than assumed: across **309/309 score-increment transitions**, the side carrying the marker after a rally is the side that just scored (`marker_equals_winner_pct: 100.0`). Since the team that wins a rally serves the next one, the marker is a **per-frame, ground-truth serving-side signal** — exactly the anchor signal [team-attribution.md](../design/team-attribution.md) §4 rung 1 tries to recover geometrically.

## 5. OCR quality

| Metric | video 96 | video 97 |
|---|---|---|
| Samples (0.5s step) | 3,844 | 3,834 |
| Overlay absent | **0 (0.0%)** | **0 (0.0%)** |
| Present but unreadable | **0 (0.0%)** | **0 (0.0%)** |
| Serve marker unreadable | **0** | **0** |
| Score-increment transitions **clean** (exactly +1 to one side) | **175/175 (100%)** | **134/134 (100%)** |
| min match score | 0.961 | 0.930 |
| min classification margin | 0.146 | 0.136 |

The 100% clean-transition rate is an *unsupervised* accuracy proxy: any digit misread would surface as a non-+1 score step, because no volleyball rules were used to smooth the timeline (see §7). Zero violations across 309 transitions.

## 6. The ground truth

**314 rallies** (178 + 136) across **5 set boundaries** (3 + 2).

> ⚠️ **Correction to the prior figure.** The handoff and [spike-serving-side-outcomes.md](spike-serving-side-outcomes.md) §3.3 use **389 rallies**. That was the count of *detected* rallies in `rallies_json` (212 + 177). The true count is **314** — the pipeline **over-segments by 19% (v96) and 30% (v97)**. Every coverage percentage computed against 389 was therefore measured against an inflated denominator.

### The set-winning rally is never displayed
The board jumps straight from e.g. `24-17` to `0-0` with the set counter incremented — verified in the raw reads of both videos, where not even a single 0.5s sample shows `25-17`. Taken naively this silently drops **the set point of every completed set** (5 rallies), which is a systematically biased hole: set points are exactly the highest-leverage rallies. The winner is unambiguous from which set counter rose, so those rallies are recovered and tagged `derivation="set_point"` (final score = last displayed score, +1 to the winner). The 309 score-increment rallies carry `derivation="score_increment"`.

Independent plausibility checks on the GT:

- **Rallies per set** — v96 {42, 42, 48, 46}, v97 {44, 45, 47}: all consistent with 25-point sets.
- **Set final scores** — 25-17, 25-17, 23-25, 25-19, 25-20: all legal (including one win-by-2 from 23-24).
- **True side-out rate: 65.5%** (63.8% / 67.7%) — inside the real-world 55–70% band. The spike derived **57.6%** from geometry and [predicted its own error](spike-serving-side-outcomes.md#4-limitations-and-risks) (§4.1: *"observing ~57% (the low edge) is consistent with a minority of sides being misassigned, which pulls the rate toward the 50% random value"*). Measured against truth, that diagnosis was correct.

## 7. GT discipline: no volleyball rules were applied

`scoreboard_ocr.py` denoises **only in the time domain** — a state must be read identically on 2 consecutive samples to be confirmed, and short runs are *dropped, not merged* (merging would invent data). Score-increments-by-one and friends are volleyball rules; using them to repair the timeline would contaminate the GT used to validate rule-based inference. They are used to **measure** (§5) and never to fix.

**The one exception, stated plainly.** The set-point recovery in §6 is not pure observation. *That* a rally was won is read directly off a second overlay field (the set counter rising) — observation, not inference. But the recovered **final score** adds one point to the winner, which does assume the volleyball rule that a set ends on a single point. That assumption affects only the `score_l`/`score_r` columns of 5 rows; the winner, timing and set index of those rallies are observed. No downstream metric in §8 reads those score columns.

## 8. Measuring the serving-side → winner chain

Reproduces [spike-serving-side-outcomes.md](spike-serving-side-outcomes.md) §2 (serve bbox near rally start → 1-D 2-means over serve y → side-change rule) and scores it against the GT.

| | video 96 | video 97 | aggregate |
|---|---|---|---|
| **Logic accuracy** (rally winner) | **96.8%** (n=158) | **87.9%** (n=99) | **93.4%** (n=257) |
| **Detection coverage** (of GT rallies) | 88.8% | 72.8% | **81.8%** (257/314) |
| GT rallies matched to a detected rally | 100% | 100% | 100% |
| Serve-cluster separation ratio | 0.682 | 0.658 | — |
| Binding flips between sets | 3/3 | 2/2 | — |

**Pre-registered rule → ≥85%: BUILD as headline.**

Two caveats stated up front rather than buried:

1. **Winner accuracy and serve-side accuracy are the same number.** With a two-element side set, *"no side change ⇒ server won; side change ⇒ receiver won"* reduces algebraically to *"the winner is whoever serves next"*. The side-change rule contributes **no independent information** — the whole chain rests on serve-side detection. Reporting them as two validations would be double-counting.
2. **One binding bit per set is fitted** (cluster→score-column, by majority vote), so the chance floor is **50%, not 0%**. That the fit independently recovers a **flip at every single set boundary** (5/5) — which volleyball requires, since teams swap ends — is evidence it is finding real structure rather than noise.

### A measurement trap worth recording
The first version of this measurement anchored GT on *detected* rallies and read the serve marker at the detected rally's start. That produced an incoherent result — 100% winner accuracy sitting on top of 80.6% serve-side accuracy. Cause: the detected rally boundary lands right on the scoreboard-update boundary (lag median −0.17s, p90 0.74s), so the marker was often still showing the *previous* point's winner. It mislabelled ~19% of rallies on timing alone. The fix is to anchor on GT rallies: **the server of rally *k* is the winner of rally *k−1***, which is exact and lag-free.

## 9. What this number is and is not

This 93.4% is the **OCR tier** of [team-attribution.md](../design/team-attribution.md) §7 — it validates *anchors and side→team binding* over whole rallies. It is **not** the headline team-attribution number, which is the stratified ~200-action human sample (over-sampling `block` and `near_crossing`) and cannot be measured until the possession decoder exists. Per-action attribution errors are invisible to the scoreboard.

## 10. Consequences for the next build step

1. **Rung-1 anchors are now measurable, not assumed.** The serve marker gives per-rally ground-truth serving side for all 314 rallies, so the decoder's anchor ladder can be scored directly instead of inferred from side-out plausibility.
2. **Serve-side detection is the whole chain.** 93.4% accuracy at 81.8% coverage; improving far-side serve recall lifts both. The side-change rule needs no further validation — it is an identity.
3. **Rally over-segmentation (1.19×/1.30×) is a newly measured defect** and was previously invisible: it silently inflated every coverage denominator. Worth its own fix, and worth re-checking any past figure computed per-detected-rally.
4. **Set boundaries and end-swaps are now known**, which unblocks the side→team binding upgrade path in [team-attribution.md](../design/team-attribution.md) §5 without waiting on the court-config UI.

## 11. Open / outstanding

- **Spot-check (§7.4 of the handoff) is pending Klenis's labels.** `evaluation/scoreboard/spotcheck_worksheet.csv` (60 rows, blank verdict column) + `spotcheck_contact_sheet.png` (numbered crops) are ready. A self-check of the first 20 rows found 20/20 agreement including marker side, but that is not an independent verdict.
- Team names (`CHN`/`IDN`, `Fra`/`Pol`) are read by eye, not OCR — they are static per video and were out of scope for this milestone. Rotation zones and set counts *are* OCR'd and stored, parked for later use.
- The rally over-segmentation in §10.3 is recorded, not fixed.

## 12. Reproduction

```bash
cd scripts/evaluation
python build_digit_atlas.py                        # rebuild + validate the atlas
python -m unittest -v                              # 22 tests
python scoreboard_ocr.py scan --videos 96 97       # ~9 min, writes the GT
python scoreboard_ocr.py rederive --videos 96 97   # rebuild GT from stored reads (<1s)
python measure_serving_side.py --videos 96 97      # the two numbers
python scoreboard_ocr.py worksheet --videos 96 97 --n 30
```
