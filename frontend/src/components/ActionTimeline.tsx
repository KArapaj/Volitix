/**
 * Timeline visualization showing:
 * 1. Game state bands (play/no-play/service)
 * 2. When actions occurred in the video
 * 3. Inline feedback controls (confirm/reject/relabel) for human-in-the-loop
 * 4. Zoom/pan controls + density clustering for long videos
 */
import React, { useEffect, useState, useRef, useCallback } from 'react';
import { useQuery, useMutation, useQueryClient } from '@tanstack/react-query';
import { getActionTimeline, getGameSegments, getCrossValidation, getInferenceWarnings, updateGameSegment, updateCrossValidationFlag, addGameSegment } from '../services/api';
import { ActionIcon } from './ActionIcon';
import { useActionColors } from '../hooks/useActionColors';
import type { ActionKey } from '../hooks/useActionColors';
import type { TimelineData, TimelineEvent, GameSegmentsData, CrossValidationData, CrossValidationFlag, AddGameSegmentPayload, InferenceWarningsData } from '../services/api';

interface ActionTimelineProps {
  videoId: number;
  onSeek?: (timestamp: number) => void;
  onFeedbackChange?: () => void;
  onSegmentCorrection?: () => void;
  uiMode?: 'simple' | 'advanced';
  refreshTrigger?: number;
  currentTime?: number;
}

// All valid action classes for relabeling
const ACTION_CLASSES = ['spike', 'block', 'set', 'receive', 'serve'];

// Color mapping for game states
const GAME_STATE_COLORS: Record<string, string> = {
  'play': '#22c55e',     // green
  'no-play': '#6b7280',  // gray
  'service': '#f59e0b',  // amber/yellow
};

function formatTime(seconds: number): string {
  const mins = Math.floor(seconds / 60);
  const secs = Math.floor(seconds % 60);
  return `${mins}:${secs.toString().padStart(2, '0')}`;
}

/** Map a timestamp to a 0-100% position within the current zoom window. */
function toPercent(t: number, zs: number, ze: number): number {
  return ((t - zs) / (ze - zs)) * 100;
}

function roundTime(t: number): number {
  return Math.round(t * 10) / 10;
}

type MarkerGroup = { events: TimelineEvent[]; timestamp: number; isCluster: boolean };

/**
 * Group events that are too close together (within 1/120th of the visible window)
 * into cluster badges so they don't overlap.
 */
function buildMarkerGroups(events: TimelineEvent[], zs: number, ze: number): MarkerGroup[] {
  const threshold = (ze - zs) / 120;
  const visible = events.filter(ev => ev.timestamp >= zs && ev.timestamp <= ze);
  const groups: MarkerGroup[] = [];
  let i = 0;
  while (i < visible.length) {
    const group = [visible[i]];
    while (
      i + group.length < visible.length &&
      visible[i + group.length].timestamp - visible[i].timestamp < threshold
    ) {
      group.push(visible[i + group.length]);
    }
    groups.push({ events: group, timestamp: group[0].timestamp, isCluster: group.length > 1 });
    i += group.length;
  }
  return groups;
}

// Inline segment correction panel
function SegmentCorrectionPanel({
  segment,
  segmentIndex,
  videoId,
  onClose,
  onCorrected,
}: {
  segment: { game_state: string; timestamp_start: number; timestamp_end: number; confidence: number };
  segmentIndex: number;
  videoId: number;
  onClose: () => void;
  onCorrected: (newState: string) => void;
}) {
  const [newState, setNewState] = useState(segment.game_state);
  const [saving, setSaving] = useState(false);

  const handleSave = async () => {
    if (newState === segment.game_state) {
      onClose();
      return;
    }
    setSaving(true);
    try {
      await updateGameSegment(videoId, segmentIndex, { game_state: newState });
      onCorrected(newState);
    } catch (err) {
      console.error('Failed to update segment:', err);
    } finally {
      setSaving(false);
    }
  };

  return (
    <div className="segment-correction-panel">
      <div className="scp-header">
        <span className="scp-title">Segment #{segmentIndex + 1}</span>
        <button type="button" className="scp-close" onClick={onClose}>&times;</button>
      </div>
      <div className="scp-info">
        <span>{formatTime(segment.timestamp_start)} - {formatTime(segment.timestamp_end)}</span>
        <span>Confidence: {Math.round(segment.confidence * 100)}%</span>
      </div>
      <div className="scp-controls">
        <label>
          State:
          <select value={newState} onChange={(e) => setNewState(e.target.value)}>
            <option value="play">Play</option>
            <option value="no-play">No Play</option>
            <option value="service">Service</option>
          </select>
        </label>
        <button type="button" className="scp-save" onClick={handleSave} disabled={saving}>
          {saving ? 'Saving...' : 'Save'}
        </button>
      </div>
    </div>
  );
}

// Inline service cross-validation override panel
function ServiceOverridePanel({
  flag,
  flagIndex,
  videoId,
  onClose,
  onOverride,
  onSwitchToCorrection,
}: {
  flag: CrossValidationFlag;
  flagIndex: number;
  videoId: number;
  onClose: () => void;
  onOverride: (flagIndex: number, override: 'confirmed' | 'dismissed' | null) => void;
  onSwitchToCorrection: () => void;
}) {
  const [saving, setSaving] = useState(false);
  const isHighConfidence = flag.confidence >= 0.85;

  const handleOverride = async (override: 'confirmed' | 'dismissed' | null) => {
    setSaving(true);
    try {
      await updateCrossValidationFlag(videoId, flagIndex, override);
      onOverride(flagIndex, override);
    } catch (err) {
      console.error('Failed to update cross-validation flag:', err);
    } finally {
      setSaving(false);
    }
  };

  return (
    <div className="service-override-panel">
      <div className="sop-header">
        <span className="sop-title">Service Review — No serve detected</span>
        <button type="button" className="scp-close" onClick={onClose}>&times;</button>
      </div>
      <div className="sop-info">
        <span>{formatTime(flag.timestamp_start!)} – {formatTime(flag.timestamp_end!)}</span>
        <span className="sop-confidence">
          VideoMAE confidence: <strong>{Math.round(flag.confidence * 100)}%</strong>
        </span>
      </div>
      {isHighConfidence && !flag.user_override && (
        <div className="sop-auto-note">
          VideoMAE is highly confident this is a service segment. YOLO found no serve action —
          possible fast or deceptive serve that wasn't captured.
        </div>
      )}
      <div className="sop-status">
        {flag.user_override === 'confirmed' && (
          <span className="sop-badge sop-confirmed">You confirmed this as a service</span>
        )}
        {flag.user_override === 'dismissed' && (
          <span className="sop-badge sop-dismissed">You dismissed this (not a service)</span>
        )}
        {!flag.user_override && (
          <span className="sop-badge sop-suspicious">
            {isHighConfidence ? 'Likely service — YOLO serve not detected' : 'Suspicious — no YOLO serve found'}
          </span>
        )}
      </div>
      <div className="sop-actions">
        {flag.user_override !== 'confirmed' && (
          <button type="button" className="sop-btn sop-confirm-btn" onClick={() => handleOverride('confirmed')} disabled={saving}>
            Confirm as service
          </button>
        )}
        {flag.user_override !== 'dismissed' && (
          <button type="button" className="sop-btn sop-dismiss-btn" onClick={() => handleOverride('dismissed')} disabled={saving}>
            Not a service
          </button>
        )}
        {flag.user_override != null && (
          <button type="button" className="sop-btn sop-undo-btn" onClick={() => handleOverride(null)} disabled={saving}>
            Undo override
          </button>
        )}
      </div>
      <button type="button" className="sop-edit-state" onClick={onSwitchToCorrection}>
        Edit segment state instead
      </button>
    </div>
  );
}

// Inline add segment form (replaces AddSegmentPanel)
function InlineAddSegmentForm({
  videoId, onAdded, onCancel, prefillStart
}: { videoId: number; onAdded: () => void; onCancel: () => void; prefillStart?: number }) {
  const queryClient = useQueryClient();
  const [gameState, setGameState] = useState<'play' | 'no-play' | 'service'>('play');
  const [startTime, setStartTime] = useState<string>(prefillStart != null ? String(prefillStart) : '');
  const [endTime, setEndTime] = useState<string>('');
  const [error, setError] = useState<string | null>(null);

  const mutation = useMutation({
    mutationFn: (payload: AddGameSegmentPayload) => addGameSegment(videoId, payload),
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: ['game-segments', videoId] });
      queryClient.invalidateQueries({ queryKey: ['cross-validation', videoId] });
      setStartTime('');
      setEndTime('');
      setError(null);
      onAdded();
    },
    onError: (err: Error) => {
      setError(err.message || 'Failed to add segment');
    },
  });

  const handleSubmit = () => {
    setError(null);
    const s = parseFloat(startTime);
    const e = parseFloat(endTime);
    if (isNaN(s) || isNaN(e)) {
      setError('Start and end times must be valid numbers');
      return;
    }
    if (s < 0) {
      setError('Start time must be >= 0');
      return;
    }
    if (e <= s) {
      setError('End time must be greater than start time');
      return;
    }
    mutation.mutate({ game_state: gameState, timestamp_start: s, timestamp_end: e });
  };

  return (
    <div className="inline-add-form">
      <div className="inline-add-fields">
        <select value={gameState} onChange={(e) => setGameState(e.target.value as 'play' | 'no-play' | 'service')} aria-label="Game state">
          <option value="play">Play</option>
          <option value="no-play">No Play</option>
          <option value="service">Service</option>
        </select>
        <div className="inline-time-field">
          <input
            type="number"
            min={0}
            step={0.1}
            value={startTime}
            onChange={(e) => setStartTime(e.target.value)}
            placeholder="Start (s)"
          />
        </div>
        <div className="inline-time-field">
          <input
            type="number"
            min={0}
            step={0.1}
            value={endTime}
            onChange={(e) => setEndTime(e.target.value)}
            placeholder="End (s)"
          />
        </div>
        <button type="button" className="inline-save-btn" onClick={handleSubmit} disabled={mutation.isPending}>
          {mutation.isPending ? '\u2026' : 'Add'}
        </button>
        <button type="button" className="inline-cancel-btn" onClick={onCancel}>Cancel</button>
      </div>
      {error && <div className="inline-add-error">{error}</div>}
    </div>
  );
}

export function ActionTimeline({ videoId, onSeek, onFeedbackChange, onSegmentCorrection, uiMode = 'simple', refreshTrigger }: ActionTimelineProps) {
  const { colors: ACTION_COLORS } = useActionColors();
  const [timeline, setTimeline] = useState<TimelineData | null>(null);
  const [segments, setSegments] = useState<GameSegmentsData | null>(null);
  const [crossValidation, setCrossValidation] = useState<CrossValidationData | null>(null);
  const [selectedSegmentIndex, setSelectedSegmentIndex] = useState<number | null>(null);
  const [selectedCVFlagIndex, setSelectedCVFlagIndex] = useState<number | null>(null);
  const [zoomRange, setZoomRange] = useState<[number, number]>([0, 0]);
  const [activeFilters, setActiveFilters] = useState<Set<string>>(new Set(ACTION_CLASSES));
  const [minConfidence, setMinConfidence] = useState(0);
  const [segmentsOpen, setSegmentsOpen] = useState(true);
  const [addRowOpen, setAddRowOpen] = useState(false);
  const [warningsOpen, setWarningsOpen] = useState(false);
  const [inferenceOpen, setInferenceOpen] = useState(false);
  const [actionsOpen, setActionsOpen] = useState(true);
  const gameStateBarRef = useRef<HTMLDivElement>(null);
  const timelineBarRef = useRef<HTMLDivElement>(null);

  const { data: timelineData, isLoading: tlLoading, error: tlError } = useQuery<TimelineData, Error>({
    queryKey: ['action-timeline', videoId, refreshTrigger],
    queryFn: () => getActionTimeline(videoId),
  });
  const { data: segmentsData } = useQuery<GameSegmentsData | null, Error>({
    queryKey: ['game-segments', videoId, refreshTrigger],
    queryFn: () => getGameSegments(videoId).catch(() => null),
  });
  const { data: crossValData } = useQuery<CrossValidationData | null, Error>({
    queryKey: ['cross-validation', videoId, refreshTrigger],
    queryFn: () => getCrossValidation(videoId).catch(() => null),
  });
  const { data: inferenceData } = useQuery<InferenceWarningsData | null, Error>({
    queryKey: ['inference-warnings', videoId, refreshTrigger],
    queryFn: () => getInferenceWarnings(videoId).catch(() => null),
  });

  const loading = tlLoading;
  const error = tlError ? tlError.message : null;

  // Sync query data into local state so mutation helpers (feedback, segment correction) work
  useEffect(() => {
    if (timelineData) setTimeline(timelineData);
  }, [timelineData]);
  useEffect(() => {
    if (segmentsData !== undefined) setSegments(segmentsData);
  }, [segmentsData]);
  useEffect(() => {
    if (crossValData !== undefined) setCrossValidation(crossValData);
  }, [crossValData]);

  // Derive duration early so zoom helpers can reference it
  const duration = timeline
    ? (timeline.duration_seconds || (timeline.total_frames / timeline.fps))
    : 0;

  // Reset zoom when video or duration changes
  useEffect(() => {
    if (duration > 0) setZoomRange([0, duration]);
  }, [videoId, duration]);

  // Zoom helpers
  const zoomIn = () => {
    setZoomRange(([zs, ze]) => {
      const mid = (zs + ze) / 2;
      const half = (ze - zs) / 4;
      return [Math.max(0, mid - half), Math.min(duration, mid + half)];
    });
  };
  const zoomOut = () => {
    setZoomRange(([zs, ze]) => {
      const mid = (zs + ze) / 2;
      const half = (ze - zs);
      return [Math.max(0, mid - half), Math.min(duration, mid + half)];
    });
  };
  const resetZoom = () => setZoomRange([0, duration]);
  const panZoom = (fraction: number) => {
    setZoomRange(([zs, ze]) => {
      const w = ze - zs;
      const shift = w * fraction;
      const ns = Math.max(0, zs + shift);
      const ne = Math.min(duration, ze + shift);
      return [ns, ne];
    });
  };

  // Wheel-to-zoom handler — uses a native listener with { passive: false } so
  // we can call preventDefault() and stop the page from scrolling when the
  // cursor is over a game-state or timeline bar.
  const handleWheelNative = useCallback((evt: WheelEvent) => {
    evt.preventDefault();
    const rect = (evt.currentTarget as HTMLElement).getBoundingClientRect();
    const ratio = (evt.clientX - rect.left) / rect.width;
    setZoomRange(([zs, ze]) => {
      const mouseTime = zs + ratio * (ze - zs);
      const factor = evt.deltaY > 0 ? 1.25 : 0.8;
      const newW = Math.min(duration, Math.max(5, (ze - zs) * factor));
      let ns = mouseTime - ratio * newW;
      let ne = mouseTime + (1 - ratio) * newW;
      if (ns < 0) { ne += -ns; ns = 0; }
      if (ne > duration) { ns -= (ne - duration); ne = duration; }
      return [Math.max(0, ns), Math.min(duration, ne)];
    });
  }, [duration]);

  // Attach the non-passive wheel listener on both bars
  useEffect(() => {
    const el1 = gameStateBarRef.current;
    const el2 = timelineBarRef.current;
    if (el1) el1.addEventListener('wheel', handleWheelNative, { passive: false });
    if (el2) el2.addEventListener('wheel', handleWheelNative, { passive: false });
    return () => {
      if (el1) el1.removeEventListener('wheel', handleWheelNative);
      if (el2) el2.removeEventListener('wheel', handleWheelNative);
    };
  }, [handleWheelNative]);

  const handleCVOverride = (flagIndex: number, override: 'confirmed' | 'dismissed' | null) => {
    if (!crossValidation) return;
    setCrossValidation({
      ...crossValidation,
      flags: crossValidation.flags.map((f, i) =>
        i === flagIndex ? { ...f, user_override: override } : f
      ),
    });
  };

  if (loading) {
    return (
      <div className="timeline-loading">
        <p>Loading timeline...</p>
      </div>
    );
  }

  if (error) {
    return (
      <div className="timeline-error">
        <p>Error loading timeline: {error}</p>
      </div>
    );
  }

  if (!timeline || timeline.events.length === 0) {
    return (
      <div className="timeline-empty">
        <p>No actions detected in the video</p>
      </div>
    );
  }

  const [zs, ze] = zoomRange;
  const isZoomed = zs > 0 || ze < duration;

  // Apply action type + confidence filters first
  const filteredEvents = timeline.events.filter(ev =>
    activeFilters.has(ev.action.toLowerCase()) &&
    Math.round(ev.confidence * 100) >= minConfidence
  );
  const filteredOutCount = timeline.events.length - filteredEvents.length;

  // Then apply zoom window
  const markerGroups = buildMarkerGroups(filteredEvents, zs, ze);

  // Group events by action type for legend
  const actionCounts = timeline.events.reduce((acc, event) => {
    acc[event.action] = (acc[event.action] || 0) + 1;
    return acc;
  }, {} as Record<string, number>);

  // Feedback summary
  const feedbackStats = timeline.events.reduce(
    (acc, ev) => {
      if (ev.feedback) {
        acc[ev.feedback.feedback_type] = (acc[ev.feedback.feedback_type] || 0) + 1;
        acc.total += 1;
      }
      return acc;
    },
    { total: 0 } as Record<string, number>,
  );

  // Compute header stats — union of play+service intervals to avoid double-counting
  // overlapping VideoMAE sliding windows (48-frame window, 32-frame stride)
  const headerStats = (() => {
    if (!segments) return null;
    const totalDur = segments.duration_seconds;

    const activeIntervals = segments.segments
      .filter(s => s.game_state === 'play' || s.game_state === 'service')
      .map(s => [s.timestamp_start, s.timestamp_end] as [number, number])
      .sort((a, b) => a[0] - b[0]);

    const merged: [number, number][] = [];
    for (const [start, end] of activeIntervals) {
      if (merged.length && start <= merged[merged.length - 1][1]) {
        merged[merged.length - 1][1] = Math.max(merged[merged.length - 1][1], end);
      } else {
        merged.push([start, end]);
      }
    }
    const activeDur = merged.reduce((sum, [s, e]) => sum + (e - s), 0);
    const activePct = totalDur > 0 ? Math.round((activeDur / totalDur) * 100) : 0;
    return { activeDur, activePct };
  })();

  // Warning counts for accordion
  const warnCount = crossValidation?.flags.filter(f => f.type === 'service_no_serve' && !f.user_override).length ?? 0;
  const orphanCount = crossValidation?.summary.serve_no_service ?? 0;
  const totalWarnings = warnCount + orphanCount;

  // Inference warnings breakdown
  const inferenceWarnings = inferenceData?.warnings ?? [];
  const inferredSpikes = inferenceWarnings.filter(w => w.type === 'inferred_spike_set_block_gap');
  const serviceWarnings = inferenceWarnings.filter(w => w.type === 'post_hoc_service_inserted' || w.type === 'speculative_service_rejected');
  const segmentMerges = inferenceWarnings.filter(w => w.type === 'short_segment_merged');
  const totalInferenceWarnings = inferenceWarnings.length;

  return (
    <div className="timeline-container">
      {/* Header with inline stats */}
      <div className="tl-panel-header">
        <span className="tl-panel-title">Game Timeline</span>
        {headerStats && (
          <span className="tl-panel-stats">
            {formatTime(headerStats.activeDur)} active &middot; {headerStats.activePct}% of game
          </span>
        )}
      </div>

      {/* Game State Segments Bar — always visible */}
      {segments && segments.segments.length > 0 && (
        <div className="game-state-bar-container">
          <div className="game-state-bar" ref={gameStateBarRef}>
            {segments.segments.map((seg, index) => {
              // Skip segments fully outside the zoom window
              if (seg.timestamp_end <= zs || seg.timestamp_start >= ze) return null;
              // Clip to zoom window
              const clippedStart = Math.max(seg.timestamp_start, zs);
              const clippedEnd = Math.min(seg.timestamp_end, ze);
              const startPct = toPercent(clippedStart, zs, ze);
              const widthPct = ((clippedEnd - clippedStart) / (ze - zs)) * 100;
              const cvFlagIdx = crossValidation?.flags.findIndex(
                (f) =>
                  f.segment_start_frame === seg.start_frame &&
                  f.segment_end_frame === seg.end_frame
              ) ?? -1;
              const cvFlag = cvFlagIdx >= 0 ? crossValidation!.flags[cvFlagIdx] : undefined;
              const isSuspicious = cvFlag?.type === 'service_no_serve';
              const isSynthetic = seg.source === 'validated_synthetic' || seg.source === 'post_hoc_serve_evidence';
              const cvOverride = cvFlag?.user_override;
              const isHighConf = (cvFlag?.confidence ?? 0) >= 0.85;
              let segClass = `game-state-segment`;
              if (seg.confidence < 0.6) segClass += ' seg--low-confidence';
              if (isSynthetic) segClass += ' seg--synthetic';
              if (isSuspicious) {
                if (cvOverride === 'confirmed') segClass += ' cv-confirmed';
                else if (cvOverride === 'dismissed') segClass += ' cv-dismissed';
                else if (isHighConf) segClass += ' cv-high-confidence';
                else segClass += ' suspicious';
              }
              if (selectedSegmentIndex === index || selectedCVFlagIndex === cvFlagIdx) segClass += ' selected';
              const titleSuffix = (isSuspicious
                ? cvOverride === 'confirmed' ? ' — Confirmed as service'
                  : cvOverride === 'dismissed' ? ' — Dismissed (not a service)'
                  : isHighConf ? ` — High confidence (${Math.round((cvFlag?.confidence ?? 0) * 100)}%) but no YOLO serve`
                  : ' — No serve detected!'
                : '') + (isSynthetic ? ' — auto-inserted service' : '');
              return (
                <div
                  key={`seg-${index}`}
                  className={segClass}
                  style={{
                    left: `${startPct}%`,
                    width: `${widthPct}%`,
                    backgroundColor: GAME_STATE_COLORS[seg.game_state] || '#888',
                    cursor: 'pointer',
                  }}
                  title={`${seg.game_state}: ${formatTime(seg.timestamp_start)} - ${formatTime(seg.timestamp_end)} (${Math.round(seg.confidence * 100)}% confidence)${titleSuffix}`}
                  onClick={() => {
                    onSeek?.(seg.timestamp_start);
                    if (isSuspicious && cvFlagIdx >= 0) {
                      setSelectedCVFlagIndex(selectedCVFlagIndex === cvFlagIdx ? null : cvFlagIdx);
                      setSelectedSegmentIndex(null);
                    } else {
                      setSelectedSegmentIndex(selectedSegmentIndex === index ? null : index);
                      setSelectedCVFlagIndex(null);
                    }
                  }}
                />
              );
            })}
          </div>
          <div className="timeline-labels">
            <span>{formatTime(zs)}</span>
            <span>{formatTime((zs + ze) / 2)}</span>
            <span>{formatTime(ze)}</span>
          </div>
        </div>
      )}

      {/* Zoom controls */}
      <div className="zoom-controls">
        <span className="zoom-label">{formatTime(zs)} – {formatTime(ze)}</span>
        <button type="button" onClick={() => panZoom(-0.25)} title="Pan left">&#9664;</button>
        <button type="button" onClick={zoomIn} title="Zoom in">+ In</button>
        <button type="button" onClick={resetZoom} title="Reset zoom" disabled={!isZoomed}>Reset</button>
        <button type="button" onClick={zoomOut} title="Zoom out">&minus; Out</button>
        <button type="button" onClick={() => panZoom(0.25)} title="Pan right">&#9654;</button>
      </div>

      {/* ─── Segments Accordion ─── */}
      {segments && segments.segments.length > 0 && (
        <div className="tl-accordion">
          <div className="tl-accordion-header" onClick={() => setSegmentsOpen(v => !v)}>
            <span>{segmentsOpen ? '\u25BE' : '\u25B8'} Segments ({segments.segments.length})</span>
            <button
              type="button"
              className="tl-add-btn"
              onClick={(e) => { e.stopPropagation(); setAddRowOpen(v => !v); if (!segmentsOpen) setSegmentsOpen(true); }}
            >
              {addRowOpen ? '\u2715 Cancel' : '+ Add'}
            </button>
          </div>
          {segmentsOpen && (
            <div className="segment-list-scroll">
              <table className="segment-list-table">
                <thead>
                  <tr>
                    <th>#</th>
                    <th>State</th>
                    <th>Start</th>
                    <th>End</th>
                    <th>Duration</th>
                    <th>Confidence</th>
                    <th>Corrected</th>
                  </tr>
                </thead>
                <tbody>
                  {segments.segments.map((seg, idx) => {
                    const dur = seg.timestamp_end - seg.timestamp_start;
                    const confPct = Math.round(seg.confidence * 100);
                    const confClass = confPct >= 80 ? 'conf-high' : confPct >= 60 ? 'conf-mid' : 'conf-low';
                    const isSelected = selectedSegmentIndex === idx;
                    return (
                      <React.Fragment key={`segfrag-${idx}`}>
                        <tr
                          className={`segment-list-row ${isSelected ? 'selected' : ''}`}
                          onClick={() => {
                            onSeek?.(seg.timestamp_start);
                            setSelectedSegmentIndex(isSelected ? null : idx);
                            setSelectedCVFlagIndex(null);
                          }}
                        >
                          <td>{idx + 1}</td>
                          <td>
                            <span className={`seg-badge seg-badge-${seg.game_state}`}>
                              {seg.game_state === 'no-play' ? 'No Play' : seg.game_state.charAt(0).toUpperCase() + seg.game_state.slice(1)}
                            </span>
                          </td>
                          <td>{formatTime(seg.timestamp_start)}</td>
                          <td>{formatTime(seg.timestamp_end)}</td>
                          <td>{formatTime(dur)}</td>
                          <td><span className={confClass}>{confPct}%</span></td>
                          <td>{seg.manually_corrected ? '\u2713' : ''}</td>
                        </tr>
                        {/* Inline add form — shown right after the selected row */}
                        {isSelected && addRowOpen && (
                          <tr key={`addrow-${idx}`} className="segment-add-row">
                            <td colSpan={7}>
                              <InlineAddSegmentForm
                                videoId={videoId}
                                prefillStart={roundTime(seg.timestamp_end)}
                                onAdded={() => { setAddRowOpen(false); onSegmentCorrection?.(); }}
                                onCancel={() => setAddRowOpen(false)}
                              />
                            </td>
                          </tr>
                        )}
                      </React.Fragment>
                    );
                  })}
                  {/* Ghost row — always at the bottom, opens add form for last segment */}
                  {!addRowOpen && (
                    <tr className="segment-ghost-row" onClick={() => {
                      const lastIdx = segments.segments.length - 1;
                      setSelectedSegmentIndex(lastIdx);
                      setAddRowOpen(true);
                    }}>
                      <td colSpan={7}>+ Add segment here...</td>
                    </tr>
                  )}
                </tbody>
              </table>
            </div>
          )}

          {/* Segment correction panel — shown below segments table when a row is selected */}
          {uiMode === 'advanced' && selectedSegmentIndex !== null && segments.segments[selectedSegmentIndex] && (
            <SegmentCorrectionPanel
              segment={segments.segments[selectedSegmentIndex]}
              segmentIndex={selectedSegmentIndex}
              videoId={videoId}
              onClose={() => setSelectedSegmentIndex(null)}
              onCorrected={(newState) => {
                const updated = { ...segments };
                updated.segments = [...updated.segments];
                updated.segments[selectedSegmentIndex] = {
                  ...updated.segments[selectedSegmentIndex],
                  game_state: newState as 'play' | 'no-play' | 'service',
                };
                setSegments(updated);
                setSelectedSegmentIndex(null);
                onSegmentCorrection?.();
              }}
            />
          )}
        </div>
      )}

      {/* ─── Validation Warnings Accordion (advanced mode only) ─── */}
      {uiMode === 'advanced' && crossValidation && totalWarnings > 0 && (
        <div className="tl-accordion">
          <div className="tl-accordion-header" onClick={() => setWarningsOpen(v => !v)}>
            <span>{warningsOpen ? '\u25BE' : '\u25B8'} Validation Warnings ({totalWarnings}) {'\u26A0'}</span>
          </div>
          {warningsOpen && (
            <div className="tl-accordion-body">
              {/* Cross-validation flag list */}
              {(() => {
                const suspiciousFlags = crossValidation.flags
                  .map((f, i) => ({ flag: f, index: i }))
                  .filter(({ flag }) => flag.type === 'service_no_serve' && !flag.user_override);
                const dismissedFlags = crossValidation.flags
                  .map((f, i) => ({ flag: f, index: i }))
                  .filter(({ flag }) => flag.type === 'service_no_serve' && flag.user_override === 'dismissed');
                const orphanFlags = crossValidation.flags
                  .map((f, i) => ({ flag: f, index: i }))
                  .filter(({ flag }) => flag.type === 'serve_no_service');
                const confirmedCount = crossValidation.flags.filter(
                  f => f.type === 'service_confirmed' || f.user_override === 'confirmed'
                ).length;
                if (suspiciousFlags.length === 0 && orphanFlags.length === 0 && confirmedCount === 0 && dismissedFlags.length === 0) return null;
                return (
                  <div className="cv-flags-section">
                    {confirmedCount > 0 && (
                      <div className="cv-summary-confirmed">{confirmedCount} service{confirmedCount !== 1 ? 's' : ''} confirmed ✓</div>
                    )}
                    {suspiciousFlags.length > 0 && (
                      <div className="cv-flags-group">
                        <div className="cv-flags-group-title">Suspicious — no serve detected</div>
                        {suspiciousFlags.map(({ flag, index }) => (
                          <div
                            key={index}
                            className={`cv-flag-row cv-flag-row--suspicious${selectedCVFlagIndex === index ? ' cv-flag-row--selected' : ''}`}
                            onClick={() => {
                              setSelectedCVFlagIndex(selectedCVFlagIndex === index ? null : index);
                              if (flag.timestamp_start != null) onSeek?.(flag.timestamp_start);
                            }}
                          >
                            <span className="cv-flag-seek">▶</span>
                            <span className="cv-flag-time">{formatTime(flag.timestamp_start!)} – {formatTime(flag.timestamp_end!)}</span>
                            <span className="cv-flag-conf">{Math.round(flag.confidence * 100)}%</span>
                            <span className="cv-flag-badge cv-flag-badge--suspicious">suspicious</span>
                          </div>
                        ))}
                      </div>
                    )}
                    {orphanFlags.length > 0 && (
                      <div className="cv-flags-group">
                        <div className="cv-flags-group-title">Orphan serves — no service segment</div>
                        {orphanFlags.map(({ flag, index }) => (
                          <div
                            key={index}
                            className="cv-flag-row cv-flag-row--orphan"
                            onClick={() => { if (flag.timestamp != null) onSeek?.(flag.timestamp); }}
                          >
                            <span className="cv-flag-seek">▶</span>
                            <span className="cv-flag-time">{formatTime(flag.timestamp!)}</span>
                            <span className="cv-flag-conf">{Math.round(flag.confidence * 100)}%</span>
                            <span className="cv-flag-badge cv-flag-badge--orphan">orphan</span>
                          </div>
                        ))}
                      </div>
                    )}
                    {dismissedFlags.length > 0 && (
                      <div className="cv-flags-group">
                        <div className="cv-flags-group-title cv-flags-group-title--muted">Dismissed ({dismissedFlags.length})</div>
                        {dismissedFlags.map(({ flag, index }) => (
                          <div
                            key={index}
                            className="cv-flag-row cv-flag-row--dismissed"
                            onClick={() => {
                              setSelectedCVFlagIndex(selectedCVFlagIndex === index ? null : index);
                              if (flag.timestamp_start != null) onSeek?.(flag.timestamp_start);
                            }}
                          >
                            <span className="cv-flag-seek">▶</span>
                            <span className="cv-flag-time">{formatTime(flag.timestamp_start!)} – {formatTime(flag.timestamp_end!)}</span>
                            <span className="cv-flag-conf">{Math.round(flag.confidence * 100)}%</span>
                            <span className="cv-flag-badge cv-flag-badge--dismissed">dismissed</span>
                          </div>
                        ))}
                      </div>
                    )}
                  </div>
                );
              })()}

              {/* Service override panel */}
              {selectedCVFlagIndex !== null && crossValidation?.flags[selectedCVFlagIndex] && (
                <ServiceOverridePanel
                  flag={crossValidation.flags[selectedCVFlagIndex]}
                  flagIndex={selectedCVFlagIndex}
                  videoId={videoId}
                  onClose={() => setSelectedCVFlagIndex(null)}
                  onOverride={handleCVOverride}
                  onSwitchToCorrection={() => {
                    const flag = crossValidation.flags[selectedCVFlagIndex];
                    const segIdx = segments?.segments.findIndex(
                      s => s.start_frame === flag.segment_start_frame
                    ) ?? -1;
                    setSelectedCVFlagIndex(null);
                    if (segIdx >= 0) setSelectedSegmentIndex(segIdx);
                  }}
                />
              )}
            </div>
          )}
        </div>
      )}

      {/* ─── Inference Rules Accordion (advanced mode only) ─── */}
      {uiMode === 'advanced' && totalInferenceWarnings > 0 && (
        <div className="tl-accordion">
          <div className="tl-accordion-header" onClick={() => setInferenceOpen(v => !v)}>
            <span>{inferenceOpen ? '\u25BE' : '\u25B8'} Inference Rules ({totalInferenceWarnings})</span>
          </div>
          {inferenceOpen && (
            <div className="tl-accordion-body inference-warnings-body">
              {/* Summary row */}
              <div className="inference-summary">
                {inferredSpikes.length > 0 && (
                  <span className="inference-stat inference-inferred">{inferredSpikes.length} inferred spike{inferredSpikes.length !== 1 ? 's' : ''}</span>
                )}
                {serviceWarnings.length > 0 && (
                  <span className="inference-stat inference-service">{serviceWarnings.length} service segment{serviceWarnings.length !== 1 ? 's' : ''} auto-adjusted</span>
                )}
                {segmentMerges.length > 0 && (
                  <span className="inference-stat inference-merge">{segmentMerges.length} short segment{segmentMerges.length !== 1 ? 's' : ''} merged</span>
                )}
              </div>

              {/* Inferred spikes list */}
              {inferredSpikes.length > 0 && (
                <div className="inference-group">
                  <div className="inference-group-title">Inferred Spikes (set-block gap rule)</div>
                  {inferredSpikes.map((w, i) => {
                    const fps = timeline?.fps ?? 30;
                    return (
                      <div
                        key={`is-${i}`}
                        className="inference-item clickable"
                        onClick={() => w.timestamp != null && onSeek?.(w.timestamp)}
                      >
                        <span className="inference-item-time">{formatTime(w.timestamp ?? 0)}</span>
                        <span className="inference-item-desc">
                          spike inferred · {Math.round((w.confidence ?? 0) * 100)}% conf
                          {w.ball_visible_in_window ? ' · ball visible' : ''}
                        </span>
                        <span className="inference-item-detail">
                          set@{formatTime((w.set_frame ?? 0) / fps)} → block@{formatTime((w.block_frame ?? 0) / fps)}
                        </span>
                      </div>
                    );
                  })}
                </div>
              )}

              {/* Service adjustments list */}
              {serviceWarnings.length > 0 && (
                <div className="inference-group">
                  <div className="inference-group-title">Service Segment Adjustments</div>
                  {serviceWarnings.map((w, i) => (
                    <div
                      key={`sw-${i}`}
                      className="inference-item clickable"
                      onClick={() => {
                        const t = w.timestamp ?? w.timestamp_start;
                        if (t != null) onSeek?.(t);
                      }}
                    >
                      <span className="inference-item-time">
                        {w.timestamp_start != null ? formatTime(w.timestamp_start) : w.timestamp != null ? formatTime(w.timestamp) : '\u2014'}
                      </span>
                      <span className="inference-item-desc">
                        {w.type === 'post_hoc_service_inserted' ? 'service inserted from orphan serve' : 'speculative service rejected (no YOLO serve)'}
                      </span>
                    </div>
                  ))}
                </div>
              )}

              {/* Segment merges list */}
              {segmentMerges.length > 0 && (
                <div className="inference-group">
                  <div className="inference-group-title">Short Segments Merged</div>
                  {segmentMerges.map((w, i) => (
                    <div
                      key={`sm-${i}`}
                      className="inference-item clickable"
                      onClick={() => w.timestamp_start != null && onSeek?.(w.timestamp_start)}
                    >
                      <span className="inference-item-time">{formatTime(w.timestamp_start ?? 0)}</span>
                      <span className="inference-item-desc">
                        {w.original_state} ({(w.duration_s ?? 0).toFixed(1)}s) → merged into {w.merged_into_state}
                      </span>
                    </div>
                  ))}
                </div>
              )}
            </div>
          )}
        </div>
      )}

      {/* Efficiency stats (advanced mode) */}
      {uiMode === 'advanced' && segments && (
        <div className="efficiency-stats">
          <span className="stat-item">
            <strong>Play frames:</strong> {segments.play_frames?.toLocaleString() || 0}
          </span>
          <span className="stat-item">
            <strong>Skipped:</strong> {segments.skipped_frames?.toLocaleString() || 0}
          </span>
          <span className="stat-item">
            <strong>Efficiency:</strong>{' '}
            {segments.total_frames > 0
              ? Math.round((1 - (segments.skipped_frames || 0) / segments.total_frames) * 100)
              : 0}% analyzed
          </span>
        </div>
      )}

      {/* ─── Actions Accordion ─── */}
      <div className="tl-accordion">
        <div className="tl-accordion-header" onClick={() => setActionsOpen(v => !v)}>
          <span>{actionsOpen ? '\u25BE' : '\u25B8'} Actions ({timeline.events.length})</span>
        </div>
        {actionsOpen && (
          <div className="tl-accordion-body">
            {/* Feedback progress bar */}
            {uiMode === 'advanced' && feedbackStats.total > 0 && (
              <div className="feedback-progress">
                <span className="feedback-progress-label">
                  Reviewed: {feedbackStats.total}/{timeline.events.length}
                </span>
                {feedbackStats.confirm && (
                  <span className="feedback-stat fb-stat-confirm">
                    {feedbackStats.confirm} confirmed
                  </span>
                )}
                {feedbackStats.reject && (
                  <span className="feedback-stat fb-stat-reject">
                    {feedbackStats.reject} rejected
                  </span>
                )}
                {feedbackStats.relabel && (
                  <span className="feedback-stat fb-stat-relabel">
                    {feedbackStats.relabel} relabeled
                  </span>
                )}
              </div>
            )}

            {/* Action Legend + Filter Toggles */}
            <div className="timeline-legend">
              <span className="legend-title">Actions:</span>
              {Object.entries(actionCounts).map(([action, count]) => {
                const key = action.toLowerCase();
                if (uiMode === 'simple') {
                  return (
                    <div key={action} className="legend-item">
                      <span className="legend-icon" style={{ background: ACTION_COLORS[key as ActionKey], borderRadius: 4, padding: '2px 3px', display: 'inline-flex', alignItems: 'center' }}>
                        <ActionIcon action={key} size={13} color="white" />
                      </span>
                      <span className="legend-label">{action} ({count})</span>
                    </div>
                  );
                }
                const isActive = activeFilters.has(key);
                return (
                  <div
                    key={action}
                    className={`legend-item filter-toggle ${isActive ? 'active' : 'inactive'}`}
                    title={isActive ? `Click to hide ${action}` : `Click to show ${action}`}
                    onClick={() => {
                      setActiveFilters(prev => {
                        const next = new Set(prev);
                        if (next.has(key)) next.delete(key);
                        else next.add(key);
                        return next;
                      });
                    }}
                  >
                    <span className="legend-icon" style={{ background: ACTION_COLORS[key as ActionKey], borderRadius: 4, padding: '2px 3px', display: 'inline-flex', alignItems: 'center' }}>
                      <ActionIcon action={key} size={13} color="white" />
                    </span>
                    <span className="legend-label">{action} ({count})</span>
                  </div>
                );
              })}
              {uiMode === 'advanced' && filteredOutCount > 0 && (
                <button
                  type="button"
                  className="filter-reset-btn"
                  onClick={() => { setActiveFilters(new Set(ACTION_CLASSES)); setMinConfidence(0); }}
                >
                  Reset filters
                </button>
              )}
            </div>

            {/* Confidence filter */}
            {uiMode === 'advanced' && (
              <div className="confidence-filter">
                <span>Min confidence:</span>
                <input
                  type="range"
                  min={0}
                  max={95}
                  step={5}
                  value={minConfidence}
                  aria-label="Minimum confidence threshold"
                  onChange={(e) => setMinConfidence(Number(e.target.value))}
                />
                <span className="filter-value">{minConfidence}%</span>
                {minConfidence > 0 && (
                  <button type="button" className="filter-reset-btn" onClick={() => setMinConfidence(0)}>&times;</button>
                )}
              </div>
            )}

            {/* Timeline bar with action markers and density clustering */}
            <div className="timeline-bar-container">
              <div className="timeline-bar" ref={timelineBarRef}>
                {markerGroups.map((group, gi) => {
                  const position = toPercent(group.timestamp, zs, ze);
                  if (group.isCluster) {
                    const actions = group.events.map(e => e.action).join(', ');
                    return (
                      <div
                        key={`cluster-${gi}`}
                        className="cluster-marker"
                        style={{ '--cluster-pos': `${position}%` } as React.CSSProperties}
                        title={`${group.events.length} events: ${actions}`}
                        onClick={() => onSeek?.(group.timestamp)}
                      >
                        <span className="cluster-count">{group.events.length}</span>
                      </div>
                    );
                  }
                  const event = group.events[0];
                  const fb = event.feedback;
                  return (
                    <div
                      key={`${event.frame}-${gi}`}
                      className={`timeline-marker action-color-${event.action.toLowerCase()} ${event.snapshot_url ? 'has-snapshot' : ''} ${fb ? `fb-${fb.feedback_type}` : ''}`}
                      style={{ left: `${position}%` }}
                      title={`${event.action} at ${formatTime(event.timestamp)} (${Math.round(event.confidence * 100)}%)${fb ? ` [${fb.feedback_type}]` : ''}`}
                      onClick={() => onSeek?.(event.timestamp)}
                    />
                  );
                })}
                {/* Inferred event ghost markers */}
                {inferenceData?.warnings
                  .filter(w => w.type === 'inferred_spike_set_block_gap' && w.timestamp != null && w.timestamp >= zs && w.timestamp <= ze)
                  .map((w, i) => {
                    const pos = toPercent(w.timestamp!, zs, ze);
                    return (
                      <div
                        key={`inferred-${i}`}
                        className="timeline-marker timeline-marker--inferred"
                        style={{ left: `${pos}%` }}
                        title={`Inferred spike at ${formatTime(w.timestamp!)} (${Math.round((w.confidence ?? 0) * 100)}% confidence, set→block gap rule${w.ball_visible_in_window ? ', ball visible' : ''})`}
                        onClick={() => onSeek?.(w.timestamp!)}
                      />
                    );
                  })
                }
              </div>
              <div className="timeline-labels">
                <span>{formatTime(zs)}</span>
                <span>{formatTime((zs + ze) / 2)}</span>
                <span>{formatTime(ze)}</span>
              </div>
            </div>

          </div>
        )}
      </div>
    </div>
  );
}
