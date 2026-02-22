// Extended drone data with telemetry history for the Fleet screen.
// History arrays: 13 points, t=0 (2h ago) → t=120 (now), 10-min intervals.
// 5 drones matching engine depot locations (engine/app/engine/routing.py).

function genBatterySeries(current, status) {
  const start = status === 'deployed'
    ? Math.min(100, current + 22)
    : status === 'warning'
      ? Math.min(100, current + 35)
      : Math.min(100, current + 1);

  const drain = (start - current) / 12;

  return Array.from({ length: 13 }, (_, i) => ({
    t: i * 10,
    v: Math.round(Math.min(100, Math.max(0,
      start - drain * i + (Math.random() - 0.5) * 1.8
    ))),
  }));
}

function genAltSeries(base, active) {
  return Array.from({ length: 13 }, (_, i) => ({
    t: i * 10,
    v: active ? Math.round(Math.max(30, base + (Math.random() - 0.5) * 80)) : 0,
  }));
}

function genSpeedSeries(base, active) {
  return Array.from({ length: 13 }, (_, i) => ({
    t: i * 10,
    v: active ? Math.round(Math.max(0, base + (Math.random() - 0.5) * 10)) : 0,
  }));
}

export const DRONES_DETAIL = [
  {
    id: 'ZS-01',
    lat: 38.67, lng: -121.40,            // McClellan Air Tanker Base
    status: 'deployed',
    battery: 78,
    mission: 'SEED-ZONE-A',
    altitude: 285,
    speed: 18,
    heading: 'NNE',
    payloadPct: 62,
    flightTime: '04:23:12',
    batteryHistory: genBatterySeries(78, 'deployed'),
    altHistory:     genAltSeries(285, true),
    speedHistory:   genSpeedSeries(18, true),
  },
  {
    id: 'ZS-02',
    lat: 37.41, lng: -122.05,            // Moffett Federal Airfield
    status: 'deployed',
    battery: 65,
    mission: 'SEED-ZONE-B',
    altitude: 312,
    speed: 22,
    heading: 'NW',
    payloadPct: 45,
    flightTime: '05:11:38',
    batteryHistory: genBatterySeries(65, 'deployed'),
    altHistory:     genAltSeries(312, true),
    speedHistory:   genSpeedSeries(22, true),
  },
  {
    id: 'ZS-03',
    lat: 39.13, lng: -123.20,            // Ukiah Airport
    status: 'standby',
    battery: 100,
    mission: 'STANDBY',
    altitude: 0,
    speed: 0,
    heading: '---',
    payloadPct: 100,
    flightTime: '00:00:00',
    batteryHistory: genBatterySeries(100, 'standby'),
    altHistory:     genAltSeries(0, false),
    speedHistory:   genSpeedSeries(0, false),
  },
  {
    id: 'ZS-04',
    lat: 36.77, lng: -119.72,            // Fresno Yosemite Intl
    status: 'warning',
    battery: 22,
    mission: 'RTB — LOW BATT',
    altitude: 148,
    speed: 30,
    heading: 'SSW',
    payloadPct: 8,
    flightTime: '06:44:02',
    batteryHistory: genBatterySeries(22, 'warning'),
    altHistory:     genAltSeries(148, true),
    speedHistory:   genSpeedSeries(30, true),
  },
  {
    id: 'ZS-05',
    lat: 35.43, lng: -119.05,            // Bakersfield Meadows
    status: 'standby',
    battery: 95,
    mission: 'STANDBY',
    altitude: 0,
    speed: 0,
    heading: '---',
    payloadPct: 100,
    flightTime: '00:00:00',
    batteryHistory: genBatterySeries(95, 'standby'),
    altHistory:     genAltSeries(0, false),
    speedHistory:   genSpeedSeries(0, false),
  },
];
