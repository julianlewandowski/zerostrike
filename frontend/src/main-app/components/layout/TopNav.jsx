import { NavLink } from 'react-router-dom';
import StatusIndicator from '../hud/StatusIndicator';
import { useData } from '../../context/DataContext';
import { formatDataTime } from '../../utils';

export default function TopNav() {
  const { fleet, threats, isLive, replayMode, dataTime } = useData();

  const assignedCount = fleet.filter((d) => d.status === 'assigned').length;
  const alertCount = threats.filter((t) => t.level === 'critical').length;

  return (
    <header className="top-nav">
      {/* Logo */}
      <div className="top-nav-logo">
        <div className="top-nav-wordmark">ZEROSTRIKE</div>
        <div className="top-nav-subtitle">Historical replay</div>
      </div>

      <div className="top-nav-divider" />

      {/* Screen navigation */}
      <nav className="top-nav-links">
        <NavLink to="/dashboard" end className={({ isActive }) => `top-nav-link${isActive ? ' active' : ''}`}>Dashboard</NavLink>
        <NavLink to="/fleet"     className={({ isActive }) => `top-nav-link${isActive ? ' active' : ''}`}>Fleet</NavLink>
        <NavLink to="/predictions" className={({ isActive }) => `top-nav-link${isActive ? ' active' : ''}`}>Predictions</NavLink>
      </nav>

      <div className="top-nav-divider" />

      {/* System status pills */}
      <div className="top-nav-status-group">
        <div className="top-nav-status-item">
          <StatusIndicator status={isLive ? 'online' : 'critical'} />
          <span className="top-nav-status-pair"><span>ENGINE</span> <span className="top-nav-status-value">{isLive ? 'ONLINE' : 'OFFLINE'}</span></span>
        </div>
        <div className="top-nav-status-item">
          <StatusIndicator status="online" />
          <span className="top-nav-status-pair">
            <span>DRONES</span>
            <span className="top-nav-status-value">{assignedCount} / {fleet.length}</span>
          </span>
        </div>
        <div className="top-nav-status-item">
          <StatusIndicator status={threats.length > 0 ? 'warning' : 'online'} />
          <span className="top-nav-status-pair">
            <span>THREATS</span>
            <span
              className="top-nav-status-value"
              style={{ color: threats.length > 0 ? 'var(--orange)' : undefined }}
            >
              {threats.length} ACTIVE
            </span>
          </span>
        </div>
      </div>

      {/* Right cluster */}
      <div className="top-nav-right">
        <div className="alert-badge">
          <StatusIndicator status={alertCount > 0 ? 'warning' : 'online'} />
          {alertCount} CRITICAL
        </div>
        <div className="top-nav-divider" />
        <div style={{ display: 'flex', flexDirection: 'column', alignItems: 'flex-end', gap: 2 }}>
          <div className="system-clock">{formatDataTime(dataTime)}</div>
          <div className="system-date">{replayMode ? 'REPLAY' : 'HISTORICAL DATA'}</div>
        </div>
      </div>
    </header>
  );
}
