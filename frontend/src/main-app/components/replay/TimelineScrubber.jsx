import { useCallback, useRef, useEffect } from 'react';

/**
 * Timeline scrubber for historical replay.
 * Renders a horizontal bar at the bottom of the map with:
 * - A draggable playhead
 * - Play/pause button
 * - Speed control (1x, 2x, 4x)
 * - Day boundary labels
 */
export default function TimelineScrubber({
  timestamps,      // sorted array of ISO timestamp strings
  currentIndex,    // index into timestamps
  playing,         // boolean
  speed,           // 1, 2, or 4
  onSeek,          // (index) => void
  onTogglePlay,    // () => void
  onSetSpeed,      // (speed) => void
}) {
  const trackRef = useRef(null);
  const dragging = useRef(false);

  const total = timestamps.length;
  const pct   = total > 1 ? (currentIndex / (total - 1)) * 100 : 0;

  const current = timestamps[currentIndex] || '';
  const displayTime = current
    ? new Date(current).toLocaleString('en-US', {
        month: 'short', day: 'numeric', hour: '2-digit', minute: '2-digit', hour12: false, timeZone: 'UTC',
      })
    : '—';

  // Day boundary positions for labels
  const dayLabels = [];
  if (total > 0) {
    let lastDay = '';
    for (let i = 0; i < total; i++) {
      const d = new Date(timestamps[i]);
      const day = d.toLocaleDateString('en-US', { month: 'short', day: 'numeric', timeZone: 'UTC' });
      if (day !== lastDay) {
        dayLabels.push({ label: day, pct: (i / (total - 1)) * 100 });
        lastDay = day;
      }
    }
  }

  const seekFromEvent = useCallback((e) => {
    const track = trackRef.current;
    if (!track || total <= 1) return;
    const rect = track.getBoundingClientRect();
    const x = Math.max(0, Math.min(1, (e.clientX - rect.left) / rect.width));
    onSeek(Math.round(x * (total - 1)));
  }, [total, onSeek]);

  const onPointerDown = useCallback((e) => {
    dragging.current = true;
    seekFromEvent(e);
  }, [seekFromEvent]);

  useEffect(() => {
    const onMove = (e) => { if (dragging.current) seekFromEvent(e); };
    const onUp   = ()  => { dragging.current = false; };
    window.addEventListener('pointermove', onMove);
    window.addEventListener('pointerup', onUp);
    return () => {
      window.removeEventListener('pointermove', onMove);
      window.removeEventListener('pointerup', onUp);
    };
  }, [seekFromEvent]);

  return (
    <div style={{
      position: 'absolute', bottom: 0, left: 0, right: 0, zIndex: 30,
      background: 'rgba(11,17,33,0.92)', borderTop: '1px solid rgba(249,115,22,0.3)',
      padding: '8px 16px 10px', display: 'flex', alignItems: 'center', gap: 12,
      pointerEvents: 'auto',
    }}>
      {/* Play/Pause */}
      <button
        onClick={onTogglePlay}
        style={{
          background: 'none', border: '1px solid rgba(249,115,22,0.4)',
          color: '#f97316', width: 28, height: 28, display: 'flex',
          alignItems: 'center', justifyContent: 'center', cursor: 'pointer',
          flexShrink: 0,
        }}
      >
        <span className="material-icons-outlined" style={{ fontSize: 16 }}>
          {playing ? 'pause' : 'play_arrow'}
        </span>
      </button>

      {/* Speed */}
      <div style={{ display: 'flex', gap: 2, flexShrink: 0 }}>
        {[1, 2, 4].map((s) => (
          <button
            key={s}
            onClick={() => onSetSpeed(s)}
            style={{
              background: speed === s ? 'rgba(249,115,22,0.2)' : 'transparent',
              border: `1px solid ${speed === s ? 'rgba(249,115,22,0.5)' : 'rgba(249,115,22,0.15)'}`,
              color: speed === s ? '#f97316' : 'rgba(200,205,214,0.4)',
              fontSize: 9, padding: '2px 5px', cursor: 'pointer',
              letterSpacing: '0.06em', fontFamily: 'inherit',
            }}
          >
            {s}x
          </button>
        ))}
      </div>

      {/* Track */}
      <div
        ref={trackRef}
        onPointerDown={onPointerDown}
        style={{
          flex: 1, height: 24, position: 'relative', cursor: 'pointer',
          display: 'flex', alignItems: 'center',
        }}
      >
        {/* Background bar */}
        <div style={{
          position: 'absolute', left: 0, right: 0, height: 4,
          background: 'rgba(249,115,22,0.12)', borderRadius: 2,
        }} />
        {/* Progress fill */}
        <div style={{
          position: 'absolute', left: 0, width: `${pct}%`, height: 4,
          background: 'rgba(249,115,22,0.5)', borderRadius: 2,
        }} />
        {/* Playhead */}
        <div style={{
          position: 'absolute', left: `${pct}%`, transform: 'translateX(-50%)',
          width: 10, height: 10, background: '#f97316', borderRadius: 1,
          boxShadow: '0 0 6px rgba(249,115,22,0.6)',
        }} />
        {/* Day labels */}
        {dayLabels.map((d) => (
          <div
            key={d.label}
            style={{
              position: 'absolute', left: `${d.pct}%`, top: -10,
              transform: 'translateX(-50%)',
              fontSize: 7, color: 'rgba(200,205,214,0.35)',
              letterSpacing: '0.08em', whiteSpace: 'nowrap',
            }}
          >
            {d.label}
          </div>
        ))}
      </div>

      {/* Current timestamp */}
      <div style={{
        fontSize: 10, color: '#f97316', fontWeight: 600,
        letterSpacing: '0.06em', whiteSpace: 'nowrap', flexShrink: 0,
        minWidth: 100, textAlign: 'right',
      }}>
        {displayTime}
      </div>
    </div>
  );
}
