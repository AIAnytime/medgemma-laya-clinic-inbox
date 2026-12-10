import { useEffect, useState } from 'react'
import { api, type Item, type Sourced, type Status } from './api'
import { ROUTE_LABEL, URGENCY } from './App'

const STEP_LABEL: Record<string, string> = {
  triage: 'Triage', chart_review: 'Chart review', draft: 'Draft', verify: 'Checks',
}

const pct = (x: number) => `${Math.round(x * 100)}%`

function Sources({ sources, onHighlight }: { sources: string[]; onHighlight: (id: string | null) => void }) {
  if (!sources.length) return null
  return (
    <span className="sources">
      {sources.map((s) => {
        const id = s.replace(/[[\]\s]/g, '')
        return (
          <button
            key={id}
            className="src-chip"
            onMouseEnter={() => onHighlight(id)}
            onMouseLeave={() => onHighlight(null)}
            onClick={() => document.getElementById(`src-${id}`)?.scrollIntoView({ block: 'center', behavior: 'smooth' })}
          >
            {id}
          </button>
        )
      })}
    </span>
  )
}

function SourcedList({ items, onHighlight }: { items: Sourced[]; onHighlight: (id: string | null) => void }) {
  return (
    <ul className="sourced">
      {items.map((k, i) => (
        <li key={i}>{k.text} <Sources sources={k.sources} onHighlight={onHighlight} /></li>
      ))}
    </ul>
  )
}

function Bars({ probs }: { probs: Record<string, number> }) {
  return (
    <div className="bars">
      {Object.entries(probs).map(([k, v]) => (
        <div className="bar-row" key={k}>
          <span className="bar-label">{k}</span>
          <span className="bar"><span style={{ width: pct(v) }} /></span>
          <span className="bar-val">{pct(v)}</span>
        </div>
      ))}
    </div>
  )
}

export function Assist({ item, status, onHighlight, onDone }: {
  item: Item
  status: Status
  onHighlight: (id: string | null) => void
  onDone: () => void
}) {
  const { triage: t, chart_review: cr, draft, verification: v, decision } = item
  const [reply, setReply] = useState(draft?.reply_to_patient ?? '')
  const [route, setRoute] = useState(t?.route.choice ?? 'physician')
  const [note, setNote] = useState('')
  const [busy, setBusy] = useState(false)
  const [err, setErr] = useState<string | null>(null)
  const [showProbs, setShowProbs] = useState(false)

  useEffect(() => { if (draft) setReply(draft.reply_to_patient) }, [draft?.reply_to_patient]) // eslint-disable-line
  useEffect(() => { if (t) setRoute(t.route.choice) }, [t?.route.choice]) // eslint-disable-line

  const ready = status.state === 'awaiting_review'
  const edited = draft ? reply.trim() !== draft.reply_to_patient.trim() : false

  async function submit(action: 'approve' | 'reject') {
    setBusy(true); setErr(null)
    try {
      await api.decide(item.message.id, {
        action: action === 'approve' && edited ? 'edit' : action,
        final_reply: action === 'reject' ? undefined : reply,
        route, note: note || undefined,
      })
      onDone()
    } catch (e) {
      setErr(String(e))
    } finally {
      setBusy(false)
    }
  }


  return (
    <aside className="assist">
      {status.state === 'error' && (
        <div className="card notice error">
          <strong>Could not prepare this item.</strong>
          <p className="small">{status.error}</p>
          <button className="btn" onClick={() => api.retry(item.message.id).then(onDone)}>Try again</button>
        </div>
      )}

      {t && (
        <section className="card">
          <div className="card-head">
            <h3>Triage</h3>
            <span className="engine">{t.model.includes('medical') ? 'Laya medical fine-tune' : 'Laya'} · {t.latency_ms} ms</span>
          </div>
          <dl className="facts">
            <dt>Urgency</dt>
            <dd><span className={`tag u${t.urgency.level}`}>{URGENCY[t.urgency.level]}</span></dd>
            <dt>Route to</dt>
            <dd>
              {ROUTE_LABEL[t.route.choice]}
              {t.route.model_choice !== t.route.choice && <span className="muted small"> (model said {ROUTE_LABEL[t.route.model_choice]}, raised for red flag)</span>}
            </dd>
            <dt>Red flag</dt>
            <dd>
              {t.red_flag.flag ? <span className="tag flag">Yes</span> : <span className="muted">None detected</span>}
              <div className="small muted">
                Model {pct(t.red_flag.probability)}
                {t.red_flag.rule_hits.length > 0 && <> · Rules: {t.red_flag.rule_hits.join(', ')}</>}
              </div>
            </dd>
          </dl>
          {t.review_reasons.length > 0 && (
            <p className="small review-note">Check carefully: {t.review_reasons.join('; ')}.</p>
          )}
          <button className="link small" onClick={() => setShowProbs(!showProbs)}>
            {showProbs ? 'Hide' : 'Show'} model probabilities
          </button>
          {showProbs && (
            <div className="probs">
              <Bars probs={t.urgency.probabilities} />
              <Bars probs={t.route.probabilities} />
              <p className="fine">
              {t.calibrated
                ? 'Calibrated during fine-tuning on specialty data, not on inbox triage. Treat as rankings.'
                : 'Probabilities are uncalibrated. Use them to compare options, not as risk estimates.'}
            </p>
            </div>
          )}
        </section>
      )}

      {cr && (
        <section className="card">
          <div className="card-head">
            <h3>Chart review</h3>
            <span className="engine">MedGemma</span>
          </div>
          <SourcedList items={cr.key_points} onHighlight={onHighlight} />
          {cr.concerns.length > 0 && (
            <>
              <h4>Concerns</h4>
              <ul className="plain-list">{cr.concerns.map((c, i) => <li key={i}>{c}</li>)}</ul>
            </>
          )}
          {cr.missing_information.length > 0 && (
            <>
              <h4>Not in chart</h4>
              <ul className="plain-list muted">{cr.missing_information.map((c, i) => <li key={i}>{c}</li>)}</ul>
            </>
          )}
        </section>
      )}

      {draft && (
        <section className="card">
          <div className="card-head">
            <h3>Suggested actions</h3>
            <span className="engine">MedGemma</span>
          </div>
          {draft.suggested_actions.length ? <SourcedList items={draft.suggested_actions} onHighlight={onHighlight} />
            : <p className="muted small">None suggested.</p>}
          <p className="small muted rationale">{draft.rationale}</p>
        </section>
      )}

      {v && (
        <section className={`card checks ${v.passed ? 'pass' : 'warn'}`}>
          <div className="card-head">
            <h3>Checks</h3>
            <span className="engine">Citations + Laya</span>
          </div>
          {v.passed ? <p className="small">Citations resolve to the chart. Laya and MedGemma agree on route and urgency.</p> : (
            <ul className="plain-list small">{v.issues.map((x, i) => <li key={i}>{x}</li>)}</ul>
          )}
          <p className="fine">
            Laya grounding (uncalibrated, not enforced): supported by chart {pct(v.laya.supported_probability)},
            medication or care-delay advice {pct(v.laya.unsafe_advice_probability)}.
          </p>
        </section>
      )}

      {draft && !decision && (
        <section className="card reply">
          <div className="card-head">
            <h3>Reply to patient</h3>
            <span className="engine">{draft.reply_source === 'safety template' ? 'Safety template' : 'Draft'}{edited ? ' · edited' : ''}</span>
          </div>
          <textarea value={reply} onChange={(e) => setReply(e.target.value)} rows={8} disabled={!ready || busy} />
          {draft.reply_source === 'safety template' && (
            <p className="fine">Red flag found, so the standard safety reply replaced the model's draft. Call the patient as well.</p>
          )}
          <div className="decision-row">
            <label className="field inline">
              <span>Route</span>
              <select value={route} onChange={(e) => setRoute(e.target.value)} disabled={!ready || busy}>
                {Object.entries(ROUTE_LABEL).map(([k, l]) => <option key={k} value={k}>{l}</option>)}
              </select>
            </label>
            <input className="note" placeholder="Note for the chart (optional)" value={note} onChange={(e) => setNote(e.target.value)} disabled={!ready || busy} />
          </div>
          {err && <p className="small error-text">{err}</p>}
          <div className="actions">
            <button className="btn" onClick={() => submit('reject')} disabled={!ready || busy}>Reject draft</button>
            <button className="btn primary" onClick={() => submit('approve')} disabled={!ready || busy}>
              {edited ? 'Approve with edits' : 'Approve'}
            </button>
          </div>
        </section>
      )}

      {decision && (
        <section className="card done-card">
          <h3>{decision.action === 'reject' ? 'Draft rejected' : decision.edited ? 'Approved with edits' : 'Approved'}</h3>
          <p className="small muted">By {decision.clinician} · routed to {ROUTE_LABEL[decision.route ?? ''] ?? decision.route}</p>
          {decision.final_reply && <p className="final-reply">{decision.final_reply}</p>}
          {decision.note && <p className="small">Note: {decision.note}</p>}
          <p className="fine">Placed in the outbox. Nothing is sent to the patient from this prototype.</p>
        </section>
      )}

      {item.provenance.length > 0 && (
        <details className="provenance">
          <summary>Provenance</summary>
          <ul>
            {item.provenance.map((p, i) => (
              <li key={i}>
                {STEP_LABEL[p.step] ?? p.step}: {p.engine}{p.model ? ` (${p.model})` : ''}
                {p.seconds != null && ` · ${p.seconds}s`}{p.ms != null && ` · ${p.ms} ms`}
              </li>
            ))}
          </ul>
        </details>
      )}
    </aside>
  )
}
