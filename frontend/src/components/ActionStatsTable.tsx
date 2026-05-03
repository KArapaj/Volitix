/**
 * Stat cards + donut chart replacing the old stats table.
 * Each action type gets a visually distinct card; a recharts donut shows distribution.
 */
import { useState } from 'react';
import { useQuery } from '@tanstack/react-query';
import { PieChart, Pie, Cell, ResponsiveContainer, Tooltip } from 'recharts';
import { pdf } from '@react-pdf/renderer';
import { getActionStats, downloadAnalytics, getVideo, getRallies, getActionTimeline, getInferenceWarnings } from '../services/api';
import type { ActionStats } from '../services/api';
import { CoachReportPDF } from './CoachReportPDF';
import { StatCardsSkeleton } from './Skeleton';
import { ActionIcon } from './ActionIcon';
import { useActionColors, PALETTES } from '../hooks/useActionColors';

interface ActionStatsTableProps {
  videoId: number;
  refreshTrigger?: number;
  uiMode?: 'simple' | 'advanced';
}

type ActionType = 'spike' | 'block' | 'set' | 'receive' | 'serve';

interface ActionDef {
  key: keyof Pick<ActionStats, 'spikes' | 'blocks' | 'sets' | 'receives' | 'serves'>;
  action: ActionType;
  label: string;
  category: string;
}

const ACTIONS: ActionDef[] = [
  { key: 'spikes',   action: 'spike',   label: 'Spikes',   category: 'Offense' },
  { key: 'blocks',   action: 'block',   label: 'Blocks',   category: 'Defense' },
  { key: 'sets',     action: 'set',     label: 'Sets',     category: 'Playmaking' },
  { key: 'receives', action: 'receive', label: 'Receives', category: 'Defense' },
  { key: 'serves',   action: 'serve',   label: 'Serves',   category: 'Service' },
];

export function ActionStatsTable({ videoId, refreshTrigger, uiMode = 'simple' }: ActionStatsTableProps) {
  const { data: stats, isLoading: loading, error } = useQuery<ActionStats, Error>({
    queryKey: ['action-stats', videoId, refreshTrigger],
    queryFn: () => getActionStats(videoId),
  });

  const { data: inferenceData } = useQuery({
    queryKey: ['inference-warnings', videoId],
    queryFn: () => getInferenceWarnings(videoId).catch(() => null),
  });

  // Count inferred events per action class (only those with inferred: true)
  const inferredCounts: Record<string, number> = {};
  for (const w of inferenceData?.warnings ?? []) {
    if (w.inferred && w.class_name) {
      inferredCounts[w.class_name] = (inferredCounts[w.class_name] ?? 0) + 1;
    }
  }

  const [settingsOpen, setSettingsOpen] = useState(false);
  const { colors, applyPalette, resetColors, activePalette } = useActionColors();

  const handlePdfExport = async () => {
    try {
      const [video, rallies, timeline] = await Promise.all([
        getVideo(videoId).catch(() => null),
        getRallies(videoId).catch(() => null),
        getActionTimeline(videoId).catch(() => null),
      ]);
      const blob = await pdf(
        <CoachReportPDF video={video} stats={stats ?? null} rallies={rallies} timeline={timeline} inferenceData={inferenceData ?? null} />
      ).toBlob();
      const url = window.URL.createObjectURL(blob);
      const a = document.createElement('a');
      a.href = url;
      a.download = `match_report_${videoId}.pdf`;
      document.body.appendChild(a);
      a.click();
      window.URL.revokeObjectURL(url);
      document.body.removeChild(a);
    } catch (err) {
      console.error('PDF export failed:', err);
      alert(`PDF export failed: ${err instanceof Error ? err.message : String(err)}`);
    }
  };

  const handleDownload = async () => {
    try {
      const blob = await downloadAnalytics(videoId);
      const url = window.URL.createObjectURL(blob);
      const a = document.createElement('a');
      a.href = url;
      a.download = `video_${videoId}_analytics.json`;
      document.body.appendChild(a);
      a.click();
      window.URL.revokeObjectURL(url);
      document.body.removeChild(a);
    } catch (err) {
      console.error('Download failed:', err);
    }
  };

  if (loading) {
    return <StatCardsSkeleton />;
  }

  if (error) {
    return (
      <div className="stats-error">
        <p>Error loading statistics: {error.message}</p>
      </div>
    );
  }

  if (!stats) return null;

  const chartData = ACTIONS.map(a => ({
    name: a.label,
    value: stats[a.key],
    color: colors[a.action],
  })).filter(d => d.value > 0);

  return (
    <div className="stat-cards-section page-transition">
      {/* Header */}
      <div className="stats-header">
        <h2>Action Statistics</h2>
        <div className="stats-actions">
          <button
            type="button"
            className={`ast-settings-btn ${settingsOpen ? 'active' : ''}`}
            onClick={() => setSettingsOpen(v => !v)}
            title="Customize colors"
          >
            &#x2699;
          </button>
          <button type="button" className="report-btn" onClick={handlePdfExport} title="Export PDF report">
            <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" width="16" height="16">
              <path d="M14 2H6a2 2 0 0 0-2 2v16a2 2 0 0 0 2 2h12a2 2 0 0 0 2-2V8z" />
              <polyline points="14 2 14 8 20 8" />
              <line x1="16" y1="13" x2="8" y2="13" />
              <line x1="16" y1="17" x2="8" y2="17" />
            </svg>
            Export PDF
          </button>
          {uiMode === 'advanced' && (
            <button type="button" className="download-btn download-btn-small" onClick={handleDownload} title="Download raw JSON">
              <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" width="14" height="14">
                <path d="M21 15v4a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2v-4" />
                <polyline points="7 10 12 15 17 10" />
                <line x1="12" y1="15" x2="12" y2="3" />
              </svg>
              JSON
            </button>
          )}
        </div>
      </div>

      {/* Color settings panel */}
      {settingsOpen && (
        <div className="ast-settings-panel">
          <div className="ast-palette-grid">
            {Object.entries(PALETTES).map(([key, palette]) => (
              <button
                key={key}
                type="button"
                className={`ast-palette-card${activePalette === key ? ' active' : ''}`}
                onClick={() => applyPalette(key)}
              >
                <div className="ast-palette-strip">
                  {(['spike', 'block', 'set', 'receive', 'serve'] as const).map(a => (
                    <span key={a} className="ast-palette-strip-cell" style={{ background: palette.colors[a] }} />
                  ))}
                </div>
                <span className="ast-palette-name">{palette.label}</span>
              </button>
            ))}
          </div>
          <div className="ast-settings-footer">
            <button type="button" className="ast-reset-btn" onClick={resetColors}>Reset to default</button>
          </div>
        </div>
      )}

      {/* Stat cards */}
      <div className="stat-cards-grid">
        {ACTIONS.map(a => (
          <div className="stat-card" key={a.key}>
            <div className="stat-card-icon" style={{ background: colors[a.action] }}>
              <ActionIcon action={a.action} size={22} color="white" />
            </div>
            <span className="stat-card-count">{stats[a.key]}</span>
            {(inferredCounts[a.action] ?? 0) > 0 && (
              <span className="stat-card-inferred">+{inferredCounts[a.action]} inferred</span>
            )}
            <span className="stat-card-label">{a.label}</span>
            <span className={`category-badge ${a.category.toLowerCase()}`}>
              {a.category}
            </span>
          </div>
        ))}
      </div>

      {/* Donut chart */}
      <div className="stat-donut-row">
        <ResponsiveContainer width={180} height={180}>
          <PieChart>
            <Pie
              data={chartData}
              cx="50%"
              cy="50%"
              innerRadius={55}
              outerRadius={80}
              paddingAngle={3}
              dataKey="value"
              stroke="none"
            >
              {chartData.map((entry, idx) => (
                <Cell key={idx} fill={entry.color} />
              ))}
            </Pie>
            <Tooltip
              formatter={(value, name) => [`${value} detections`, name as string]}
              contentStyle={{
                background: 'rgba(255,255,255,0.9)',
                backdropFilter: 'blur(8px)',
                border: '1px solid rgba(255,255,255,0.3)',
                borderRadius: '8px',
                boxShadow: '0 4px 16px rgba(0,0,0,0.08)',
                fontSize: '0.85rem',
              }}
            />
          </PieChart>
        </ResponsiveContainer>
        <div className="stat-donut-total">
          <div className="total-number">{stats.total}</div>
          <div className="total-label">Total Actions</div>
        </div>
      </div>
    </div>
  );
}
