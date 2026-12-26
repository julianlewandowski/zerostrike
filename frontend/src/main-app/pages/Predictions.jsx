import { useState, useMemo } from 'react';
import '../styles/predictions.css';
import StatusIndicator from '../components/hud/StatusIndicator';
import PredictionTable from '../components/predictions/PredictionTable';
import ForecastPanel from '../components/predictions/ForecastPanel';
import { useData } from '../context/DataContext';
import { formatDataTime } from '../utils';

const RISK_FILTERS = [
  { key: 'all',      label: 'ALL' },
  { key: 'critical', label: 'CRITICAL', cls: 'red' },
  { key: 'high',     label: 'HIGH',     cls: 'orange' },
  { key: 'medium',   label: 'MEDIUM',   cls: 'yellow' },
  { key: 'low',      label: 'LOW' },
];

const STATUS_FILTERS = [
  { key: 'all',      label: 'ALL' },
  { key: 'active',   label: 'ACTIVE' },
  { key: 'assigned', label: 'DRONE ASSIGNED', cls: 'green' },
];

export default function Predictions() {
  const { threats, isLive, dataTime } = useData();
  const [riskFilter,   setRiskFilter]   = useState('all');
  const [statusFilter, setStatusFilter] = useState('all');
  const [sortKey,      setSortKey]      = useState('severity');
  const [sortDir,      setSortDir]      = useState('desc');

  const handleSort = (key) => {
    if (sortKey === key) setSortDir((d) => (d === 'asc' ? 'desc' : 'asc'));
    else { setSortKey(key); setSortDir('desc'); }
  };

  const filtered = useMemo(() => {
    return threats
      .filter((p) => riskFilter === 'all'   || p.priority === riskFilter)
      .filter((p) => statusFilter === 'all' || p.status === statusFilter)
      .sort((a, b) => {
        const mult = sortDir === 'asc' ? 1 : -1;
        return mult * (a[sortKey] < b[sortKey] ? -1 : a[sortKey] > b[sortKey] ? 1 : 0);
      });
  }, [threats, riskFilter, statusFilter, sortKey, sortDir]);

  // Aggregate stats
  const critical = threats.filter((p) => p.priority === 'critical').length;
  const high     = threats.filter((p) => p.priority === 'high').length;
  const assigned = threats.filter((p) => p.status === 'assigned').length;

  return (
    <div className="predictions-page">
      {/* Header */}
      <div className="predictions-header">
        <div className="pred-title">
          <StatusIndicator status={isLive ? 'online' : 'offline'} />
          Prediction Feed
          <span className="pred-time">{formatDataTime(dataTime)}</span>
        </div>

        <div className="pred-stat-group">
          <div className="pred-stat">
            <span className="pred-stat-value">{threats.length}</span>
            <span className="pred-stat-label">Threats</span>
          </div>
          <div className="pred-stat">
            <span className="pred-stat-value red">{critical}</span>
            <span className="pred-stat-label">Critical</span>
          </div>
          <div className="pred-stat">
            <span className="pred-stat-value orange">{high}</span>
            <span className="pred-stat-label">High</span>
          </div>
          <div className="pred-stat">
            <span className="pred-stat-value green">{assigned}</span>
            <span className="pred-stat-label">Drone Assigned</span>
          </div>
        </div>

        {/* Filters */}
        <div className="pred-filters">
          {RISK_FILTERS.map(({ key, label, cls }) => (
            <button
              key={key}
              className={`pred-filter-btn ${riskFilter === key ? `active ${cls ?? ''}` : ''}`}
              onClick={() => setRiskFilter(key)}
            >
              {label}
            </button>
          ))}

          <div className="pred-filter-sep" />

          {STATUS_FILTERS.map(({ key, label, cls }) => (
            <button
              key={key}
              className={`pred-filter-btn ${statusFilter === key ? `active ${cls ?? ''}` : ''}`}
              onClick={() => setStatusFilter(key)}
            >
              {label}
            </button>
          ))}
        </div>
      </div>

      {/* Body */}
      <div className="predictions-body">
        <PredictionTable
          data={filtered}
          sortKey={sortKey}
          sortDir={sortDir}
          onSort={handleSort}
        />
        <ForecastPanel />
      </div>
    </div>
  );
}
