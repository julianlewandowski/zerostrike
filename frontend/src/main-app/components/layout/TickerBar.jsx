import { useMemo } from 'react';
import { useData } from '../../context/DataContext';

const STATIC_ITEMS = [
  { code: 'SENS-102', level: '',     text: 'SENSOR GRID UPDATED — 142 ACTIVE NODES // COVERAGE NOMINAL' },
  { code: 'SEED-013', level: '',     text: 'CLOUD-SEEDING PAYLOAD CHECK COMPLETE — 94%' },
  { code: 'LINK-001', level: '',     text: 'SATELLITE UPLINK CONFIRMED — DATA SYNCED' },
];

export default function TickerBar() {
  let data = null;
  try { data = useData(); } catch { /* outside DataProvider */ }

  const items = useMemo(() => {
    const live = [];

    if (data?.threats?.length) {
      for (const t of data.threats.slice(0, 3)) {
        if (t.level === 'critical') {
          live.push({
            code: t.id,
            level: 'crit',
            text: `COLLISION DETECTED — ${t.id} // PROBABILITY ${t.probability}% // DISPATCH RECOMMENDED`,
          });
        } else if (t.level === 'warning') {
          live.push({
            code: t.id,
            level: 'warn',
            text: `THREAT ZONE ${t.id} — ETA ${t.etaMin} MIN // MONITORING`,
          });
        }
      }
    }

    if (data?.fleet?.length) {
      for (const d of data.fleet) {
        if (d.status === 'deployed' && d.mission !== 'STANDBY') {
          live.push({
            code: d.id,
            level: '',
            text: `${d.id} DEPLOYED — ${d.mission} // HEADING ${d.heading}`,
          });
        }
        if (d.status === 'warning') {
          live.push({
            code: d.id,
            level: 'warn',
            text: `${d.id} BATTERY CRITICAL ${d.battery}% — AUTO RTB PROTOCOL`,
          });
        }
      }
    }

    if (data?.replayMode) {
      live.push({
        code: 'REPLAY',
        level: 'warn',
        text: 'HISTORICAL REPLAY — AUG 15-19, 2020 CALIFORNIA LIGHTNING COMPLEX',
      });
    }

    return live.length > 0 ? [...live, ...STATIC_ITEMS] : STATIC_ITEMS;
  }, [data?.threats, data?.fleet, data?.replayMode]);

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
