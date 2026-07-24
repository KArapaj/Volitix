/**
 * RallyEventTable — unified rally + event view.
 * Matrix layout: columns = rallies (with start time + duration), rows = action positions.
 * Each cell is a clickable action icon; click seeks the video and opens a feedback modal
 * for real detections. Inferred events have a distinct dashed styling and only seek.
 */
import { useState, useMemo } from 'react';
import { useQuery, useQueryClient } from '@tanstack/react-query';
import {
  getRallies,
  getActionTimeline,
  getActionStats,
  submitFeedback,
  deleteFeedback,
} from '../services/api';
import type { DetectionFeedback } from '../services/api';
import { ActionIcon } from './ActionIcon';
import { useActionColors } from '../hooks/useActionColors';
import type { ActionKey } from '../hooks/useActionColors';

const API_HOST = 'http://localhost:8000';
const ACTION_CLASSES = ['spike', 'block', 'set', 'receive', 'serve'];

function formatTime(secs: number): string {
  const m = Math.floor(secs / 60);
  const s = Math.floor(secs % 60);
  return `${m}:${s.toString().padStart(2, '0')}`;
}

interface RallyCell {
  frame: number;
  timestamp: number;
  action: string;
  confidence: number;
  snapshot_url: string | null;
  feedback: DetectionFeedback | null;
  team: string | null;
  isInferred: boolean;
}

interface RallyColumn {
  rallyIndex: number;
  timestampStart: number;
  durationSeconds: number;
  winner: string | null;
  cells: RallyCell[];
}

interface SelectedCell {
  cell: RallyCell;
  colIdx: number;
}

interface Props {
  videoId: number;
  onSeek: (timestamp: number) => void;
  onFeedbackChange?: () => void;
}

export function RallyEventTable({ videoId, onSeek, onFeedbackChange }: Props) {
  const [expanded, setExpanded] = useState(true);
  const [selectedCell, setSelectedCell] = useState<SelectedCell | null>(null);
  const [relabelTarget, setRelabelTarget] = useState<number | null>(null);
  const queryClient = useQueryClient();
  const { colors: ACTION_COLORS } = useActionColors();

  const { data: ralliesData, isLoading } = useQuery({
    queryKey: ['rallies', videoId],
    queryFn: () => getRallies(videoId),
  });

  const { data: timelineData } = useQuery({
    queryKey: ['action-timeline', videoId],
    queryFn: () => getActionTimeline(videoId),
  });

  const { data: statsData } = useQuery({
    queryKey: ['action-stats', videoId],
    queryFn: () => getActionStats(videoId),
  });

  // Build matrix columns: for each rally, merge real + inferred events sorted by timestamp
  const columns = useMemo<RallyColumn[]>(() => {
    if (!ralliesData || !timelineData) return [];
    return ralliesData.rallies.map(rally => {
      const real: RallyCell[] = timelineData.events
        .filter(ev => ev.timestamp >= rally.timestamp_start && ev.timestamp <= rally.timestamp_end)
        .map(ev => ({
          frame: ev.frame,
          timestamp: ev.timestamp,
          action: ev.action.toLowerCase(),
          confidence: ev.confidence,
          snapshot_url: ev.snapshot_url,
          feedback: ev.feedback,
          team: ev.team,
          isInferred: false,
        }));

      const inferred: RallyCell[] = (rally.inferred_events ?? []).map(ie => ({
        frame: ie.frame ?? -1,
        timestamp: ie.timestamp ?? rally.timestamp_start,
        action: (ie.class_name ?? 'spike').toLowerCase(),
        confidence: ie.confidence ?? 0,
        snapshot_url: null,
        feedback: null,
        team: null,
        isInferred: true,
      }));

      const cells = [...real, ...inferred].sort((a, b) => a.timestamp - b.timestamp);

      return {
        rallyIndex: rally.rally_index,
        timestampStart: rally.timestamp_start,
        durationSeconds: rally.duration_seconds,
        winner: rally.winner,
        cells,
      };
    });
  }, [ralliesData, timelineData]);

  const maxRows = columns.reduce((m, c) => Math.max(m, c.cells.length), 0);
  const totalRallies = ralliesData?.total_rallies ?? 0;

  const avgDuration = totalRallies > 0
    ? ralliesData!.rallies.reduce((s, r) => s + r.duration_seconds, 0) / totalRallies
    : 0;
  const avgActions = totalRallies > 0
    ? ralliesData!.rallies.reduce((s, r) => s + r.action_count, 0) / totalRallies
    : 0;

  const serveRatio = totalRallies > 0 && statsData
    ? statsData.serves / totalRallies
    : null;

  const ralliesWithoutServe = columns.filter(
    c => c.cells.length > 0 && c.cells[0].action !== 'serve'
  ).length;

  // Feedback handlers
  const handleFeedback = async (
    cell: RallyCell,
    feedbackType: 'confirm' | 'reject' | 'relabel',
    correctedAction?: string,
  ) => {
    try {
      const result = await submitFeedback(videoId, {
        frame: cell.frame,
        original_action: cell.action,
        feedback_type: feedbackType,
        corrected_action: correctedAction,
        confidence: cell.confidence,
      });
      setSelectedCell(prev => prev ? { ...prev, cell: { ...prev.cell, feedback: result } } : null);
      setRelabelTarget(null);
      queryClient.invalidateQueries({ queryKey: ['action-timeline', videoId] });
      queryClient.invalidateQueries({ queryKey: ['rallies', videoId] });
      onFeedbackChange?.();
    } catch (err) {
      console.error('Feedback failed:', err);
    }
  };

  const handleUndoFeedback = async (cell: RallyCell) => {
    if (!cell.feedback) return;
    try {
      await deleteFeedback(videoId, cell.feedback.id);
      setSelectedCell(prev => prev ? { ...prev, cell: { ...prev.cell, feedback: null } } : null);
      queryClient.invalidateQueries({ queryKey: ['action-timeline', videoId] });
      queryClient.invalidateQueries({ queryKey: ['rallies', videoId] });
      onFeedbackChange?.();
    } catch (err) {
      console.error('Undo feedback failed:', err);
    }
  };

  const handleCellClick = (cell: RallyCell, colIdx: number) => {
    onSeek(cell.timestamp);
    if (!cell.isInferred) {
      setSelectedCell({ cell, colIdx });
    }
  };

  const closeModal = () => {
    setSelectedCell(null);
    setRelabelTarget(null);
  };

  const serveRatioClass =
    serveRatio === null ? ''
    : serveRatio < 0.6 ? ' ri-kpi-card--warn'
    : serveRatio < 0.8 ? ' ri-kpi-card--caution'
    : '';

  return (
    <div className="ret-container">
      <button
        type="button"
        className={`da-header ${expanded ? 'da-header--expanded' : 'da-header--collapsed'}`}
        onClick={() => setExpanded(e => !e)}
        aria-expanded={expanded}
      >
        <span className="da-header-title">Rally Events</span>
        {ralliesData && !expanded && (
          <span className="ri-header-summary">{totalRallies} rallies</span>
        )}
        <span className="da-chevron">{expanded ? '▲' : '▼'}</span>
      </button>

      {expanded && (
        <div className="da-body ret-body">
          {isLoading && <p className="ri-loading">Loading rallies…</p>}

          {ralliesData && totalRallies === 0 && (
            <p className="ri-empty">No rallies detected.</p>
          )}

          {ralliesData && totalRallies > 0 && (
            <>
              {/* KPI row */}
              <div className="ri-kpi-row">
                <div className="ri-kpi-card">
                  <span className="ri-kpi-value">{totalRallies}</span>
                  <span className="ri-kpi-label">Rallies</span>
                </div>
                <div className="ri-kpi-card">
                  <span className="ri-kpi-value">{avgDuration.toFixed(1)}s</span>
                  <span className="ri-kpi-label">Avg Duration</span>
                </div>
                <div className="ri-kpi-card">
                  <span className="ri-kpi-value">{avgActions.toFixed(1)}</span>
                  <span className="ri-kpi-label">Avg Actions</span>
                </div>
                {serveRatio !== null && (
                  <div className={`ri-kpi-card${serveRatioClass}`}>
                    <span className="ri-kpi-value">{Math.round(serveRatio * 100)}%</span>
                    <span className="ri-kpi-label">Serve Coverage</span>
                  </div>
                )}
              </div>

              {/* Suspicious flags */}
              {serveRatio !== null && serveRatio < 0.7 && (
                <div className="ret-flag">
                  ⚠ Only {statsData?.serves} serves detected for {totalRallies} rallies — serve detection may be incomplete
                </div>
              )}
              {ralliesWithoutServe > 0 && (
                <div className="ret-flag ret-flag--minor">
                  {ralliesWithoutServe} {ralliesWithoutServe === 1 ? 'rally starts' : 'rallies start'} without a detected serve
                </div>
              )}

              {/* Legend */}
              <div className="ri-legend">
                {(['serve', 'spike', 'block', 'set', 'receive'] as const).map(a => (
                  <span key={a} className="ri-legend-item">
                    <span className="ri-chip" style={{ background: ACTION_COLORS[a] ?? '#64748b' }}>
                      <ActionIcon action={a} size={11} color="white" />
                    </span>
                    <span className="ri-legend-label">{a}</span>
                  </span>
                ))}
                <span className="ri-legend-item">
                  <span className="ri-chip ret-chip--inferred" style={{ background: 'rgba(139,92,246,0.35)' }}>
                    <ActionIcon action="spike" size={11} color="white" />
                  </span>
                  <span className="ri-legend-label">inferred</span>
                </span>
              </div>

              {/* Matrix */}
              <div className="ret-scroll">
                <table className="ret-table">
                  <thead>
                    <tr>
                      <th className="ret-th ret-th--pos">#</th>
                      {columns.map((col) => (
                        <th key={col.rallyIndex} className="ret-th ret-th--rally">
                          <div
                            className="ret-rally-header"
                            onClick={() => onSeek(col.timestampStart)}
                            title={`Jump to Rally ${col.rallyIndex + 1}`}
                          >
                            <span className="ret-rally-num">R{col.rallyIndex + 1}</span>
                            <span className="ret-rally-time">{formatTime(col.timestampStart)}</span>
                            <span className="ret-rally-dur">{col.durationSeconds.toFixed(1)}s</span>
                          </div>
                        </th>
                      ))}
                    </tr>
                  </thead>
                  <tbody>
                    {Array.from({ length: maxRows }, (_, rowIdx) => (
                      <tr key={rowIdx} className="ret-row">
                        <td className="ret-td ret-td--pos">{rowIdx + 1}</td>
                        {columns.map((col) => {
                          const cell = col.cells[rowIdx];
                          if (!cell) {
                            return <td key={col.rallyIndex} className="ret-td ret-td--empty" />;
                          }
                          const color = ACTION_COLORS[cell.action as ActionKey] ?? '#64748b';
                          const fbType = cell.feedback?.feedback_type;
                          return (
                            <td
                              key={col.rallyIndex}
                              className={[
                                'ret-td',
                                'ret-td--cell',
                                cell.isInferred ? 'ret-td--inferred' : '',
                                fbType ? `ret-td--fb-${fbType}` : '',
                              ].filter(Boolean).join(' ')}
                              onClick={() => handleCellClick(cell, col.rallyIndex)}
                              title={`${cell.isInferred ? '[Inferred] ' : ''}${cell.action} at ${formatTime(cell.timestamp)}${cell.confidence > 0 ? ` — ${Math.round(cell.confidence * 100)}%` : ''}`}
                            >
                              {cell.isInferred ? (
                                <span className="ret-cell-icon ret-cell-icon--inferred" style={{ background: 'rgba(139,92,246,0.35)' }}>
                                  <ActionIcon action={cell.action} size={14} color="white" />
                                </span>
                              ) : (
                                <span className="ret-cell-icon" style={{ background: color }}>
                                  <ActionIcon action={cell.action} size={14} color="white" />
                                </span>
                              )}
                            </td>
                          );
                        })}
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            </>
          )}
        </div>
      )}

      {/* Feedback Modal */}
      {selectedCell && (
        <div className="snapshot-overlay" onClick={closeModal}>
          <div className="snapshot-modal" onClick={e => e.stopPropagation()}>
            <div className="snapshot-header">
              <h4>
                <span style={{ color: ACTION_COLORS[selectedCell.cell.action as ActionKey], marginRight: '0.4rem' }}>
                  <ActionIcon action={selectedCell.cell.action} size={14} />
                </span>
                {selectedCell.cell.action} at {formatTime(selectedCell.cell.timestamp)}
              </h4>
              <button type="button" className="snapshot-close scp-close" onClick={closeModal}>&times;</button>
            </div>

            {selectedCell.cell.snapshot_url && (
              <div className="snapshot-image-container">
                <img
                  src={`${API_HOST}${selectedCell.cell.snapshot_url}`}
                  alt={`${selectedCell.cell.action} at ${formatTime(selectedCell.cell.timestamp)}`}
                  className="snapshot-image"
                />
              </div>
            )}

            <div className="snapshot-details">
              {selectedCell.cell.confidence > 0 && (
                <span>Confidence: {Math.round(selectedCell.cell.confidence * 100)}%</span>
              )}
              {selectedCell.cell.team && selectedCell.cell.team !== 'ambiguous' && (
                <span>Team: {selectedCell.cell.team}</span>
              )}
              {!selectedCell.cell.snapshot_url && (
                <span className="ret-no-frame">No frame snapshot available for this detection</span>
              )}
            </div>

            <div className="snapshot-feedback">
              {selectedCell.cell.feedback ? (
                <div className="feedback-status">
                  <span className={`feedback-badge feedback-${selectedCell.cell.feedback.feedback_type}`}>
                    {selectedCell.cell.feedback.feedback_type === 'confirm' && 'Confirmed'}
                    {selectedCell.cell.feedback.feedback_type === 'reject' && 'Rejected'}
                    {selectedCell.cell.feedback.feedback_type === 'relabel' && `Relabeled: ${selectedCell.cell.feedback.corrected_action}`}
                  </span>
                  <button
                    type="button"
                    className="feedback-undo"
                    onClick={() => handleUndoFeedback(selectedCell.cell)}
                  >
                    Undo
                  </button>
                </div>
              ) : relabelTarget === selectedCell.cell.frame ? (
                <div className="relabel-options">
                  <span className="relabel-prompt">Relabel as:</span>
                  {ACTION_CLASSES
                    .filter(a => a !== selectedCell.cell.action)
                    .map(a => (
                      <button
                        key={a}
                        type="button"
                        className="relabel-btn"
                        onClick={() => handleFeedback(selectedCell.cell, 'relabel', a)}
                      >
                        {a}
                      </button>
                    ))}
                  <button
                    type="button"
                    className="relabel-cancel"
                    onClick={() => setRelabelTarget(null)}
                  >
                    Cancel
                  </button>
                </div>
              ) : (
                <div className="feedback-controls" onClick={e => e.stopPropagation()}>
                  <span className="feedback-label">Is this detection correct?</span>
                  <button
                    type="button"
                    className="fb-btn fb-confirm"
                    onClick={() => handleFeedback(selectedCell.cell, 'confirm')}
                  >
                    Correct
                  </button>
                  <button
                    type="button"
                    className="fb-btn fb-reject"
                    onClick={() => handleFeedback(selectedCell.cell, 'reject')}
                  >
                    Wrong
                  </button>
                  <button
                    type="button"
                    className="fb-btn fb-relabel"
                    onClick={() => setRelabelTarget(selectedCell.cell.frame)}
                  >
                    Relabel
                  </button>
                </div>
              )}
            </div>
          </div>
        </div>
      )}
    </div>
  );
}