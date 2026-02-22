/**
 * Split counter overlay for historical replay.
 * Shows "Without ZeroStrike" vs "With ZeroStrike" counters
 * that diverge as the replay progresses.
 */
export default function SplitCounter({
  progress,           // 0-1 playhead progress through timeline
  interceptedCount,   // threats with a drone route where ETA < collision time
}) {
  // 28,292 high-confidence FIRMS detections Aug 15-19, 2020
  const totalFires = Math.round(28292 * progress);

  return (
    <div style={{
      position: 'absolute', top: 16, left: '50%', transform: 'translateX(-50%)',
      zIndex: 35, display: 'flex', gap: 2, pointerEvents: 'none',
    }}>
      {/* Without ZeroStrike */}
      <div style={{
        background: 'rgba(239,68,68,0.12)', border: '1px solid rgba(239,68,68,0.35)',
        padding: '10px 18px', textAlign: 'center', minWidth: 160,
      }}>
        <div style={{
          fontSize: 7, color: 'rgba(239,68,68,0.7)', letterSpacing: '0.14em',
          marginBottom: 4, textTransform: 'uppercase',
        }}>
          Without ZeroStrike
        </div>
        <div style={{
          fontSize: 26, fontWeight: 700, color: '#ef4444',
          letterSpacing: '0.02em', lineHeight: 1,
          fontVariantNumeric: 'tabular-nums',
        }}>
          {totalFires.toLocaleString()}
        </div>
        <div style={{
          fontSize: 8, color: 'rgba(239,68,68,0.5)', marginTop: 3,
          letterSpacing: '0.08em',
        }}>
          FIRES DETECTED
        </div>
      </div>

      {/* With ZeroStrike */}
      <div style={{
        background: 'rgba(34,197,94,0.12)', border: '1px solid rgba(34,197,94,0.35)',
        padding: '10px 18px', textAlign: 'center', minWidth: 160,
      }}>
        <div style={{
          fontSize: 7, color: 'rgba(34,197,94,0.7)', letterSpacing: '0.14em',
          marginBottom: 4, textTransform: 'uppercase',
        }}>
          With ZeroStrike
        </div>
        <div style={{
          fontSize: 26, fontWeight: 700, color: '#22c55e',
          letterSpacing: '0.02em', lineHeight: 1,
          fontVariantNumeric: 'tabular-nums',
        }}>
          {interceptedCount}
        </div>
        <div style={{
          fontSize: 8, color: 'rgba(34,197,94,0.5)', marginTop: 3,
          letterSpacing: '0.08em',
        }}>
          THREATS INTERCEPTED
        </div>
      </div>
    </div>
  );
}
