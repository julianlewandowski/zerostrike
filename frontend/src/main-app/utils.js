// "2020-08-16T18:00:00Z" → "AUG 16 2020 18:00 UTC"
export function formatDataTime(iso) {
  if (!iso) return '—';
  const d = new Date(iso);
  const month = d.toLocaleString('en-US', { month: 'short', timeZone: 'UTC' }).toUpperCase();
  const pad = (n) => String(n).padStart(2, '0');
  return `${month} ${d.getUTCDate()} ${d.getUTCFullYear()} ${pad(d.getUTCHours())}:${pad(d.getUTCMinutes())} UTC`;
}
