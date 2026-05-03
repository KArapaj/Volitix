/**
 * PDF report component rendered by @react-pdf/renderer.
 * Coach-friendly export: match overview, rally intelligence, zone map.
 */
import { Document, Page, View, Text, StyleSheet } from '@react-pdf/renderer';
import type {
  Video, ActionStats, RalliesData, TimelineData, InferenceWarningsData,
} from '../services/api';

interface CoachReportPDFProps {
  video: Video | null;
  stats: ActionStats | null;
  rallies: RalliesData | null;
  timeline: TimelineData | null;
  inferenceData: InferenceWarningsData | null;
}

const ACTION_LABELS: Record<string, string> = {
  spike: 'Spikes', block: 'Blocks', set: 'Sets', receive: 'Receives', serve: 'Serves',
};

// Map ActionStats keys to action names
const STAT_KEYS: Array<{ key: string; action: string; label: string }> = [
  { key: 'serves',   action: 'serve',   label: 'Serves'   },
  { key: 'spikes',   action: 'spike',   label: 'Spikes'   },
  { key: 'blocks',   action: 'block',   label: 'Blocks'   },
  { key: 'sets',     action: 'set',     label: 'Sets'     },
  { key: 'receives', action: 'receive', label: 'Receives' },
];

function formatTime(secs: number): string {
  const m = Math.floor(secs / 60);
  const s = Math.floor(secs % 60);
  return `${m}:${s.toString().padStart(2, '0')}`;
}


function buildInferredCounts(inferenceData: InferenceWarningsData | null): Record<string, number> {
  const counts: Record<string, number> = {};
  for (const w of inferenceData?.warnings ?? []) {
    if (w.inferred && w.class_name) {
      counts[w.class_name] = (counts[w.class_name] ?? 0) + 1;
    }
  }
  return counts;
}

function autoFindings(
  stats: ActionStats | null,
  rallies: RalliesData | null,
  inferredCounts: Record<string, number>,
  serveRatio: number | null,
): string[] {
  const findings: string[] = [];
  if (!stats) return findings;

  const total = stats.total;
  if (total === 0) return findings;

  // Spike ratio
  const spikeRatio = ((stats.spikes / total) * 100).toFixed(0);
  findings.push(`${spikeRatio}% of detected actions were attacks (spikes).`);

  // Spike-to-serve efficiency
  if (stats.serves > 0) {
    const eff = (stats.spikes / stats.serves).toFixed(2);
    findings.push(`Spike-to-serve ratio: ${eff} — higher values indicate a more attack-heavy game.`);
  }

  // Serve coverage flag
  if (serveRatio !== null && serveRatio < 0.7 && rallies) {
    findings.push(`Serve coverage is ${Math.round(serveRatio * 100)}% — only ${stats.serves} serves detected across ${rallies.total_rallies} rallies. Some rally starts may have been missed.`);
  }

  // Rally stats
  if (rallies && rallies.total_rallies > 0) {
    const avgActs = (rallies.rallies.reduce((s, r) => s + r.action_count, 0) / rallies.total_rallies).toFixed(1);
    const avgDur  = (rallies.rallies.reduce((s, r) => s + r.duration_seconds, 0) / rallies.total_rallies).toFixed(1);
    findings.push(`Average rally length: ${avgActs} actions over ${avgDur}s.`);

    const longest = [...rallies.rallies].sort((a, b) => b.duration_seconds - a.duration_seconds)[0];
    if (longest) {
      findings.push(`Longest rally: #${longest.rally_index + 1} at ${formatTime(longest.timestamp_start)}, lasting ${longest.duration_seconds.toFixed(1)}s with ${longest.action_count} actions.`);
    }
  }

  // Inferred events
  const totalInferred = Object.values(inferredCounts).reduce((s, n) => s + n, 0);
  if (totalInferred > 0) {
    const parts = Object.entries(inferredCounts).map(([k, v]) => `${v} ${ACTION_LABELS[k] ?? k}`).join(', ');
    findings.push(`${totalInferred} action${totalInferred > 1 ? 's' : ''} inferred by sequence logic: ${parts}.`);
  }

  return findings;
}

// ── Styles ────────────────────────────────────────────────────────────────────
const C = {
  ink:     '#0f172a',
  blue:    '#1e40af',
  blueL:   '#3b82f6',
  blueXL:  '#dbeafe',
  slate:   '#64748b',
  border:  '#e2e8f0',
  green:   '#166534',
  greenL:  '#dcfce7',
  amber:   '#92400e',
  amberL:  '#fef9c3',
  white:   '#ffffff',
  rowEven: '#f8fafc',
};

const s = StyleSheet.create({
  page: { paddingTop: 36, paddingBottom: 36, paddingLeft: 40, paddingRight: 40, fontFamily: 'Helvetica', fontSize: 10, color: C.ink, backgroundColor: C.white },

  // Header
  header:       { marginBottom: 20, paddingBottom: 12, borderBottom: `2px solid ${C.blueL}` },
  title:        { fontSize: 22, fontWeight: 'bold', color: C.blue, marginBottom: 3 },
  subtitle:     { fontSize: 10, color: C.slate, marginBottom: 2 },
  metaRow:      { flexDirection: 'row', gap: 16 },
  metaItem:     { fontSize: 9, color: C.slate },

  // Section
  section:      { marginBottom: 20 },
  sectionTitle: { fontSize: 12, fontWeight: 'bold', color: C.blue, marginBottom: 8, paddingBottom: 4, borderBottom: `1px solid ${C.blueXL}` },

  // KPI row
  kpiRow:   { flexDirection: 'row', gap: 8, marginBottom: 4 },
  kpiBox:   { flex: 1, backgroundColor: C.blueXL, borderRadius: 6, padding: '8px 10px', alignItems: 'center' },
  kpiValue: { fontSize: 18, fontWeight: 'bold', color: C.blue },
  kpiLabel: { fontSize: 7.5, color: C.slate, marginTop: 2, textAlign: 'center' },
  kpiWarn:  { backgroundColor: C.amberL },
  kpiWarnV: { color: C.amber },

  // Table
  table:         { width: '100%' },
  tableHeader:   { flexDirection: 'row', backgroundColor: C.blueXL, borderTopLeftRadius: 4, borderTopRightRadius: 4 },
  tableRow:      { flexDirection: 'row', borderBottom: `1px solid ${C.border}` },
  tableRowEven:  { backgroundColor: C.rowEven },
  tableCellHdr:  { flex: 1, padding: '5px 8px', fontSize: 8.5, fontWeight: 'bold', color: C.blue },
  tableCell:     { flex: 1, padding: '4px 8px', fontSize: 9, color: C.ink },
  tableCellSlate:{ flex: 1, padding: '4px 8px', fontSize: 9, color: C.slate },
  tableCellWide: { flex: 2.5, padding: '4px 8px', fontSize: 9, color: C.ink },
  tableCellNum:  { flex: 0.8, padding: '4px 8px', fontSize: 9, color: C.ink, textAlign: 'right' },
  tableCellNumH: { flex: 0.8, padding: '5px 8px', fontSize: 8.5, fontWeight: 'bold', color: C.blue, textAlign: 'right' },
  inferred:      { color: '#7c3aed', fontSize: 8.5 },

  // Findings
  findings:      { backgroundColor: C.greenL, borderRadius: 6, padding: '10px 12px', marginTop: 8 },
  findingTitle:  { fontSize: 10, fontWeight: 'bold', color: C.green, marginBottom: 6 },
  findingItem:   { fontSize: 9, color: C.green, marginBottom: 3, lineHeight: 1.4 },

  // Flag
  flag:       { backgroundColor: C.amberL, borderRadius: 6, padding: '7px 10px', marginBottom: 10, flexDirection: 'row' },
  flagText:   { fontSize: 9, color: C.amber },

  // Court
  courtLabel:    { fontSize: 8.5, color: C.slate, marginBottom: 6, fontStyle: 'italic' },
  courtSvg:      { marginVertical: 8 },
  unavailable:   { fontSize: 9, color: '#94a3b8', fontStyle: 'italic' },

  // Footer
  footer:     { position: 'absolute', bottom: 24, left: 40, right: 40, flexDirection: 'row', justifyContent: 'space-between' },
  footerText: { fontSize: 8, color: C.slate },
});

// ── Component ─────────────────────────────────────────────────────────────────
export function CoachReportPDF({ video, stats, rallies, inferenceData }: CoachReportPDFProps) {
  const duration       = video?.duration ?? 0;
  const total          = stats?.total ?? 0;
  const inferredCounts = buildInferredCounts(inferenceData);

  const totalRallies  = rallies?.total_rallies ?? 0;
  const avgDuration   = totalRallies > 0
    ? rallies!.rallies.reduce((s, r) => s + r.duration_seconds, 0) / totalRallies
    : 0;
  const avgActions    = totalRallies > 0
    ? rallies!.rallies.reduce((s, r) => s + r.action_count, 0) / totalRallies
    : 0;
  const serveRatio    = totalRallies > 0 && stats ? stats.serves / totalRallies : null;

  const findings      = autoFindings(stats, rallies, inferredCounts, serveRatio);

  // Top 15 rallies by action count for the table
  const topRallies = rallies
    ? [...rallies.rallies].sort((a, b) => b.action_count - a.action_count).slice(0, 15)
    : [];

  const serveRatioPct = serveRatio !== null ? Math.round(serveRatio * 100) : null;
  const serveWarn     = serveRatioPct !== null && serveRatioPct < 70;

  const reportDate = '';
  const filename   = video?.filename ?? 'Unknown';

  return (
    <Document title={`Match Report — ${filename}`}>

      {/* ── Page 1: Overview ──────────────────────────────────────────────── */}
      <Page size="A4" style={s.page}>

        {/* Header */}
        <View style={s.header}>
          <Text style={s.title}>Match Analytics Report</Text>
          <Text style={s.subtitle}>{filename}</Text>
          <View style={s.metaRow}>
            {duration > 0 && <Text style={s.metaItem}>Duration: {formatTime(duration)}</Text>}
            {reportDate ? <Text style={s.metaItem}>Processed: {reportDate}</Text> : null}
            <Text style={s.metaItem}>Generated by Volleyball Analytics</Text>
          </View>
        </View>

        {/* KPI row */}
        <View style={s.section}>
          <Text style={s.sectionTitle}>Match Overview</Text>
          <View style={s.kpiRow}>
            <View style={s.kpiBox}>
              <Text style={s.kpiValue}>{total}</Text>
              <Text style={s.kpiLabel}>Total Actions</Text>
            </View>
            <View style={s.kpiBox}>
              <Text style={s.kpiValue}>{totalRallies || '—'}</Text>
              <Text style={s.kpiLabel}>Rallies</Text>
            </View>
            <View style={s.kpiBox}>
              <Text style={s.kpiValue}>{avgDuration > 0 ? `${avgDuration.toFixed(1)}s` : '—'}</Text>
              <Text style={s.kpiLabel}>Avg Rally Duration</Text>
            </View>
            <View style={s.kpiBox}>
              <Text style={s.kpiValue}>{avgActions > 0 ? avgActions.toFixed(1) : '—'}</Text>
              <Text style={s.kpiLabel}>Avg Actions / Rally</Text>
            </View>
            {serveRatioPct !== null && (
              <View style={[s.kpiBox, serveWarn ? s.kpiWarn : {}]}>
                <Text style={[s.kpiValue, serveWarn ? s.kpiWarnV : {}]}>{serveRatioPct}%</Text>
                <Text style={s.kpiLabel}>Serve Coverage</Text>
              </View>
            )}
          </View>
        </View>

        {/* Serve coverage flag */}
        {serveWarn && (
          <View style={s.flag}>
            <Text style={s.flagText}>
              ⚠  Serve coverage is low ({serveRatioPct}%). Only {stats?.serves} serve detections for {totalRallies} rallies — some rally starts may have been missed.
            </Text>
          </View>
        )}

        {/* Action breakdown */}
        <View style={s.section}>
          <Text style={s.sectionTitle}>Action Breakdown</Text>
          <View style={s.table}>
            <View style={s.tableHeader}>
              <Text style={s.tableCellHdr}>Action</Text>
              <Text style={s.tableCellNumH}>Detected</Text>
              <Text style={s.tableCellNumH}>Inferred</Text>
              <Text style={s.tableCellNumH}>Total</Text>
              <Text style={s.tableCellNumH}>% of Actions</Text>
            </View>
            {STAT_KEYS.map(({ key, action, label }, i) => {
              const detected  = stats ? (stats as unknown as Record<string, number>)[key] ?? 0 : 0;
              const inferred  = inferredCounts[action] ?? 0;
              const rowTotal  = detected + inferred;
              const pct       = total > 0 ? ((detected / total) * 100).toFixed(1) : '0.0';
              return (
                <View key={key} style={[s.tableRow, i % 2 === 1 ? s.tableRowEven : {}]}>
                  <Text style={s.tableCell}>{label}</Text>
                  <Text style={s.tableCellNum}>{detected}</Text>
                  <Text style={[s.tableCellNum, inferred > 0 ? s.inferred : {}]}>
                    {inferred > 0 ? `+${inferred}` : '—'}
                  </Text>
                  <Text style={s.tableCellNum}>{rowTotal}</Text>
                  <Text style={s.tableCellSlate}>{pct}%</Text>
                </View>
              );
            })}
          </View>
        </View>

        {/* Key Findings */}
        {findings.length > 0 && (
          <View style={s.findings}>
            <Text style={s.findingTitle}>Key Findings</Text>
            {findings.map((f, i) => (
              <Text key={i} style={s.findingItem}>• {f}</Text>
            ))}
          </View>
        )}

        {/* Footer */}
        <View style={s.footer} fixed={true}>
          <Text style={s.footerText}>Volleyball Analytics</Text>
          <Text style={s.footerText} render={({ pageNumber, totalPages }) => `Page ${pageNumber} of ${totalPages}`} />
        </View>
      </Page>

      {/* ── Page 2: Rally Intelligence ────────────────────────────────────── */}
      {topRallies.length > 0 && (
        <Page size="A4" style={s.page}>

          <View style={s.header}>
            <Text style={s.title}>Rally Intelligence</Text>
            <Text style={s.subtitle}>{filename}</Text>
          </View>

          {/* Rally summary KPIs */}
          <View style={s.section}>
            <Text style={s.sectionTitle}>Rally Summary</Text>
            <View style={s.kpiRow}>
              <View style={s.kpiBox}>
                <Text style={s.kpiValue}>{totalRallies}</Text>
                <Text style={s.kpiLabel}>Total Rallies</Text>
              </View>
              <View style={s.kpiBox}>
                <Text style={s.kpiValue}>{avgDuration.toFixed(1)}s</Text>
                <Text style={s.kpiLabel}>Avg Duration</Text>
              </View>
              <View style={s.kpiBox}>
                <Text style={s.kpiValue}>{avgActions.toFixed(1)}</Text>
                <Text style={s.kpiLabel}>Avg Actions</Text>
              </View>
              <View style={s.kpiBox}>
                <Text style={s.kpiValue}>{stats?.serves ?? 0}</Text>
                <Text style={s.kpiLabel}>Serve Detections</Text>
              </View>
            </View>
          </View>

          {/* Top rallies table */}
          <View style={s.section}>
            <Text style={s.sectionTitle}>
              {topRallies.length < (rallies?.total_rallies ?? 0)
                ? `Top ${topRallies.length} Rallies by Action Count (of ${rallies?.total_rallies})`
                : 'All Rallies'}
            </Text>
            <View style={s.table}>
              <View style={s.tableHeader}>
                <Text style={[s.tableCellHdr, { flex: 0.5 }]}>#</Text>
                <Text style={s.tableCellHdr}>Start</Text>
                <Text style={s.tableCellHdr}>Duration</Text>
                <Text style={s.tableCellNumH}>Actions</Text>
                <Text style={[s.tableCellHdr, { flex: 3 }]}>Sequence</Text>
                <Text style={s.tableCellHdr}>Winner</Text>
              </View>
              {topRallies.map((r, i) => {
                const seq = r.action_sequence.map(a => a.charAt(0).toUpperCase()).join(' → ');
                return (
                  <View key={r.rally_index} style={[s.tableRow, i % 2 === 1 ? s.tableRowEven : {}]}>
                    <Text style={[s.tableCellSlate, { flex: 0.5 }]}>{r.rally_index + 1}</Text>
                    <Text style={s.tableCell}>{formatTime(r.timestamp_start)}</Text>
                    <Text style={s.tableCell}>{r.duration_seconds.toFixed(1)}s</Text>
                    <Text style={s.tableCellNum}>{r.action_count}</Text>
                    <Text style={[s.tableCellSlate, { flex: 3, fontSize: 8 }]}>{seq.length > 60 ? seq.slice(0, 57) + '…' : seq}</Text>
                    <Text style={s.tableCell}>{r.winner ?? '—'}</Text>
                  </View>
                );
              })}
            </View>
            <Text style={{ fontSize: 8, color: C.slate, marginTop: 6 }}>
              Sequence key: S=Serve, R=Receive, Se=Set, Sp=Spike, B=Block (first letter of each action)
            </Text>
          </View>

          {/* Footer */}
          <View style={s.footer} fixed={true}>
            <Text style={s.footerText}>Volleyball Analytics</Text>
            <Text style={s.footerText} render={({ pageNumber, totalPages }) => `Page ${pageNumber} of ${totalPages}`} />
          </View>
        </Page>
      )}

    </Document>
  );
}