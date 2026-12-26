import { useState } from 'react';
import '../styles/fleet.css';
import StatusIndicator from '../components/hud/StatusIndicator';
import DroneCard from '../components/fleet/DroneCard';
import { useData } from '../context/DataContext';

const FILTERS = [
  { key: 'all',      label: 'ALL' },
  { key: 'assigned', label: 'ASSIGNED' },
  { key: 'standby',  label: 'STANDBY' },
];

export default function Fleet() {
  const { fleet, isLive } = useData();
  const [filter, setFilter] = useState('all');

  const count = (key) => (key === 'all' ? fleet : fleet.filter((d) => d.status === key)).length;

  return (
    <div className="fleet-page">
      {/* Header bar */}
      <div className="fleet-header">
        <div className="fleet-title">
          <StatusIndicator status={isLive ? 'online' : 'offline'} />
          Fleet Overview — Simulated Drones
        </div>

        <div className="fleet-stat-group">
          <div className="fleet-stat">
            <span className="fleet-stat-value">{fleet.length}</span>
            <span className="fleet-stat-label">Total</span>
          </div>
          <div className="fleet-stat">
            <span className="fleet-stat-value green">{count('assigned')}</span>
            <span className="fleet-stat-label">Assigned</span>
          </div>
          <div className="fleet-stat">
            <span className="fleet-stat-value">{count('standby')}</span>
            <span className="fleet-stat-label">Standby</span>
          </div>
        </div>

        {/* Filters */}
        <div className="fleet-filters">
          {FILTERS.map(({ key, label }) => (
            <button
              key={key}
              className={`fleet-filter-btn ${filter === key ? 'active' : ''}`}
              onClick={() => setFilter(key)}
            >
              {label} ({count(key)})
            </button>
          ))}
        </div>
      </div>

      {/* Body */}
      <div className="fleet-body">
        <div className="fleet-grid">
          {fleet
            .filter((d) => filter === 'all' || d.status === filter)
            .map((drone) => <DroneCard key={drone.id} drone={drone} />)}
        </div>
      </div>
    </div>
  );
}
