import { useCallback, useEffect, useState } from 'react'
import { api, setUser, type Health, type InboxRow, type Item } from './api'
import { AgentFlow } from './AgentFlow'
import { AuditView } from './AuditView'
import { EvalView } from './EvalView'
import { Assist } from './Assist'
import { ChartPanel } from './ChartPanel'
import { Composer } from './Composer'

const URGENCY = ['Routine', 'Soon', 'Same day', 'Emergency']
const ROUTE_LABEL: Record<string, string> = {
  physician: 'Physician', nurse: 'Nurse', refill: 'Refill', scheduling: 'Scheduling', billing: 'Billing',
}
export { ROUTE_LABEL, URGENCY }

const STATE_LABEL: Record<string, string> = {
  waiting: 'Waiting', queued: 'Queued', running: 'Preparing', awaiting_review: 'Ready for review',
  completed: 'Done', error: 'Error',
}

function fmtTime(iso: string) {
  const d = new Date(iso)
  return d.toLocaleString('en-US', { month: 'short', day: 'numeric', hour: 'numeric', minute: '2-digit' })
}
export { fmtTime }

function SignIn({ onDone }: { onDone: (name: string) => void }) {
  const [name, setName] = useState('Dr. A. Patel')
  return (
    <div className="signin">
      <form
        className="card signin-card"
        onSubmit={(e) => { e.preventDefault(); if (name.trim()) onDone(name.trim()) }}
      >
        <h1>Clinic Inbox</h1>
        <p className="muted">Runs on this workstation. Synthetic patients only.</p>
        <label className="field">
          <span>Clinician</span>
          <input value={name} onChange={(e) => setName(e.target.value)} autoFocus />
        </label>
        <button className="btn primary" type="submit">Sign in</button>
        <p className="fine">Development sign-in. Production needs SSO with MFA.</p>
      </form>
    </div>
  )
}

function PanelIcon({ side, open }: { side: 'left' | 'right'; open: boolean }) {
  const x = side === 'left' ? 6 : 10
  return (
    <svg width="16" height="16" viewBox="0 0 16 16" fill="none" aria-hidden="true">
      <rect x="1.5" y="2.5" width="13" height="11" rx="1.5" stroke="currentColor" />
      <line x1={x} y1="2.5" x2={x} y2="13.5" stroke="currentColor" />
      {open && <rect x={side === 'left' ? 2 : 10.5} y="3" width="3.5" height="10" fill="currentColor" opacity="0.25" />}
    </svg>
  )
}

export default function App() {
  const [user, setUserState] = useState<string | null>(null)
  const [rows, setRows] = useState<InboxRow[]>([])
  const [boot, setBoot] = useState<Health['boot'] | null>(null)
  const [leftOpen, setLeftOpen] = useState(true)
  const [rightOpen, setRightOpen] = useState(true)
  const [selected, setSelected] = useState<string | null>(null)
  const [item, setItem] = useState<Item | null>(null)
  const [view, setView] = useState<'inbox' | 'eval' | 'audit'>('inbox')
  const [highlight, setHighlight] = useState<string | null>(null)
  const [filter, setFilter] = useState<'open' | 'all'>('open')
  const [composing, setComposing] = useState(false)

  const refreshInbox = useCallback(async () => {
    try {
      const r = await api.inbox()
      setRows(r.items)
      setBoot(r.boot)
    } catch { /* backend not up yet */ }
  }, [])

  useEffect(() => {
    if (!user) return
    refreshInbox()
    const a = setInterval(refreshInbox, 2000)
    return () => clearInterval(a)
  }, [user, refreshInbox])

  const loadItem = useCallback(async (id: string, opened = false) => {
    const it = await api.item(id, opened)
    setItem((prev) => (prev && prev.message.id !== id && !opened ? prev : it))
  }, [])

  useEffect(() => {
    if (!selected) return
    loadItem(selected, true)
    api.prioritize(selected).catch(() => {})
  }, [selected, loadItem])

  // Keep polling the open item until the pipeline is done with it.
  const row = rows.find((r) => r.id === selected)
  const rowState = row?.status.state
  useEffect(() => {
    if (!selected) return
    loadItem(selected)
  }, [selected, rowState, row?.status.step, loadItem])

  if (!user) return <SignIn onDone={(n) => { setUser(n); setUserState(n) }} />

  const visible = rows.filter((r) => filter === 'all' || r.status.state !== 'completed')
  const openCount = rows.filter((r) => r.status.state !== 'completed').length

  return (
    <div className="app">
      <header className="topbar">
        <button
          className="icon-btn"
          onClick={() => setLeftOpen(!leftOpen)}
          aria-label={leftOpen ? 'Collapse inbox' : 'Expand inbox'}
          title={leftOpen ? 'Collapse inbox' : 'Expand inbox'}
          disabled={view !== 'inbox'}
        >
          <PanelIcon side="left" open={leftOpen} />
        </button>
        <div className="brand">Clinic Inbox</div>
        <nav className="tabs">
          <button className={view === 'inbox' ? 'active' : ''} onClick={() => setView('inbox')}>Inbox</button>
          <button className={view === 'eval' ? 'active' : ''} onClick={() => setView('eval')}>Evaluation</button>
          <button className={view === 'audit' ? 'active' : ''} onClick={() => setView('audit')}>Audit log</button>
        </nav>
        <div className="user">{user}</div>
        <button
          className="icon-btn"
          onClick={() => setRightOpen(!rightOpen)}
          aria-label={rightOpen ? 'Collapse assistant panel' : 'Expand assistant panel'}
          title={rightOpen ? 'Collapse assistant panel' : 'Expand assistant panel'}
          disabled={view !== 'inbox'}
        >
          <PanelIcon side="right" open={rightOpen} />
        </button>
      </header>

      {composing && (
        <Composer
          onClose={() => setComposing(false)}
          onSent={(id) => { setComposing(false); setView('inbox'); setLeftOpen(true); refreshInbox().then(() => setSelected(id)) }}
        />
      )}
      {view === 'eval' ? (
        <EvalView />
      ) : view === 'audit' ? (
        <AuditView />
      ) : (
        <main className={`layout ${leftOpen ? '' : 'no-left'} ${rightOpen ? '' : 'no-right'}`}>
          {leftOpen && <section className="worklist">
            <div className="worklist-head">
              <div>
                <strong>Inbox</strong> <span className="muted">{openCount} open</span>
              </div>
              <div className="worklist-tools">
                <button className="btn small-btn" onClick={() => setComposing(true)} title="Simulate a patient message arriving">+ New message</button>
                <select value={filter} onChange={(e) => setFilter(e.target.value as 'open' | 'all')}>
                  <option value="open">Open</option>
                  <option value="all">All</option>
                </select>
              </div>
            </div>
            {boot && boot.stage !== 'ready' && (
              <div className={`boot ${boot.stage === 'error' ? 'error' : ''}`}>
                {boot.stage === 'error' ? `Startup failed: ${boot.error}` : `${boot.stage}…`}
              </div>
            )}
            <ul>
              {visible.map((r) => (
                <li
                  key={r.id}
                  className={`row ${selected === r.id ? 'selected' : ''} ${r.status.state === 'completed' ? 'done' : ''}`}
                  onClick={() => setSelected(r.id)}
                >
                  <div className="row-top">
                    <span className="row-name">{r.patient.name}{r.live && <span className="tag live">New</span>}</span>
                    <span className="row-time">{fmtTime(r.received_at)}</span>
                  </div>
                  <div className="row-subject">{r.subject}</div>
                  <div className="row-meta">
                    {r.triage ? (
                      <>
                        <span className={`tag u${r.triage.urgency}`}>{URGENCY[r.triage.urgency]}</span>
                        {r.triage.red_flag && <span className="tag flag">Red flag</span>}
                        <span className="tag plain">{ROUTE_LABEL[r.triage.route]}</span>
                      </>
                    ) : (
                      <span className="tag plain">Not triaged</span>
                    )}
                    <span className={`row-state s-${r.status.state}`}>
                      {r.status.state === 'running' && r.status.step ? `Preparing: ${r.status.step.replace('_', ' ')}` : STATE_LABEL[r.status.state]}
                    </span>
                  </div>
                </li>
              ))}
            </ul>
          </section>}

          <div className="detail">
            <AgentFlow item={item && selected ? item : null} status={row?.status ?? item?.status ?? null} rows={rows} />
            {item && selected ? (
              <div className="detail-body">
                <ChartPanel item={item} highlight={highlight} />
                {rightOpen && <Assist
                  key={item.message.id}
                  item={item}
                  status={row?.status ?? item.status}
                  onHighlight={setHighlight}
                  onDone={() => { refreshInbox(); loadItem(item.message.id) }}
                />}
              </div>
            ) : (
              <section className="empty">
                <p>Select a message to follow it through the agents.</p>
                <p className="muted">The inbox is sorted by red flags, then urgency, then time received.</p>
              </section>
            )}
          </div>
        </main>
      )}
    </div>
  )
}
