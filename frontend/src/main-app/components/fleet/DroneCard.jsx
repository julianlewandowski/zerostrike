import StatusIndicator from '../hud/StatusIndicator';

export default function DroneCard({ drone }) {
  const assigned = drone.status === 'assigned';
  const stats = [
    ['Depot',    drone.depot],
    ['Distance', assigned ? `${drone.distanceKm} km` : '—'],
    ['Heading',  assigned ? drone.heading : '—'],
    ['ETA',      assigned ? `${drone.etaMin} min` : '—'],
  ];

  return (
    <div className="drone-card-fleet">
      <div className="card-header-row">
        <div className="card-drone-id">{drone.id}</div>
        <div className={`card-status-badge ${drone.status}`}>{drone.status.toUpperCase()}</div>
      </div>

      <div className="card-stats">
        {stats.map(([label, value]) => (
          <div key={label} className="card-stat-row">
            <span className="card-stat-label">{label}</span>
            <span className="card-stat-value">{value}</span>
          </div>
        ))}
      </div>

      <div className="card-mission">
        <StatusIndicator status={assigned ? 'online' : 'standby'} />
        {assigned ? `${drone.target} near ${drone.zone}` : 'No threat in range'}
      </div>
    </div>
  );
}
