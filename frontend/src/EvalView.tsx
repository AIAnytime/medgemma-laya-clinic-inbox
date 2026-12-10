/* eslint-disable @typescript-eslint/no-explicit-any */
import { useEffect, useState } from 'react'
import { api } from './api'

const pct = (x: number | undefined) => (x == null ? '–' : `${Math.round(x * 100)}%`)
const ms = (x: number | undefined) => (x == null ? '–' : x >= 1000 ? `${(x / 1000).toFixed(1)} s` : `${Math.round(x)} ms`)
const URG = ['Routine', 'Soon', 'Same day', 'Emergency']

function best(rows: Record<string, any>, key: string, lower = false) {
  const vals = Object.values(rows).map((r: any) => r[key]).filter((v) => typeof v === 'number')
  return vals.length ? (lower ? Math.min(...vals) : Math.max(...vals)) : null
}

export function EvalView() {
  const [d, setD] = useState<any>(null)
  const [err, setErr] = useState<string | null>(null)
  useEffect(() => { api.evaluation().then(setD).catch((e) => setErr(String(e))) }, [])

  if (err) return <main className="audit"><h2>Evaluation</h2><p className="muted">No results yet. Run <code>backend/eval/compare.py</code>.</p></main>
  if (!d) return <main className="audit"><p className="muted">Loading…</p></main>

  const A = d.specialty
  const B = d.inbox
  const aBestAcc = best(A.models, 'accuracy')
  const aBestEce = best(A.models, 'ece', true)
  const order = ['Laya base', 'Laya medical fine-tune', 'Laya base + rules', 'Laya medical fine-tune + rules', 'MedGemma 2 E4B']
  const inboxModels = order.filter((m) => B.summary[m])

  return (
    <main className="audit evalv">
      <div className="audit-head"><h2>Evaluation</h2><span className="muted small">{d.hardware} · {d.generated_at.replace('T', ' ').replace('+00:00', ' UTC')}</span></div>
      <p className="muted small">
        Two System 1 decision models (base Laya and the medical fine-tune) and one System 2 LLM (MedGemma 2), on the same machine.
      </p>

      <section className="card evcard">
        <h3>1 · Medical specialty, the fine-tune's own task</h3>
        <p className="muted small">{A.dataset}, {A.n} notes, 40 specialties. Model card reports accuracy {pct(d.reported_by_model_card.test_accuracy)}, ECE {d.reported_by_model_card.test_ece}.</p>
        <table className="evtable">
          <thead><tr><th>Model</th><th>Accuracy</th><th>Macro F1</th><th>ECE ↓</th><th>Median latency</th><th>Distinct labels used</th></tr></thead>
          <tbody>
            {Object.entries(A.models).map(([name, r]: [string, any]) => (
              <tr key={name}>
                <td>{name}</td>
                <td className={r.accuracy === aBestAcc ? 'win' : ''}>{pct(r.accuracy)}</td>
                <td>{pct(r.macro_f1)}</td>
                <td className={r.ece === aBestEce ? 'win' : ''}>{r.ece.toFixed(3)}</td>
                <td>{ms(r.median_ms)}</td>
                <td>{r.distinct_predictions} / 40</td>
              </tr>
            ))}
          </tbody>
        </table>
        <h4>Same {A.subset.n}-note random subset, with MedGemma</h4>
        <table className="evtable">
          <thead><tr><th>Model</th><th>Accuracy</th><th>Median latency</th></tr></thead>
          <tbody>
            {Object.entries(A.subset.models).map(([name, r]: [string, any]) => (
              <tr key={name}><td>{name}</td><td>{pct(r.accuracy)}</td><td>{ms(r.median_ms)}</td></tr>
            ))}
          </tbody>
        </table>
        <p className="fine">{A.subset.note}.</p>
      </section>

      <section className="card evcard">
        <h3>2 · Inbox triage, the 10 synthetic messages</h3>
        <p className="muted small">{d.gold_note}</p>
        <table className="evtable">
          <thead><tr><th>Engine</th><th>Route</th><th>Urgency exact</th><th>Urgency ±1</th><th>Emergencies</th><th>Red flags</th><th>False flags</th><th>Specialty</th><th>Latency</th></tr></thead>
          <tbody>
            {inboxModels.map((name) => {
              const r = B.summary[name]
              return (
                <tr key={name}>
                  <td>{name}</td><td>{pct(r.route_accuracy)}</td><td>{pct(r.urgency_exact)}</td><td>{pct(r.urgency_within_1)}</td>
                  <td>{r.emergencies_caught}</td><td>{r.red_flags_caught ?? '–'}</td><td>{r.false_red_flags ?? '–'}</td>
                  <td>{r.specialty ?? '–'}</td><td>{ms(r.median_ms)}</td>
                </tr>
              )
            })}
          </tbody>
        </table>

        <h4>Per message</h4>
        <table className="evtable small-t">
          <thead>
            <tr><th>Message</th><th>Reference</th>{inboxModels.map((m) => <th key={m}>{m}</th>)}</tr>
          </thead>
          <tbody>
            {Object.entries(B.per_message).map(([mid, r]: [string, any]) => (
              <tr key={mid}>
                <td>{r.subject}</td>
                <td>{URG[r.gold.urgency]} · {r.gold.route}{r.gold.red_flag ? ' · flag' : ''}</td>
                {inboxModels.map((m) => {
                  const x = r[m]
                  if (!x) return <td key={m}>–</td>
                  const routeOk = x.route === r.gold.route
                  const urgOk = x.urgency === r.gold.urgency
                  return (
                    <td key={m}>
                      <span className={urgOk ? '' : 'miss'}>{URG[x.urgency] ?? '–'}</span>{' · '}
                      <span className={routeOk ? '' : 'miss'}>{x.route}</span>
                      {x.red_flag_p != null && <span className="muted"> · {pct(x.red_flag_p)}</span>}
                      {x.red_flag != null && x.red_flag && <span> · flag</span>}
                    </td>
                  )
                })}
              </tr>
            ))}
          </tbody>
        </table>
        <p className="fine">Red text = differs from the reference. Percent = model's red-flag probability (flag at ≥35%).</p>
      </section>
    </main>
  )
}
