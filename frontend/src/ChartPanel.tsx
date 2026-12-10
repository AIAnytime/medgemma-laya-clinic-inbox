import type { Item } from './api'
import { fmtTime } from './App'

function Cell({ id, highlight, children }: { id: string; highlight: string | null; children: React.ReactNode }) {
  return (
    <li id={`src-${id}`} className={`chart-item ${highlight === id ? 'hl' : ''}`}>
      <span className="src-id">{id}</span>
      <span>{children}</span>
    </li>
  )
}

export function ChartPanel({ item, highlight }: { item: Item; highlight: string | null }) {
  const { message: m, patient: p } = item
  const allergyAlert = p.allergies.filter((a) => !/no known/i.test(a.text))

  return (
    <section className="chart">
      <div className="patient-banner">
        <div>
          <div className="pt-name">{p.name}</div>
          <div className="muted">
            {p.age} y · {p.sex} · DOB {p.dob} · MRN {p.mrn} · PCP {p.pcp}
          </div>
        </div>
        <div className={`allergy ${allergyAlert.length ? 'has' : ''}`}>
          Allergies: {allergyAlert.length ? allergyAlert.map((a) => a.text).join('; ') : 'NKDA'}
        </div>
      </div>

      <article className="card message">
        <div className="msg-head">
          <span className="tag plain">{m.channel}</span>
          <span className="muted">{fmtTime(m.received_at)}</span>
        </div>
        <h2>{m.subject}</h2>
        <p className="msg-body">{m.body}</p>
      </article>

      <div className="card chart-card">
        <h3>Problems</h3>
        <ul>{p.problems.map((x) => <Cell key={x.id} id={x.id} highlight={highlight}>{x.text}</Cell>)}</ul>

        <h3>Medications</h3>
        <ul>
          {p.meds.length ? p.meds.map((x) => <Cell key={x.id} id={x.id} highlight={highlight}>{x.text}</Cell>)
            : <li className="muted">None on file</li>}
        </ul>

        <h3>Allergies</h3>
        <ul>{p.allergies.map((x) => <Cell key={x.id} id={x.id} highlight={highlight}>{x.text}</Cell>)}</ul>

        <h3>Labs</h3>
        {p.labs.length ? (
          <table className="labs">
            <thead><tr><th></th><th>Test</th><th>Result</th><th>Date</th></tr></thead>
            <tbody>
              {p.labs.map((l) => (
                <tr key={l.id} id={`src-${l.id}`} className={highlight === l.id ? 'hl' : ''}>
                  <td><span className="src-id">{l.id}</span></td>
                  <td>{l.name}</td>
                  <td className={l.flag ? 'abn' : ''}>{l.value} {l.unit} {l.flag && <b>{l.flag}</b>}</td>
                  <td className="muted">{l.date}</td>
                </tr>
              ))}
            </tbody>
          </table>
        ) : <p className="muted">None on file</p>}

        <h3>Notes</h3>
        <ul>
          {p.notes.map((n) => (
            <Cell key={n.id} id={n.id} highlight={highlight}>
              <span className="muted">{n.date}</span> {n.text}
            </Cell>
          ))}
        </ul>
      </div>
    </section>
  )
}
