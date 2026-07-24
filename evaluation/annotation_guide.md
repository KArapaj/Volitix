# Ground Truth Annotation Guide

## What you are annotating

You are labelling **when** each volleyball action happens in the video.
You only need a **timestamp** (seconds from start) and the **action class**.
You do NOT need bounding boxes.

---

## Action Class Definitions

### spike
An attacking player jumps and hits the ball downward hard with one arm (overhead smash).
- Mark at the moment of **ball contact**, not the jump or follow-through.
- Count every spike attempt — even blocked ones.

### block
One or two players jump at the net with both arms raised to intercept a spike.
- Mark at the moment of **contact or attempt** at the net.
- If a spike and a block happen simultaneously, annotate BOTH (different timestamps within ~0.5s).

### receive
A player controls a ball arriving from the opponent — forearm pass (dig), overhand pass of a serve or hard spike.
- Mark at **ball contact**.
- Reception of a serve counts as **receive** (not serve).
- Do not mark sets here — only first-contact ball control.

### set
The setter (or any player) uses fingertips to precisely direct the ball upward for a spike.
- Mark at **ball contact**.
- Usually the second touch in a rally sequence.
- Overhand setting motion — looks like pushing the ball with both hands above the head.

### serve
A player serves from behind the back line to start a rally.
- Mark at the moment the player **contacts the ball** to serve.
- Count every serve attempt (even faults).

---

## Annotation Format (CSV)

```
timestamp_sec,class,notes
12.50,spike,team A attack left side
14.20,block,team B double block
16.80,receive,team A back row receive
18.40,set,setter quick set
20.10,serve,team B jump serve
```

**Rules:**
- `timestamp_sec` — decimal seconds from video start. Use VLC: View → Status Bar shows time.
- `class` — exactly one of: `spike`, `block`, `receive`, `set`, `serve` (lowercase)
- `notes` — optional, free text for your reference

---

## How to Annotate Efficiently

### Method A: Correct the template (fastest)
1. Run: `python scripts/utils/evaluate_model.py --video_id <ID> --generate_template evaluation/<name>_gt.csv`
2. Open the template CSV — it contains what the system detected.
3. Open the video in VLC or the browser.
4. For each row in the template: seek to that timestamp, decide if the detection is correct.
   - **Correct detection** → keep the row as-is
   - **Wrong class** → fix the `class` column
   - **False positive (wrong detection)** → DELETE the row
5. After reviewing all template rows, watch the full video again for **missed events**.
   - Add a new row for each action the system missed.
6. Save the CSV. The `confidence_system` column is ignored during evaluation.

### Method B: Annotate from scratch
1. Open the video in VLC (or any player with time display).
2. Watch at 0.5x speed if needed.
3. For every action, pause and note the timestamp + class.
4. Save as CSV in `evaluation/`.

---

## Timestamp Tips

- VLC: `Ctrl+T` opens "Go to time" dialog. Status bar at bottom shows `HH:MM:SS.mmm`.
- In the system's web UI: hover over timeline events — timestamp shown in seconds.
- **Tolerance**: the evaluation script allows ±1.5 seconds tolerance by default, so you don't need sub-frame precision.

---

## Example File Names

```
evaluation/
  video3_gt.csv        # ground truth for video_id=3
  videotest_gt.csv     # ground truth for the near-domain test video
  usc_game_gt.csv      # ground truth for USC match
  results/
    video3_results.json
    videotest_results.json
```

---

## What Counts as a "Good" Test Set

For a UK dissertation evaluation, you need:
- At least **2 different videos** (ideally from different domains)
- At least **20 events per class** across the test set (more = more reliable metrics)
- Ground truth annotated **before** looking at the system output in detail

A single 5-minute clip from a match should give you 30–50+ events across classes.
