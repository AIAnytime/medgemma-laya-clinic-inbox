import { useEffect, useState } from 'react'
import { api, type AuditEvent } from './api'

export function AuditView() {
  const [data, setData] = useState<{ chain_ok: boolean; events: AuditEvent[] } | null>(null)
  useEffect(() => {
    const load = () => api.audit().then(setData).catch(() => {})
    load()
    const t = setInterval(load, 3000)
    return () => clearInterval(t)
  }, [])

  return (
    <main className="audit">
      <div className="audit-head">
        <h2>Audit log</h2>
        {data && (
          <span className={`tag ${data.chain_ok ? 'ok' : 'flag'}`}>
            {data.chain_ok ? 'Hash chain intact' : 'Hash chain broken'}
          </span>
        )}
      </div>
      <p className="muted small">Append-only. Records who did what and when, by message ID. No message or chart text is stored here.</p>
      <div className="card">
        <table className="audit-table">
          <thead>
            <tr><th>#</th><th>Time (UTC)</th><th>Actor</th><th>Action</th><th>Item</th><th>Detail</th><th>Hash</th></tr>
          </thead>
          <tbody>
            {data?.events.map((e) => (
              <tr key={e.seq}>
                <td>{e.seq}</td>
                <td>{e.at.replace('T', ' ').replace('+00:00', '')}</td>
                <td>{e.actor}</td>
                <td>{e.action.replace(/_/g, ' ')}</td>
                <td>{e.message_id}</td>
                <td className="detail">{Object.entries(e.detail).map(([k, v]) => `${k}=${typeof v === 'object' ? JSON.stringify(v) : v}`).join('  ')}</td>
                <td className="mono">{e.hash.slice(0, 10)}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    </main>
  )
}
