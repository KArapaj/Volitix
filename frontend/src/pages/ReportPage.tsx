/**
 * Full-page analytics report with charts, histograms, and tables.
 * Opens at /report/:videoId (new tab from ActionStatsTable "Full Report" button).
 */
import { useState, useMemo } from 'react';
import { useParams, useNavigate } from 'react-router-dom';
import { useQuery } from '@tanstack/react-query';
import {
  PieChart, Pie, Cell, Tooltip, Legend, ResponsiveContainer,
  BarChart, Bar, XAxis, YAxis, CartesianGrid,
} from 'recharts';
import { pdf } from '@react-pdf/renderer';
import {
  getActionStats, getActionTimeline, getGameSegments,
  getCrossValidation, getInferenceWarnings,
  getVideo, getRallies,
} from '../services/api';
import type {
  ActionStats, TimelineData, GameSegmentsData,
  CrossValidationData, Video, RalliesData, InferenceWarning, InferenceWarningsData,
} from '../services/api';
import { CoachReportPDF } from '../components/CoachReportPDF';
import { useActionColors } from '../hooks/useActionColors';
import './ReportPage.css';

function formatTime(secs: number): string {
  const m = Math.floor(secs / 60);
  const s = Math.floor(secs % 60);
  return `${m}:${s.toString().padStart(2, '0')}`;
}

/** CustomTooltip for recharts */
function ChartTooltip({ active, payload, label }: { active?: boolean; payload?: { name: string; value: number; fill?: string }[]; label?: string }) {
  if (!active || !payload?.length) return null;
  return (
    <div className="chart-tooltip">
      {label && <p className="chart-tooltip-label">{label}</p>}
      {payload.map((p) => (
        <p key={p.name} className="chart-tooltip-row" style={{ color: p.fill || '#334155' }}>
          {p.name}: <strong>{p.value}</strong>
        </p>
      ))}
    </div>
  );
}

type SortKey = 'timestamp' | 'action' | 'confidence' | 'team';

export function ReportPage() {
  const navigate = useNavigate();
  const { videoId: videoIdStr } = useParams<{ videoId: string }>();
  const videoId = Number(videoIdStr);
  const enabled = !!videoId;
  const { colors: ACTION_COLORS } = useActionColors();

  // Fetch all report data via TanStack Query — cached and deduped across components
  const { data: video = null } = useQuery<Video | null>({
    queryKey: ['video', videoId], queryFn: () => getVideo(videoId).catch(() => null), enabled,
  });
  const { data: stats = null, isLoading: statsLoading, error: statsError } = useQuery<ActionStats | null>({
    queryKey: ['action-stats', videoId], queryFn: () => getActionStats(videoId), enabled,
  });
  const { data: timeline = null } = useQuery<TimelineData | null>({
    queryKey: ['action-timeline', videoId], queryFn: () => getActionTimeline(videoId).catch(() => null), enabled,
  });
  const { data: segments = null } = useQuery<GameSegmentsData | null>({
    queryKey: ['game-segments', videoId], queryFn: () => getGameSegments(videoId).catch(() => null), enabled,
  });
  const { data: crossVal = null } = useQuery<CrossValidationData | null>({
    queryKey: ['cross-validation', videoId], queryFn: () => getCrossValidation(videoId).catch(() => null), enabled,
  });
  const { data: rallies = null } = useQuery<RalliesData | null>({
    queryKey: ['rallies', videoId], queryFn: () => getRallies(videoId).catch(() => null), enabled,
  });

  const loading = statsLoading;
  const error = statsError ? (statsError instanceof Error ? statsError.message : 'Failed to load report data') : null;

  const [reportMode, setReportMode] = useState<'simple' | 'advanced'>('simple');
  const [sortKey, setSortKey] = useState<SortKey>('timestamp');
  const [sortAsc, setSortAsc] = useState(true);
  const [zoneFilter, setZoneFilter] = useState<'all' | 'spike' | 'block'>('all');
  const [rallySort, setRallySort] = useState<'index' | 'duration' | 'count'>('index');
  const [rallySortAsc, setRallySortAsc] = useState(true);

  // ── Derived data ─────────────────────────────────────────

  /** Pie chart: action distribution */
  const pieData = useMemo(() => {
    if (!stats) return [];
    return [
      { name: 'Attacks', value: stats.spikes, color: ACTION_COLORS.spike },
      { name: 'Blocks', value: stats.blocks, color: ACTION_COLORS.block },
      { name: 'Sets', value: stats.sets, color: ACTION_COLORS.set },
      { name: 'Receives', value: stats.receives, color: ACTION_COLORS.receive },
      { name: 'Serves', value: stats.serves, color: ACTION_COLORS.serve },
    ].filter(d => d.value > 0);
  }, [stats, ACTION_COLORS]);

  /** Histogram: actions per minute */
  const histogramData = useMemo(() => {
    if (!timeline || !timeline.events.length) return [];
    const duration = timeline.duration_seconds || (timeline.total_frames / timeline.fps);
    const buckets = Math.max(1, Math.ceil(duration / 60));
    const bins: Record<string, Record<string, number>> = {};
    for (let i = 0; i < buckets; i++) {
      bins[i] = { spike: 0, block: 0, set: 0, receive: 0, serve: 0 };
    }
    for (const ev of timeline.events) {
      const b = Math.min(Math.floor(ev.timestamp / 60), buckets - 1);
      const key = ev.action.toLowerCase();
      if (key in bins[b]) bins[b][key]++;
    }
    return Object.entries(bins).map(([i, counts]) => ({
      minute: `${i}:00`,
      ...counts,
    }));
  }, [timeline]);

  /** Service analysis pie */
  const servicePieData = useMemo(() => {
    if (!crossVal) return [];
    // Apply user overrides to effective counts
    const effectiveConfirmed = crossVal.flags.filter(
      f => f.type === 'service_confirmed' || f.user_override === 'confirmed'
    ).length;
    const effectiveSuspicious = crossVal.flags.filter(
      f => f.type === 'service_no_serve' && !f.user_override
    ).length;
    const orphans = crossVal.summary.serve_no_service;
    const dismissed = crossVal.flags.filter(f => f.user_override === 'dismissed').length;
    return [
      { name: 'Confirmed', value: effectiveConfirmed, color: '#22c55e' },
      { name: 'Suspicious', value: effectiveSuspicious, color: '#f59e0b' },
      { name: 'Orphan serves', value: orphans, color: '#ef4444' },
      { name: 'Dismissed', value: dismissed, color: '#94a3b8' },
    ].filter(d => d.value > 0);
  }, [crossVal]);

  /** Feedback summary */
  const feedbackSummary = useMemo(() => {
    if (!timeline) return { confirmed: 0, rejected: 0, relabeled: 0, total: 0 };
    let confirmed = 0, rejected = 0, relabeled = 0;
    for (const ev of timeline.events) {
      if (ev.feedback?.feedback_type === 'confirm') confirmed++;
      else if (ev.feedback?.feedback_type === 'reject') rejected++;
      else if (ev.feedback?.feedback_type === 'relabel') relabeled++;
    }
    return { confirmed, rejected, relabeled, total: confirmed + rejected + relabeled };
  }, [timeline]);

  /** Sorted rally table */
  const sortedRallies = useMemo(() => {
    if (!rallies?.rallies) return [];
    const r = [...rallies.rallies];
    r.sort((a, b) => {
      let cmp = 0;
      if (rallySort === 'index') cmp = a.rally_index - b.rally_index;
      else if (rallySort === 'duration') cmp = a.duration_seconds - b.duration_seconds;
      else if (rallySort === 'count') cmp = a.action_count - b.action_count;
      return rallySortAsc ? cmp : -cmp;
    });
    return r;
  }, [rallies, rallySort, rallySortAsc]);

  /** Zone counts from timeline events filtered by action type */
  const zoneCounts = useMemo(() => {
    if (!timeline?.events) return null;
    const zones: Record<string, number> = { fl: 0, fc: 0, fr: 0, bl: 0, bc: 0, br: 0 };
    let hasAny = false;
    for (const ev of timeline.events) {
      if (ev.court_x == null || ev.court_y == null) continue;
      if (zoneFilter !== 'all' && ev.action.toLowerCase() !== zoneFilter) continue;
      const col = ev.court_x < 0.33 ? 'l' : ev.court_x < 0.66 ? 'c' : 'r';
      const row = ev.court_y < 0.5 ? 'f' : 'b';
      zones[`${row}${col}`]++;
      hasAny = true;
    }
    return hasAny ? zones : null;
  }, [timeline, zoneFilter]);

  const hasCourtData = useMemo(
    () => !!timeline?.events.some(e => e.court_x != null),
    [timeline],
  );

  const avgDuration = (rallies?.rallies?.length ?? 0) > 0
    ? (rallies!.rallies.reduce((s, r) => s + r.duration_seconds, 0) / rallies!.rallies.length).toFixed(1)
    : null;
  const avgActions = (rallies?.rallies?.length ?? 0) > 0
    ? (rallies!.rallies.reduce((s, r) => s + r.action_count, 0) / rallies!.rallies.length).toFixed(1)
    : null;

  /** Sorted event table */
  const sortedEvents = useMemo(() => {
    if (!timeline) return [];
    const evts = [...timeline.events];
    evts.sort((a, b) => {
      let cmp = 0;
      if (sortKey === 'timestamp') cmp = a.timestamp - b.timestamp;
      else if (sortKey === 'action') cmp = a.action.localeCompare(b.action);
      else if (sortKey === 'confidence') cmp = a.confidence - b.confidence;
      else if (sortKey === 'team') cmp = (a.team || '').localeCompare(b.team || '');
      return sortAsc ? cmp : -cmp;
    });
    return evts;
  }, [timeline, sortKey, sortAsc]);

  const handleSort = (key: SortKey) => {
    if (sortKey === key) setSortAsc(a => !a);
    else { setSortKey(key); setSortAsc(true); }
  };

  const sortIndicator = (key: SortKey) => sortKey === key ? (sortAsc ? ' ▲' : ' ▼') : '';

  const handleRallySort = (key: 'index' | 'duration' | 'count') => {
    if (rallySort === key) setRallySortAsc(a => !a);
    else { setRallySort(key); setRallySortAsc(true); }
  };

  const rallySortIndicator = (key: 'index' | 'duration' | 'count') =>
    rallySort === key ? (rallySortAsc ? ' ▲' : ' ▼') : '';

  const handlePdfExport = async () => {
    try {
      // Fetched on demand — only the PDF needs the inferred-event counts
      let inferenceData: InferenceWarningsData | null = null;
      try {
        inferenceData = await getInferenceWarnings(videoId);
      } catch {
        inferenceData = null;
      }
      const blob = await pdf(
        <CoachReportPDF
          video={video}
          stats={stats}
          rallies={rallies}
          timeline={timeline}
          inferenceData={inferenceData}
        />
      ).toBlob();
      const url = window.URL.createObjectURL(blob);
      const a = document.createElement('a');
      a.href = url;
      a.download = `match_report_${videoId}.pdf`;
      document.body.appendChild(a);
      a.click();
      window.URL.revokeObjectURL(url);
      document.body.removeChild(a);
    } catch (e) {
      console.error('PDF export failed:', e);
    }
  };

  // ── Render ───────────────────────────────────────────────

  if (loading) {
    return (
      <div className="report-page">
        <div className="report-loading">
          <div className="report-spinner" />
          <p>Loading report…</p>
        </div>
      </div>
    );
  }

  if (error) {
    return (
      <div className="report-page">
        <div className="report-error">
          <p>Failed to load report: {error}</p>
        </div>
      </div>
    );
  }

  const duration = segments?.duration_seconds ?? timeline?.duration_seconds ?? 0;
  const playTime = segments?.segment_statistics?.['play']?.total_duration_seconds ?? 0;
  const serviceCount = segments?.segment_statistics?.['service']?.count ?? 0;

  return (
    <div className="report-page">
      {/* ── Top Nav ── */}
      <div className="report-topnav">
        <div className="report-topnav-left">
          <button type="button" className="nav-logo-btn" onClick={() => navigate('/')}>
            <img src="/logo.png" alt="VOLITIX" className="report-nav-icon" />
          </button>
          <span className="report-nav-wordmark">VOLITIX</span>
        </div>
        <button type="button" className="report-back-btn" onClick={() => window.history.back()}>
          ← Back
        </button>
      </div>

      {/* ── Header ── */}
      <div className="report-header">
        <div>
          <h1 className="report-title">Match Analytics Report</h1>
          <div className="report-meta">
            {video && <span>{video.filename}</span>}
            {duration > 0 && <span>Duration: {formatTime(duration)}</span>}
          </div>
        </div>
        <div className="report-header-actions">
          <button
            type="button"
            className={`rpt-btn rpt-btn-secondary${reportMode === 'advanced' ? ' rpt-btn-active' : ''}`}
            onClick={() => setReportMode(m => m === 'simple' ? 'advanced' : 'simple')}
          >
            {reportMode === 'simple' ? 'Advanced View' : 'Simple View'}
          </button>
          <button type="button" className="rpt-btn rpt-btn-secondary" onClick={() => window.print()}>
            <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" width="15" height="15">
              <polyline points="6 9 6 2 18 2 18 9" />
              <path d="M6 18H4a2 2 0 0 1-2-2v-5a2 2 0 0 1 2-2h16a2 2 0 0 1 2 2v5a2 2 0 0 1-2 2h-2" />
              <rect x="6" y="14" width="12" height="8" />
            </svg>
            Print
          </button>
          <button type="button" className="rpt-btn rpt-btn-primary" onClick={handlePdfExport}>
            <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" width="15" height="15">
              <path d="M14 2H6a2 2 0 0 0-2 2v16a2 2 0 0 0 2 2h12a2 2 0 0 0 2-2V8z" />
              <polyline points="14 2 14 8 20 8" />
              <line x1="16" y1="13" x2="8" y2="13" />
              <line x1="16" y1="17" x2="8" y2="17" />
            </svg>
            Export PDF
          </button>
        </div>
      </div>

      {/* ── Metric Cards ── */}
      <div className="report-cards">
        <div className="report-card report-card--blue">
          <div className="report-card-value">{stats?.total ?? 0}</div>
          <div className="report-card-label">Total Actions</div>
        </div>
        <div className="report-card report-card--green">
          <div className="report-card-value">{formatTime(playTime)}</div>
          <div className="report-card-label">Play Time</div>
        </div>
        <div className="report-card report-card--amber">
          <div className="report-card-value">{serviceCount}</div>
          <div className="report-card-label">Service Segments</div>
        </div>
        <div className="report-card report-card--emerald">
          <div className="report-card-value">{rallies?.total_rallies ?? '—'}</div>
          <div className="report-card-label">Rallies</div>
        </div>
      </div>

      {/* ── Pie + Histogram ── */}
      <div className="report-charts-row">
        <div className="report-section">
          <h2>Action Breakdown</h2>
          {pieData.length > 0 ? (
            <ResponsiveContainer width="100%" height={260}>
              <PieChart>
                <Pie
                  data={pieData}
                  cx="50%"
                  cy="45%"
                  innerRadius={55}
                  outerRadius={90}
                  paddingAngle={3}
                  dataKey="value"
                  label={({ name, percent }) => `${name} ${Math.round((percent ?? 0) * 100)}%`}
                  labelLine={false}
                >
                  {pieData.map((entry) => (
                    <Cell key={entry.name} fill={entry.color} />
                  ))}
                </Pie>
                <Tooltip content={<ChartTooltip />} />
              </PieChart>
            </ResponsiveContainer>
          ) : (
            <p className="report-empty">No action data</p>
          )}
        </div>

        <div className="report-section">
          <h2>Activity Over Time (per minute)</h2>
          {histogramData.length > 0 ? (
            <ResponsiveContainer width="100%" height={260}>
              <BarChart data={histogramData} margin={{ top: 4, right: 8, bottom: 4, left: -10 }}>
                <CartesianGrid strokeDasharray="3 3" stroke="rgba(255,255,255,0.08)" />
                <XAxis dataKey="minute" tick={{ fontSize: 11, fill: 'rgba(255,255,255,0.5)' }} />
                <YAxis tick={{ fontSize: 11, fill: 'rgba(255,255,255,0.5)' }} allowDecimals={false} />
                <Tooltip content={<ChartTooltip />} />
                <Bar dataKey="spike" name="Spike" stackId="a" fill={ACTION_COLORS.spike} />
                <Bar dataKey="block" name="Block" stackId="a" fill={ACTION_COLORS.block} />
                <Bar dataKey="set" name="Set" stackId="a" fill={ACTION_COLORS.set} />
                <Bar dataKey="receive" name="Receive" stackId="a" fill={ACTION_COLORS.receive} />
                <Bar dataKey="serve" name="Serve" stackId="a" fill={ACTION_COLORS.serve} radius={[3, 3, 0, 0]} />
              </BarChart>
            </ResponsiveContainer>
          ) : (
            <p className="report-empty">No timeline data</p>
          )}
        </div>
      </div>

      {/* ── Service Analysis + Detection Quality ── */}
      {reportMode === 'advanced' && (
        <div className="report-bottom-row">
          <div className="report-section">
            <h2>Service Analysis</h2>
            {servicePieData.length > 0 ? (
              <ResponsiveContainer width="100%" height={220}>
                <PieChart>
                  <Pie
                    data={servicePieData}
                    cx="50%"
                    cy="45%"
                    innerRadius={50}
                    outerRadius={80}
                    paddingAngle={3}
                    dataKey="value"
                  >
                    {servicePieData.map((entry) => (
                      <Cell key={entry.name} fill={entry.color} />
                    ))}
                  </Pie>
                  <Tooltip content={<ChartTooltip />} />
                  <Legend wrapperStyle={{ fontSize: 12 }} />
                </PieChart>
              </ResponsiveContainer>
            ) : (
              <p className="report-empty">No service data</p>
            )}
          </div>

          {feedbackSummary.total > 0 && (
            <div className="report-section">
              <h2>Detection Review</h2>
              <table className="quality-table">
                <tbody>
                  <tr><td>Events reviewed</td><td>{feedbackSummary.total}</td></tr>
                  <tr><td>Confirmed correct</td><td>{feedbackSummary.confirmed}</td></tr>
                  <tr><td>Rejected</td><td>{feedbackSummary.rejected}</td></tr>
                  <tr><td>Relabeled</td><td>{feedbackSummary.relabeled}</td></tr>
                </tbody>
              </table>
            </div>
          )}
        </div>
      )}

      {/* ── Rally Intelligence ── */}
      {rallies && rallies.total_rallies > 0 && (
        <div className="report-section">
          <h2>Rally Intelligence ({rallies.total_rallies} rallies)</h2>
          <div className="report-cards rally-kpi-row">
            <div className="report-card report-card--indigo">
              <div className="report-card-value">{rallies.total_rallies}</div>
              <div className="report-card-label">Total Rallies</div>
            </div>
            {avgDuration && (
              <div className="report-card report-card--violet">
                <div className="report-card-value">{avgDuration}s</div>
                <div className="report-card-label">Avg Duration</div>
              </div>
            )}
            {avgActions && (
              <div className="report-card report-card--pink">
                <div className="report-card-value">{avgActions}</div>
                <div className="report-card-label">Avg Actions/Rally</div>
              </div>
            )}
          </div>

          <div className="rally-table-wrapper">
            <table className="event-table">
              <thead>
                <tr>
                  <th onClick={() => handleRallySort('index')}>#{ rallySortIndicator('index')}</th>
                  <th>Start</th>
                  <th onClick={() => handleRallySort('duration')}>Duration{rallySortIndicator('duration')}</th>
                  <th onClick={() => handleRallySort('count')}>Actions{rallySortIndicator('count')}</th>
                  <th>Sequence</th>
                  <th>Winner</th>
                </tr>
              </thead>
              <tbody>
                {sortedRallies.slice(0, 50).map((r) => (
                  <tr key={r.rally_index}>
                    <td>{r.rally_index + 1}</td>
                    <td>{formatTime(r.timestamp_start)}</td>
                    <td>{r.duration_seconds.toFixed(1)}s</td>
                    <td>{r.action_count}</td>
                    <td>
                      <span className="rally-sequence">
                        {r.action_sequence.map((a, i) => (
                          <span
                            key={i}
                            className={`rally-action-chip action-color--${a.toLowerCase() in ACTION_COLORS ? a.toLowerCase() : 'unknown'}`}
                            title={a}
                          >
                            {a[0].toUpperCase()}
                          </span>
                        ))}
                        {r.inferred_events && r.inferred_events.length > 0 && (
                          <>
                            {r.inferred_events.map((ie: InferenceWarning, j: number) => (
                              <span
                                key={`inf-${j}`}
                                className="rally-action-chip rally-action-chip--inferred"
                                title={`Inferred ${ie.class_name ?? 'spike'} at ${formatTime(ie.timestamp ?? 0)} (${Math.round((ie.confidence ?? 0) * 100)}% confidence, set→block gap)`}
                              >
                                ~{(ie.class_name ?? 'spike')[0].toUpperCase()}
                              </span>
                            ))}
                          </>
                        )}
                      </span>
                    </td>
                    <td>
                      {r.winner
                        ? <span className="rally-winner">{r.winner}</span>
                        : <span className="text-muted">—</span>
                      }
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>

          {rallies.transition_matrix && Object.keys(rallies.transition_matrix).length > 0 && (
            <div className="rally-matrix-section">
              <h3 className="rally-matrix-title">Action Transition Matrix</h3>
              <div className="event-table-wrapper">
                <table className="event-table transition-matrix">
                  <thead>
                    <tr>
                      <th>From \ To</th>
                      {Object.keys(rallies.transition_matrix).map(k => (
                        <th key={k} className={`action-text--${k}`}>{k}</th>
                      ))}
                    </tr>
                  </thead>
                  <tbody>
                    {Object.entries(rallies.transition_matrix).map(([from, row]) => {
                      const rowMax = Math.max(...Object.values(row));
                      return (
                        <tr key={from}>
                          <td className={`matrix-row-label action-text--${from}`}>{from}</td>
                          {Object.entries(row).map(([to, count]) => (
                            <td
                              key={to}
                              className="matrix-cell"
                              style={{
                                background: count > 0
                                  ? `rgba(59,130,246,${Math.min(0.1 + (count / (rowMax || 1)) * 0.55, 0.65)})`
                                  : undefined,
                              }}
                            >
                              {count || ''}
                            </td>
                          ))}
                        </tr>
                      );
                    })}
                  </tbody>
                </table>
              </div>
            </div>
          )}
        </div>
      )}

      {/* ── Attack Zone Heat Map ── */}
      {hasCourtData && (
        <div className="report-section">
          <h2>Attack Zone Heat Map</h2>
          <div className="zone-filter-row">
            {(['all', 'spike', 'block'] as const).map(f => (
              <button
                key={f}
                type="button"
                className={`zone-filter-btn${zoneFilter === f ? ' active' : ''}`}
                onClick={() => setZoneFilter(f)}
              >
                {f === 'all' ? 'All Actions' : f === 'spike' ? 'Spikes Only' : 'Blocks Only'}
              </button>
            ))}
          </div>
          {zoneCounts ? (
            <>
              <div className="zone-court">
                {(['fl', 'fc', 'fr', 'bl', 'bc', 'br'] as const).map(zk => {
                  const count = zoneCounts[zk] || 0;
                  const maxCount = Math.max(...Object.values(zoneCounts));
                  const alpha = maxCount > 0 ? 0.06 + (count / maxCount) * 0.7 : 0.06;
                  return (
                    <div
                      key={zk}
                      className="zone-cell"
                      style={{ background: `rgba(59,130,246,${alpha})` }}
                    >
                      <span className="zone-label">{zk.toUpperCase()}</span>
                      <span className="zone-count">{count}</span>
                    </div>
                  );
                })}
              </div>
              <p className="zone-caption">F=front, B=back · L=left, C=center, R=right · Darker = more events</p>
            </>
          ) : (
            <p className="report-empty">No events match the current filter.</p>
          )}
        </div>
      )}

      {/* ── Event Table ── */}
      {reportMode === 'advanced' && sortedEvents.length > 0 && (
        <div className="report-section">
          <h2>All Detected Events ({sortedEvents.length})</h2>
          <div className="event-table-wrapper">
            <table className="event-table">
              <thead>
                <tr>
                  <th onClick={() => handleSort('action')}>Action{sortIndicator('action')}</th>
                  <th onClick={() => handleSort('timestamp')}>Time{sortIndicator('timestamp')}</th>
                  <th onClick={() => handleSort('team')}>Team{sortIndicator('team')}</th>
                  <th onClick={() => handleSort('confidence')}>Confidence{sortIndicator('confidence')}</th>
                  <th>Feedback</th>
                </tr>
              </thead>
              <tbody>
                {sortedEvents.map((ev, i) => {
                  const fb = ev.feedback;
                  return (
                    <tr key={`${ev.frame}-${i}`}>
                      <td>
                        <span className={`event-action-dot action-color--${ev.action.toLowerCase() in ACTION_COLORS ? ev.action.toLowerCase() : 'unknown'}`} />
                        {ev.action}
                      </td>
                      <td>{formatTime(ev.timestamp)}</td>
                      <td>{ev.team ? (ev.team === 'ambiguous' ? 'Net zone' : ev.team) : '—'}</td>
                      <td>{Math.round(ev.confidence * 100)}%</td>
                      <td>
                        {fb ? (
                          <span className={`event-feedback-badge fb-${fb.feedback_type}`}>
                            {fb.feedback_type === 'relabel' ? `→ ${fb.corrected_action}` : fb.feedback_type}
                          </span>
                        ) : '—'}
                      </td>
                    </tr>
                  );
                })}
              </tbody>
            </table>
          </div>
        </div>
      )}
    </div>
  );
}
