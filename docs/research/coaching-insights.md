# Coaching-Insights Research: Semi-Professional Volleyball Analytics

> **Status:** Research / discovery deliverable. No code changes. Adopts no competitor schema.
> **Purpose:** Decide, with evidence, *what* a coach's dashboard should show and *whether Volitix's current single-camera pipeline can produce it* — so the later call on court calibration, player identity, and multi-camera is made from a mapped roadmap rather than a hunch.
> **Date:** 2026-07-25

---

## 1. Purpose & Method

### 1.1 What this document is
A feasibility-mapped taxonomy of the statistics and insights a **semi-professional** volleyball coach uses, anchored to the industry-standard framework (Data Volley / FIVB conventions). Each insight is mapped to the data it requires, to what Volitix produces **today**, and to a feasibility verdict. The semi-professional set is treated as the **ceiling**; a **lite** projection (fewer surfaced numbers, same underlying values) is derived for simpler users. Both **team-level** and **per-player** views are in scope.

### 1.2 What this document is *not*
- Not an implementation plan. The roadmap section ranks options but commits to nothing.
- Not an adoption of any competitor's data schema. The competitor teardown is informational.
- Not validated by primary research. See the caveat below.

### 1.3 Method & sources
- **Desk research only.** No coach interviews were conducted this round. The semi-professional "ceiling" is inferred from the published stat conventions that pro/semi-pro teams already use (Data Volley coding, FIVB stat definitions) and from coaching-analytics literature. This is defensible because semi-pro volleyball analytics is *highly standardised* — the sport has a de-facto worldwide coding vocabulary — but it means "what coaches want" here reflects **documented practice**, not surveyed preference. A primary-research round (interviewing 3–5 club/semi-pro coaches) is the obvious validation follow-up.
- **Feasibility grounding** ("What Volitix produces today") was taken directly from the codebase and a real processed video (video 122), not from memory: the `VideoAnalytics` JSON columns, the analytics API schemas (`src/vb_backend/schemas/analytics.py`), and the worker's `generate_summary` / `group_rallies` outputs.

Sources are listed in [§8](#8-sources).

---

## 2. Framework Primer — the language semi-pro coaches speak

### 2.1 The skills
Volleyball statistics are organised around a fixed set of **contactable skills**. Data Volley codes five-to-six: **serve, reception (pass), set, attack (spike), block, dig** (plus "free balls"). Volitix's action detector recognises **serve, receive, set, spike, block** (and tracks the **ball**). Note the vocabulary mismatch that matters downstream:

- Volitix's **`receive`** class conflates two distinct skills the standard framework separates: **reception** (first contact off an opponent's *serve*) and **dig** (first contact off an opponent's *attack*). They are different stats with different coaching meaning.
- There is **no `dig` class** in the model — `receive` is the closest proxy.

### 2.2 Game phases (complexes)
Coaches split every rally into two phases, and most high-value stats are phase-specific:

| Phase | Also called | Sequence | Key metric |
|---|---|---|---|
| **Side-out** | Complex 1 / K1 | reception → set → attack (receiving team tries to win serve back) | **Side-out %** |
| **Break-point** | Complex 2 / K2 | serve → dig → set → counter-attack (serving team tries to score) | **Break-point %** |

Side-out % (points won when receiving) above ~60% is considered strong. This phase split is fundamental — an attack in side-out vs an attack in transition are coached differently.

### 2.3 Rotations
Teams rotate through **six positions (P1–P6)**, and serious analysis is **broken down by rotation** — e.g. "we side-out at 70% in rotation 1 but 45% in rotation 4." Rotation analysis requires knowing player positions on court and tracking the rotation state.

### 2.4 The core efficiency formulas
| Stat | Formula | Notes |
|---|---|---|
| **Attack efficiency (hitting %)** | `(Kills − Attack Errors) / Total Attempts` | The headline attacker metric. Requires classifying each attack's *outcome*. |
| **Kill %** | `Kills / Attempts` | |
| **Reception rating** | weighted average on a 0–3 (or 0–4) scale | 3 = perfect pass to setter; 0 = reception error/ace against. |
| **Reception positive %** | `(perfect + positive receptions) / total` | |
| **Serve rating / ace %** | `Aces / serve attempts`; serve grade on 0–4 scale | Requires the *result* of the serve (ace / error / in-play, and quality of ensuing reception). |
| **Side-out %** | `points won on reception / receptions` | Requires point outcomes. |

**The pattern to notice:** almost every semi-pro metric is **outcome-weighted** (kill vs error, ace vs error, perfect vs poor pass) and often **player-** and **rotation-specific**. Counting that an action *happened* is the amateur floor; grading its *result* and attributing it to a *player* in a *rotation* is the semi-pro ceiling.

---

## 3. Competitor Teardown *(informational — adopt nothing)*

Two distinct product categories exist. Which one Volitix resembles determines its honest positioning.

### 3.1 Manual human-coding tools
| Tool | What it produces | How it works |
|---|---|---|
| **Data Volley** (Data Project) | The de-facto standard. Full per-touch coding of all skills, efficiency ratings, rotation/phase breakdowns, opponent scouting reports. | **100% manual.** A trained human scout codes every touch live or from video using compound codes. Rich and accurate, but slow, expensive, and inaccessible to amateurs. |
| **VolleyStation PRO** | Similar depth to Data Volley with a modern UX: real-time stats, setter-distribution tendencies, per-action coordinates, bench-mode tablet view, digital scoresheet. | **Manual**, but streamlined. "Dual coding": one scout codes contacts/effects, a second corrects and adds precise coordinates via mapping mode. Coordinates are **human-entered**, not detected. |
| **Hudl VolleyMetrics** | Professional analytics for college/pro: every touch on both sides of the net, detailed reports, scouting. | **Manual service** — Hudl's human analysts code the match and deliver within ~12 hours. |

### 3.2 AI-automated tools
| Tool | What it produces | How it works |
|---|---|---|
| **Balltime** (now Hudl) | **The closest competitor to Volitix.** Automatic action recognition (serve/spike/dig/…), **player identification**, rally breakdown with dead-time removal, **ball trajectories**, **vertical jump height**, **automatic scorekeeping**, scouting reports. | **Automated CV, single camera.** Works best **filmed from behind the serving line** at 1080p — *the exact setup Volitix uses.* Upload phone/game footage; the model does the rest. |
| **Hudl Assist (Volleyball AI)** | AI breakdown with no coding/tagging; identifies every player touch and result; **six-zone floor tendency reports**. | Automated after upload. |

### 3.3 What this means for Volitix (honest read)
- The **manual tools** (Data Volley, VolleyStation, VolleyMetrics) define the *data ceiling* but require a human scout. Volitix's automation is the differentiator against them.
- **Balltime already occupies Volitix's exact niche** (automated, single back-camera) and produces several things Volitix does not: player ID, ball trajectories, jump height, automatic scoring. This is not a reason to stop — it is the **precise specification of Volitix's gap list**, and it confirms these capabilities are achievable from the same camera setup. Volitix's realistic positioning is an **open / self-hosted / free** automated single-camera analytics tool (and a strong engineering portfolio piece), not a Balltime-beater on features.
- Hudl Assist's **six-zone tendency report** is the single most-cited automated feature that Volitix cannot produce today, and it depends entirely on **court calibration**.

---

## 4. The Feasibility Matrix *(core)*

**Feasibility legend:** ✅ **Yes** = producible today from existing outputs · 🟡 **Partial** = approximable today with added logic or as a degraded proxy · ❌ **No** = requires a capability not yet built.
**Tier:** *Full* = semi-pro ceiling · *Lite* = surfaced to simpler users (same underlying data, fewer numbers shown).
**Level:** Team · Player · Both.

### 4.1 Serve
| Insight | Coach question | Data required | Volitix today | Feasibility | Blocker | Tier | Level |
|---|---|---|---|---|---|---|---|
| Serve count | How many serves did we hit? | serve detections | `serves_count`; service segments + cross-validation | ✅ Yes | — | Lite | Team |
| Serves per player | Who served, how often? | serve + player identity | serve detections only | ❌ No | Player ID | Full | Player |
| Ace count / ace % | How many serves scored directly? | serve + point outcome | serve detections only | ❌ No | Point-outcome inference | Full | Both |
| Serve error % | How often did we miss the serve? | serve + outcome | — | ❌ No | Outcome inference | Full | Both |
| Serve rating (0–4) | How much pressure did our serve create? | serve + quality of ensuing reception | serve + receive detections (unlinked) | ❌ No | Outcome + reception grading | Full | Both |
| Serve target zone | Where do we/opponents serve? | serve + landing court coordinates | — (court coords disabled) | ❌ No | Court calibration | Full | Both |
| Serve type (float/jump) | What serve types do we use? | serve sub-classification | single `serve` class | ❌ No | Serve-type classifier | Full | Both |
| Serve → rally pressure | Do our serves trigger long/short rallies? | serve linked to ensuing rally length | serve + rally durations | 🟡 Partial | Serve-to-rally linking logic | Full | Team |

### 4.2 Reception (pass)
| Insight | Coach question | Data required | Volitix today | Feasibility | Blocker | Tier | Level |
|---|---|---|---|---|---|---|---|
| Reception count | How many serves did we pass? | reception (first touch after serve) | `receives_count` (conflates reception + dig) | 🟡 Partial | Separate reception from dig via phase | Lite | Team |
| Receptions per player | Who is passing? | reception + player ID | — | ❌ No | Player ID | Full | Player |
| Reception rating (0–3) | How good are our passes? | reception + pass-quality grade | occurrence only, no quality | ❌ No | Pass-quality model (**core semi-pro stat**) | Full | Both |
| Reception positive/perfect % | What % of passes were in-system? | graded receptions | — | ❌ No | Pass-quality model | Full | Both |
| Reception zone | Where are we passing from? | reception + court coordinates | — | ❌ No | Court calibration | Full | Both |

### 4.3 Set
| Insight | Coach question | Data required | Volitix today | Feasibility | Blocker | Tier | Level |
|---|---|---|---|---|---|---|---|
| Set count | How many sets? | set detections | `sets_count` | ✅ Yes | — | Lite | Team |
| Sets per setter | Setter workload? | set + player ID | — | ❌ No | Player ID | Full | Player |
| Set distribution | Where does the setter distribute? | set → attacker/zone link | set detections only | ❌ No | Player ID + zones | Full | Both |
| Set tempo (quick/high) | Are we running a fast offense? | ball trajectory height + timing | per-frame ball bbox, no height/tempo | ❌ No | Ball trajectory + tempo classifier | Full | Both |
| Assists | Sets that led to kills? | set linked to a kill | set detections; no outcomes | ❌ No | Outcome + set→attack linking | Full | Both |

### 4.4 Attack (spike)
| Insight | Coach question | Data required | Volitix today | Feasibility | Blocker | Tier | Level |
|---|---|---|---|---|---|---|---|
| Attack count | How many attacks? | spike detections | `spikes_count` | ✅ Yes | — | Lite | Team |
| Attacks per player | Who is hitting, how often? | spike + player ID | — | ❌ No | Player ID | Full | Player |
| Kills / kill % | How many attacks scored? | spike + outcome | — | ❌ No | Outcome inference | Full | Both |
| Attack errors | How often did we hit out/blocked? | spike + outcome | — | ❌ No | Outcome inference | Full | Both |
| **Attack efficiency `(K−E)/att`** | Headline attacker metric | spike + kills + errors + attempts | attempt count only | ❌ No | Outcome inference | Full | Both |
| Attack tendencies by zone (six-zone) | Where do we/opponents attack from & to? | spike + court zones | — | ❌ No | Court calibration | Full | Both |
| Attack landing / direction | Where do our attacks land? | spike + ball landing coordinate | — | ❌ No | Court calibration + ball landing | Full | Both |
| Side-out attack success | Do we convert first-ball attacks? | spike + phase + outcome | spike + phase (segments) | ❌ No | Outcome inference | Full | Both |

### 4.5 Block
| Insight | Coach question | Data required | Volitix today | Feasibility | Blocker | Tier | Level |
|---|---|---|---|---|---|---|---|
| Block count | How many blocks? | block detections | `blocks_count` | ✅ Yes | — | Lite | Team |
| Blocks per player | Who is blocking? | block + player ID | — | ❌ No | Player ID | Full | Player |
| Stuff blocks / block errors | How many blocks scored / gave points? | block + outcome | — | ❌ No | Outcome inference | Full | Both |
| **Block timing vs spike** | Are our blocks early/late? | block + spike timestamps | both timestamps exist; inference rules already pair set→block→spike gaps | 🟡 Partial | Spike↔block pairing logic (partly present) | Full | Both |
| Block touches / deflections | Are we touching balls at the net? | fine-grained touch detection | — | ❌ No | Touch detection | Full | Both |

### 4.6 Dig / defense
| Insight | Coach question | Data required | Volitix today | Feasibility | Blocker | Tier | Level |
|---|---|---|---|---|---|---|---|
| Dig count | How many defensive digs? | dig (first touch after opponent attack) | `receive` class (conflated with reception) | 🟡 Partial | Separate dig from reception via phase/timing | Lite | Team |
| Digs per player | Who is defending? | dig + player ID | — | ❌ No | Player ID | Full | Player |
| Dig success | Did the dig keep the ball in play? | dig + outcome | — | ❌ No | Outcome inference | Full | Both |

### 4.7 Team / rally / phase
| Insight | Coach question | Data required | Volitix today | Feasibility | Blocker | Tier | Level |
|---|---|---|---|---|---|---|---|
| Rally count | How many rallies? | service-to-service grouping | `rallies_json` | ✅ Yes | — | Lite | Team |
| Rally duration (avg/dist) | How long are our rallies? | rally durations | `duration_seconds` per rally | ✅ Yes | — | Lite | Team |
| Actions per rally | How much contact per rally? | action count per rally | `action_count` | ✅ Yes | — | Lite | Team |
| Action sequences / patterns | What are our common patterns? | ordered actions + transitions | `action_sequence`, `transition_matrix` | ✅ Yes | — | Full | Team |
| Team action mix over time | How does our play change across sets? | timeline of actions | timeline endpoint | ✅ Yes | — | Full | Team |
| Team identity (A vs B) | Which team did what? | team attribution | jersey-colour K-means `team` label (may be null) | 🟡 Partial | Reliable jersey clustering on amateur footage | Full | Team |
| **Side-out %** | Do we win points on reception? | phase + point outcome + serving team | service segments; rally winner heuristic (often null) | ❌ No | Point-outcome inference | Full | Team |
| **Break-point %** | Do we score when serving? | phase + outcome | as above | ❌ No | Point-outcome inference | Full | Team |
| Point outcomes / scoreline | What's the score progression? | per-rally point winner | `winner` heuristic present, usually unpopulated | ❌ No | Point-outcome inference | Full | Both |
| Rotation (P1–P6) analysis | How do we perform per rotation? | player positions + rotation state | — | ❌ No | Player ID + court positions + rotation tracking | Full | Both |
| Momentum / scoring runs | Are we on a run or a slide? | sequence of point outcomes | rally winner heuristic (weak) | ❌ No | Point-outcome inference | Full | Team |

---

## 5. Gap Analysis — where the "No" cells cluster

Every ❌ in §4 traces back to one of **five missing capabilities**. Ranked by how many high-value insights they unlock:

1. **Point-outcome inference** *(kill / error / ace / point winner)* — Blocks attack efficiency, kill %, ace %, side-out %, break-point %, momentum, scoreline. **This is the single biggest unlock and needs no new hardware or calibration** — it is a reasoning layer over the existing action + rally + game-state data (e.g. "spike immediately followed by service segment and rally end → kill"). Highest value-to-effort ratio.

   > **⚠ Empirical check (2026-07-25, whole DB):** a rally-winner heuristic *already exists* in `group_rallies()` ([video_processor.py:314-318](../../src/vb_backend/workers/video_processor.py#L314-L318)) and it **fails 98% of the time — only 26 of 1,372 rallies across 81 videos have `winner` populated.** Root cause: the heuristic walks back to the last spike/serve and requires `event["team"]`, but **jersey-colour team attribution succeeds on only 24.6% of detections (2,652 / 10,777)**. So outcome inference is *not* free — it inherits the team-attribution failure.
   > **Implication:** a jersey-colour-dependent approach is the wrong path. The promising alternative is **serving-side tracking** — in volleyball the serve changes sides exactly when the receiving team wins the point, so point winners can be derived from *which side of the net serves each rally* (a positional signal via the net line) without ever identifying jersey colours. **This needs a feasibility spike before committing.**
2. **Player identity** *(stable per-player tracking + jersey number)* — Blocks *every* per-player row (the entire Player column). Currently `track_id` exists but Norfair resets per segment, so there is no match-long identity. This is what separates "team totals" from a real scouting tool.
3. **Court calibration** *(single-camera homography → court coordinates)* — Blocks all zone/spatial insights: serve target, reception zone, six-zone attack tendencies, attack landing. Achievable from the existing back camera; the keystone for the "top-down / trajectory" visual features discussed separately.
4. **Skill disambiguation & quality grading** — Separating `receive` into **reception vs dig** (feasible via game phase), and grading **reception quality (0–3)** (needs a model). The reception-rating gap matters because pass quality is one of the most-used semi-pro stats.
5. **Ball trajectory / height** *(set tempo, jump height, attack arc)* — Lowest priority for coaching value per unit effort; mostly "nice to have" and partially what a side camera would help with.

---

## 6. Full vs Lite, Team vs Player

### 6.1 Full (semi-pro) vs Lite projection
The **Lite** view is a *subset surfaced*, not a different computation. Everything in Lite is a ✅-today insight, so a "simpler" dashboard is shippable **now** without any new capability:

- **Lite dashboard (all ✅ today):** serve/set/spike/block counts; reception+dig count (labelled honestly as "receptions/digs"); rally count, average rally length, actions per rally; action-sequence patterns; team action mix over time; team A/B split where jersey clustering succeeds.
- **Full dashboard (adds ❌/🟡 as capabilities land):** per-player breakdowns, efficiency/rating stats, side-out/break-point %, zone tendencies, rotations, tempo.

### 6.2 Team vs Player
- **Team view is largely feasible today** (most §4.7 rows are ✅).
- **Player view is almost entirely blocked** by capability #2 (player identity). This is the cleanest "one capability flips a whole column" result in the matrix: build stable player identity and the entire Player tier becomes reachable (gated further by outcomes/zones for the graded stats).

---

## 7. Roadmap Implications *(ranked — no commitment)*

Ordered by coaching value ÷ effort, using the gap analysis:

0. ~~**Feasibility spike: serving-side point-outcome inference**~~ — ✅ **DONE (2026-07-25). Verdict: GO.** Rally-winner coverage goes from **1.9% → 67.9%** using serving-side changes, with no jersey dependency, no calibration, and no new hardware. Side-out rate lands at ~57% on two independent matches (plausible real-world band) and beats a shuffle null (z = 1.8–2.4). Full findings, limitations, and design implications: **[spike-serving-side-outcomes.md](./spike-serving-side-outcomes.md)**.
1. **Point-outcome inference layer** — Highest value, no hardware/calibration. Unlocks the efficiency and side-out/break-point family that *defines* semi-pro analytics. **Spike-validated (see above)** — build it on serving-side tracking, *not* jersey colour, and emit a confidence per derived outcome. Also the most defensible "novel" contribution for a dissertation/portfolio.
2. **Player identity** — Unlocks the entire per-player tier. Larger effort (tracking + jersey-number OCR or manual roster assignment), but transforms the product from "team summary" to "scouting tool."
3. **Court calibration (single-camera homography)** — Unlocks all spatial/zone insights and the top-down/trajectory visualisations; matches Hudl's six-zone report and Balltime's trajectories. Keystone for the visual features explored in the separate spatial-features discussion.
4. **Reception vs dig split + pass grading** — Medium value; the split is cheap (phase-based), the 0–3 grading is a model.
5. **Ball trajectory / tempo / jump height** — Lowest value-per-effort; revisit only if a side camera / 3D milestone is pursued.

**Immediate, zero-capability win:** ship the **Lite dashboard** (§6.1) now — it is entirely producible from today's outputs and gives coaches real value while the capabilities above are built.

---

## 8. Sources

- [The Volleyball Analyst — Volleyball Statistics Defined](https://thevolleyballanalyst.wordpress.com/2020/11/11/what-do-volleyball-statistics-actually-mean/)
- [The Volleyball Analyst — Statisticians Manual with DataVolley Codes](https://thevolleyballanalyst.wordpress.com/2020/04/12/thevolleyballanalyst-volleyball-statisticians-manual-2019-20-with-datavolley-codes/)
- [The Volleyball Analyst — Hudl vs VolleyMetrics](https://thevolleyballanalyst.wordpress.com/2024/01/21/hudl-vs-volleymetrics/)
- [SoloStats — Volleyball Statistics Explained](https://www.solostatslive.com/definitions/volleyball-statistics-explained)
- [VidSwap — Abbreviations & Formulae for Volleyball Stat Sheets & Serve Grades](https://help.vidswap.com/hc/en-us/articles/207645736-Abbreviations-Formulae-Used-In-Calculating-Volleyball-Stat-Sheets-Serve-Grades)
- [Gold Medal Squared — Is Hitting Percentage the Best Stat?](https://www.blog.goldmedalsquared.com/post/is-hitting-percentage-the-best-stat-to-rank-attackers)
- [Hudl — Volleymetrics (professional analytics)](https://www.hudl.com/products/volleymetrics)
- [Hudl — Assist Volleyball AI](https://www.hudl.com/products/assist/volleyball/ai)
- [Hudl — Balltime](https://www.hudl.com/products/balltime)
- [Balltime Academy — What is Volleyball AI?](https://academy.balltime.com/getting-started/what-is-volleyball-ai)
- [VolleyStation — PRO vs other software](https://volleystation.freshdesk.com/support/solutions/articles/103000356203-main-differences-between-vs-pro-and-other-software)
- [Sportsvisio — Volleyball AI Analysis Platforms: Comparisons](https://www.sportsvisio.com/stories/volleyball-ai-analysis-platforms-comparisons)

> **Feasibility data** was verified against the Volitix codebase (`src/vb_backend/schemas/analytics.py`, `src/vb_backend/workers/video_processor.py`) and processed video 122's `VideoAnalytics` JSON columns on 2026-07-25.
