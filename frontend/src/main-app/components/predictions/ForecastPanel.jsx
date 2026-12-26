import { BarChart, Bar, CartesianGrid, XAxis, YAxis, Tooltip, ResponsiveContainer } from 'recharts';
import { useData } from '../../context/DataContext';

const HORIZON_HOURS = 6; // engine's horizon_hours
const PRIORITIES = [
  { key: 'critical', color: '#ff2020' },
  { key: 'high',     color: '#ff6a00' },
  { key: 'medium',   color: '#e6c20a' },
  { key: 'low',      color: '#3a5a68' },
];

const AXIS_TICK = { fill: '#3a5a68', fontSize: 8, fontFamily: 'var(--font-mono)' };

function ArrivalTooltip({ active, payload, label }) {
  if (!active || !payload?.length) return null;
  return (
    <div style={{
      background: 'rgba(3,6,8,0.95)',
      border: '1px solid rgba(0,229,255,0.25)',
      padding: '6px 10px',
      fontFamily: 'var(--font-mono)',
      fontSize: 9,
    }}>
      <div style={{ color: 'var(--text-dim)', marginBottom: 4, letterSpacing: '0.1em' }}>{label}</div>
      {payload.filter((entry) => entry.value > 0).map((entry) => (
        <div key={entry.dataKey} style={{ color: entry.color, letterSpacing: '0.05em' }}>
          {entry.dataKey}: {entry.value}
        </div>
      ))}
    </div>
  );
}

function StatRows({ rows }) {
  return (
    <div style={{ display: 'flex', flexDirection: 'column', gap: 2 }}>
      {rows.map(([label, value]) => (
        <div key={label} className="model-stat-row">
          <span className="model-stat-label">{label}</span>
          <span className="model-stat-value">{value ?? '—'}</span>
        </div>
      ))}
    </div>
  );
}

export default function ForecastPanel() {
  const { threats, modelStats } = useData();

  const arrivals = Array.from({ length: HORIZON_HOURS }, (_, i) => {
    const hour = i + 1;
    const arriving = threats.filter((t) => t.etaMin / 60 === hour);
    const counts = PRIORITIES.map(({ key }) => [key, arriving.filter((t) => t.priority === key).length]);
    return { label: `+${hour}h`, ...Object.fromEntries(counts) };
  });

  return (
    <div className="forecast-panel">
      <div className="forecast-section" style={{ paddingBottom: 14 }}>
        <div className="forecast-section-title">Threats by Storm Arrival</div>

        <div className="forecast-legend">
          {PRIORITIES.map(({ key, color }) => (
            <div key={key} className="forecast-legend-item">
              <div className="forecast-legend-dot" style={{ background: color, boxShadow: `0 0 4px ${color}` }} />
              {key}
            </div>
          ))}
        </div>

        <ResponsiveContainer width="100%" height={160}>
          <BarChart data={arrivals} margin={{ top: 4, right: 4, bottom: 0, left: 0 }}>
            <CartesianGrid stroke="rgba(0,229,255,0.05)" strokeDasharray="3 3" vertical={false} />
            <XAxis dataKey="label" stroke="transparent" tick={AXIS_TICK} />
            <YAxis allowDecimals={false} stroke="transparent" tick={AXIS_TICK} width={30} />
            <Tooltip content={<ArrivalTooltip />} cursor={{ fill: 'rgba(0,229,255,0.05)' }} />
            {PRIORITIES.map(({ key, color }) => (
              <Bar key={key} dataKey={key} stackId="threats" fill={color} isAnimationActive={false} />
            ))}
          </BarChart>
        </ResponsiveContainer>
      </div>

      <div className="forecast-section">
        <div className="forecast-section-title">Ignition Model — Cross-Validated</div>
        <StatRows rows={[
          ['AUC-PR',           modelStats?.auc_pr],
          ['AUC-ROC',          modelStats?.auc_roc],
          ['Training samples', modelStats?.samples.toLocaleString()],
          ['With fire',        modelStats?.fire_samples.toLocaleString()],
          ['Trained on',       'August 2020'],
        ]} />
      </div>
    </div>
  );
}
