import { useMemo } from 'react';
import { useData } from '../../context/DataContext';
import { formatDataTime } from '../../utils';

export default function TickerBar() {
  const { threats, fleet, replayMode, isLive, dataTime } = useData();

  const items = useMemo(() => {
    if (!isLive) return [{ code: 'ENGINE', level: 'warn', text: 'ENGINE OFFLINE — START IT TO LOAD DATA' }];

    const list = [{
      code: replayMode ? 'REPLAY' : 'DATA',
      level: replayMode ? 'warn' : '',
      text: `HISTORICAL DATA — ${formatDataTime(dataTime)} // CALIFORNIA LIGHTNING SIEGE`,
    }];
    for (const t of threats.slice(0, 3)) {
      if (t.level === 'watch') continue;
      list.push({
        code: t.id,
        level: t.level === 'critical' ? 'crit' : 'warn',
        text: `${t.priority.toUpperCase()} THREAT NEAR ${t.zone.toUpperCase()} — SEVERITY ${t.severity}% // STORM IN ${t.etaMin / 60}H`,
      });
    }
    for (const d of fleet) {
      if (d.status !== 'assigned') continue;
      list.push({ code: d.id, level: '', text: `ASSIGNED TO ${d.target} — ${d.distanceKm} KM ${d.heading} // ETA ${d.etaMin} MIN` });
    }
    if (threats.length === 0) list.push({ code: 'SCAN', level: '', text: 'NO ACTIVE THREATS AT THIS TIME' });
    return list;
  }, [threats, fleet, replayMode, isLive, dataTime]);

  // Duplicate for seamless loop
  const display = [...items, ...items];

  return (
    <div className="ticker-bar">
      <div className="ticker-label">SIGINT</div>
      <div className="ticker-track">
        <div className="ticker-content">
          {display.map((item, i) => (
            <span key={i} className="ticker-item">
              <span className={`ticker-code ${item.level}`}>[{item.code}]</span>
              {item.text}
              <span className="ticker-sep"> // </span>
            </span>
          ))}
        </div>
      </div>
    </div>
  );
}
