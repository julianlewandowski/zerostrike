import StatusIndicator from '../hud/StatusIndicator';

function formatEta(minutes) {
  if (minutes <= 0) return '—';
  const h = Math.floor(minutes / 60);
  const m = minutes % 60;
  return h > 0 ? `${h}h ${m}m` : `${m}m`;
}

function etaClass(minutes) {
  if (minutes <= 60)  return 'urgent';
  if (minutes <= 120) return 'soon';
  return '';
}

const COLUMNS = [
  { key: 'id',             label: 'Cell',          sortable: false },
  { key: 'zone',           label: 'Zone',          sortable: false },
  { key: 'severity',       label: 'Severity',      sortable: true  },
  { key: 'priority',       label: 'Priority',      sortable: false },
  { key: 'priorityScore',  label: 'Score',         sortable: true  },
  { key: 'etaMin',         label: 'Storm in',      sortable: true  },
  { key: 'dryLightning',   label: 'Dry lightning', sortable: true  },
  { key: 'recommendation', label: 'Action',        sortable: false },
  { key: 'status',         label: 'Status',        sortable: false },
];

export default function PredictionTable({ data, sortKey, sortDir, onSort }) {
  return (
    <div className="pred-table-wrap">
      <table className="pred-table">
        <thead>
          <tr>
            {COLUMNS.map((col) => (
              <th
                key={col.key}
                className={[
                  col.sortable ? 'sortable' : '',
                  sortKey === col.key ? 'sort-active' : '',
                ].join(' ')}
                onClick={() => col.sortable && onSort(col.key)}
              >
                {col.label}
                {col.sortable && (
                  <span className={`sort-icon ${sortKey === col.key ? 'active' : ''}`}>
                    {sortKey === col.key ? (sortDir === 'asc' ? '▲' : '▼') : '⇅'}
                  </span>
                )}
              </th>
            ))}
          </tr>
        </thead>
        <tbody>
          {data.map((p) => (
            <tr key={p.id} className={p.priority}>
              <td><span className="pred-id">{p.id}</span></td>
              <td>
                <div style={{ color: 'var(--text-primary)', fontSize: 11 }}>{p.zone}</div>
                <div style={{ color: 'var(--text-dim)', fontSize: 9, marginTop: 1 }}>{p.coords}</div>
              </td>
              <td><span className={`pred-prob ${p.priority}`}>{p.severity}%</span></td>
              <td><span className={`risk-badge ${p.priority}`}>{p.priority.toUpperCase()}</span></td>
              <td><span className="pred-eta">{p.priorityScore.toFixed(3)}</span></td>
              <td><span className={`pred-eta ${etaClass(p.etaMin)}`}>{formatEta(p.etaMin)}</span></td>
              <td><span className="pred-eta">{p.dryLightning}%</span></td>
              <td><span className={`rec-badge ${p.recommendation}`}>{p.recommendation}</span></td>
              <td>
                <div className={`pred-status ${p.status}`}>
                  <StatusIndicator status={p.status === 'assigned' ? 'online' : 'standby'} />
                  {p.status === 'assigned' ? 'DRONE ASSIGNED' : 'ACTIVE'}
                </div>
              </td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}
