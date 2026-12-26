/**
 * Replay counters, both from the engine and counted from the start of the
 * replay to the current step.
 */
const COUNTERS = [
  { key: 'fires',     rgb: '239,68,68', title: 'What happened',     label: 'SATELLITE FIRE DETECTIONS' },
  { key: 'reachable', rgb: '34,197,94', title: 'Simulated drones', label: 'THREATS REACHABLE BEFORE STORM' },
];

export default function SplitCounter({ firesDetected, reachable }) {
  const values = { fires: firesDetected, reachable };

  return (
    <div style={{
      position: 'absolute', top: 16, left: '50%', transform: 'translateX(-50%)',
      zIndex: 35, display: 'flex', gap: 2, pointerEvents: 'none',
    }}>
      {COUNTERS.map(({ key, rgb, title, label }) => (
        <div key={key} style={{
          background: 'rgba(5,5,5,0.82)', border: `1px solid rgba(${rgb},0.35)`,
          padding: '10px 18px', textAlign: 'center', minWidth: 190,
        }}>
          <div style={{
            fontSize: 7, color: `rgba(${rgb},0.9)`, letterSpacing: '0.14em',
            marginBottom: 4, textTransform: 'uppercase',
          }}>
            {title}
          </div>
          <div style={{
            fontSize: 26, fontWeight: 700, color: `rgb(${rgb})`,
            letterSpacing: '0.02em', lineHeight: 1,
            fontVariantNumeric: 'tabular-nums',
          }}>
            {values[key].toLocaleString()}
          </div>
          <div style={{
            fontSize: 8, color: `rgba(${rgb},0.8)`, marginTop: 3,
            letterSpacing: '0.08em',
          }}>
            {label}
          </div>
        </div>
      ))}
    </div>
  );
}
