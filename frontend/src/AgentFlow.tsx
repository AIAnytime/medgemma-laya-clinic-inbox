import type { InboxRow, Item, Status } from './api'
import { ROUTE_LABEL, URGENCY } from './App'

/* Live view of the LangGraph flow. One component, two modes:
   - item: where the selected message is in the graph, with each agent's result
   - system: whole-inbox counts per agent, particles on edges where work is running */

type NodeId = 'inbox' | 'laya' | 'chart_review' | 'draft' | 'verify' | 'clinician'
type NodeState = 'idle' | 'active' | 'done' | 'skipped' | 'waiting' | 'flag' | 'error'

const W = 1100
const NODE_W = 132
const NODE_H = 78
const Y = 92
const X: Record<NodeId, number> = {
  inbox: 14, laya: 202, chart_review: 390, draft: 578, verify: 766, clinician: 954,
}
const ORDER: NodeId[] = ['inbox', 'laya', 'chart_review', 'draft', 'verify', 'clinician']

const META: Record<NodeId, { title: string; agent: string }> = {
  inbox: { title: 'Inbox', agent: 'Message' },
  laya: { title: 'Triage', agent: 'Laya' },
  chart_review: { title: 'Chart review', agent: 'MedGemma 2' },
  draft: { title: 'Draft', agent: 'MedGemma 2' },
  verify: { title: 'Checks', agent: 'Rules + Laya' },
  clinician: { title: 'Clinician', agent: 'Human review' },
}

type EdgeId = 'inbox-laya' | 'laya-chart_review' | 'chart_review-draft' | 'laya-draft' | 'draft-verify' | 'verify-clinician'

const cx = (n: NodeId) => X[n] + NODE_W / 2
const right = (n: NodeId) => X[n] + NODE_W
const midY = Y + NODE_H / 2

const EDGES: Record<EdgeId, { d: string; label?: string; lx?: number; ly?: number }> = {
  'inbox-laya': { d: `M ${right('inbox')} ${midY} L ${X.laya} ${midY}` },
  'laya-chart_review': { d: `M ${right('laya')} ${midY} L ${X.chart_review} ${midY}`, label: 'clinical', lx: (right('laya') + X.chart_review) / 2, ly: midY + 18 },
  'chart_review-draft': { d: `M ${right('chart_review')} ${midY} L ${X.draft} ${midY}` },
  'laya-draft': {
    d: `M ${cx('laya')} ${Y} C ${cx('laya')} ${Y - 62}, ${cx('draft')} ${Y - 62}, ${cx('draft')} ${Y}`,
    label: 'admin', lx: cx('chart_review'), ly: Y - 50,
  },
  'draft-verify': { d: `M ${right('draft')} ${midY} L ${X.verify} ${midY}` },
  'verify-clinician': { d: `M ${right('verify')} ${midY} L ${X.clinician} ${midY}` },
}

function Icon({ id }: { id: NodeId }) {
  const p = { fill: 'none', stroke: 'currentColor', strokeWidth: 1.5, strokeLinecap: 'round' as const, strokeLinejoin: 'round' as const }
  switch (id) {
    case 'inbox': return <g {...p}><rect x="1" y="3" width="14" height="10" rx="1.5" /><path d="M1.5 4l6.5 5 6.5-5" /></g>
    case 'laya': return <g {...p}><path d="M9 1L3 9h5l-1 6 6-8H8l1-6z" /></g>
    case 'chart_review': return <g {...p}><rect x="2" y="1" width="10" height="13" rx="1.5" /><path d="M5 5h4M5 8h3" /><circle cx="11.5" cy="11.5" r="2.5" /><path d="M13.3 13.3L15 15" /></g>
    case 'draft': return <g {...p}><path d="M3 13l1-3.5L11.5 2l2.5 2.5L6.5 12 3 13z" /><path d="M10 3.5l2.5 2.5" /></g>
    case 'verify': return <g {...p}><path d="M8 1l6 2.5v4c0 3.5-2.6 6.2-6 7.5-3.4-1.3-6-4-6-7.5v-4L8 1z" /><path d="M5.5 8l2 2 3-3.5" /></g>
    case 'clinician': return <g {...p}><circle cx="8" cy="5" r="3" /><path d="M2.5 15c.5-3 2.8-4.5 5.5-4.5s5 1.5 5.5 4.5" /></g>
  }
}

type View = {
  nodes: Record<NodeId, { state: NodeState; line: string; sub?: string }>
  edges: Partial<Record<EdgeId, 'flow' | 'done' | 'idle' | 'off'>>
}

const isAdmin = (t: Item['triage'] | InboxRow['triage']) => {
  if (!t) return false
  const route = 'choice' in (t.route as object) ? (t.route as { choice: string }).choice : (t.route as unknown as string)
  const flag = typeof t.red_flag === 'boolean' ? t.red_flag : t.red_flag.flag
  return !flag && (route === 'scheduling' || route === 'billing')
}

function itemView(item: Item, status: Status): View {
  const t = item.triage
  const admin = isAdmin(t)
  const path: NodeId[] = admin ? ['inbox', 'laya', 'draft', 'verify', 'clinician'] : ORDER
  const prov = Object.fromEntries(item.provenance.map((p) => [p.step, p]))

  // How far the item has got along its path.
  let reached = 1 // inbox + laya are done once triage exists
  let activeNode: NodeId | null = null
  if (status.state === 'running' && status.step) {
    activeNode = status.step === 'triage' ? 'laya' : status.step === 'clinician_review' ? 'clinician' : (status.step as NodeId)
    reached = path.indexOf(activeNode) - 1
  } else if (status.state === 'awaiting_review') {
    reached = path.length - 2
    activeNode = 'clinician'
  } else if (status.state === 'completed') {
    reached = path.length - 1
  } else if (!t) {
    reached = 0
  }

  const nodes = {} as View['nodes']
  for (const id of ORDER) {
    const idx = path.indexOf(id)
    let state: NodeState = idx === -1 ? 'skipped' : idx <= reached ? 'done' : id === activeNode ? 'active' : 'idle'
    if (id === 'clinician' && status.state === 'awaiting_review') state = 'waiting'
    if (status.state === 'error' && id === activeNode) state = 'error'
    nodes[id] = { state, line: '' }
  }

  const secs = (s: string) => (prov[s]?.seconds != null ? ` · ${prov[s].seconds}s` : undefined)
  nodes.chart_review.sub = secs('chart_review')
  nodes.draft.sub = secs('draft')
  if (t) nodes.laya.sub = `${t.model.includes('medical') ? ' FT' : ''} · ${t.latency_ms} ms`
  nodes.inbox.line = item.message.channel
  if (t) {
    nodes.laya.line = `${URGENCY[t.urgency.level]} · ${ROUTE_LABEL[t.route.choice]}`
    if (t.red_flag.flag) nodes.laya.state = nodes.laya.state === 'done' ? 'flag' : nodes.laya.state
  } else nodes.laya.line = 'Waiting'
  nodes.chart_review.line = admin ? 'Skipped (admin)' : item.chart_review
    ? `${item.chart_review.key_points.length} facts cited` : nodes.chart_review.state === 'active' ? 'Reading chart…' : 'Pending'
  nodes.draft.line = item.draft
    ? `${item.draft.reply_source === 'safety template' ? 'Safety reply' : 'Reply'} + ${item.draft.suggested_actions.length} action${item.draft.suggested_actions.length === 1 ? '' : 's'}`
    : nodes.draft.state === 'active' ? 'Writing…' : 'Pending'
  if (item.verification) {
    nodes.verify.line = item.verification.passed ? 'Passed' : `${item.verification.issues.length} to check`
    if (!item.verification.passed && nodes.verify.state === 'done') nodes.verify.state = 'flag'
  } else nodes.verify.line = nodes.verify.state === 'active' ? 'Checking…' : 'Pending'
  nodes.clinician.line = item.decision
    ? (item.decision.action === 'reject' ? 'Rejected' : item.decision.edited ? 'Approved, edited' : 'Approved')
    : status.state === 'awaiting_review' ? 'Your decision' : 'Pending'

  const edgeFor = (a: NodeId, b: NodeId): EdgeId => (a === 'laya' && b === 'draft' ? 'laya-draft' : (`${a}-${b}` as EdgeId))
  const edges: View['edges'] = { 'laya-chart_review': 'idle', 'chart_review-draft': 'idle', 'laya-draft': 'idle' }
  if (admin) { edges['laya-chart_review'] = 'off'; edges['chart_review-draft'] = 'off' } else edges['laya-draft'] = 'off'
  for (let i = 0; i < path.length - 1; i++) {
    const e = edgeFor(path[i], path[i + 1])
    const target = nodes[path[i + 1]].state
    edges[e] = target === 'active' || target === 'waiting' ? 'flow' : i < reached ? 'done' : 'idle'
  }
  return { nodes, edges }
}

function systemView(rows: InboxRow[]): View {
  const n = rows.length
  const triaged = rows.filter((r) => r.triage).length
  const flags = rows.filter((r) => r.triage?.red_flag).length
  const running = rows.filter((r) => r.status.state === 'running')
  const at = (s: string) => running.filter((r) => r.status.step === s)
  const ready = rows.filter((r) => r.status.state === 'awaiting_review').length
  const done = rows.filter((r) => r.status.state === 'completed').length
  const queued = rows.filter((r) => r.status.state === 'queued').length
  const first = (rs: InboxRow[]) => rs[0]?.patient.name.split(' ')[0]

  const st = (busy: InboxRow[], hasDone: boolean): NodeState => (busy.length ? 'active' : hasDone ? 'done' : 'idle')
  const prepared = ready + done
  const nodes: View['nodes'] = {
    inbox: { state: n ? 'done' : 'idle', line: `${n} messages` },
    laya: { state: triaged ? (flags ? 'flag' : 'done') : 'active', line: `${triaged} triaged · ${flags} flags` },
    chart_review: { state: st(at('chart_review'), prepared > 0), line: at('chart_review').length ? `Reading: ${first(at('chart_review'))}` : `${queued} queued` },
    draft: { state: st(at('draft'), prepared > 0), line: at('draft').length ? `Writing: ${first(at('draft'))}` : `${prepared} drafted` },
    verify: { state: st(at('verify'), prepared > 0), line: at('verify').length ? `Checking: ${first(at('verify'))}` : `${prepared} checked` },
    clinician: { state: ready ? 'waiting' : done ? 'done' : 'idle', line: `${ready} to review · ${done} done` },
  }
  const flowIf = (b: boolean, d: boolean) => (b ? 'flow' : d ? 'done' : 'idle') as 'flow' | 'done' | 'idle'
  return {
    nodes,
    edges: {
      'inbox-laya': flowIf(triaged < n, triaged > 0),
      'laya-chart_review': flowIf(at('chart_review').length > 0, prepared > 0),
      'laya-draft': flowIf(at('draft').some((r) => isAdmin(r.triage)), prepared > 0),
      'chart_review-draft': flowIf(at('draft').some((r) => !isAdmin(r.triage)), prepared > 0),
      'draft-verify': flowIf(at('verify').length > 0, prepared > 0),
      'verify-clinician': flowIf(ready > 0, done > 0),
    },
  }
}

function Edge({ id, state }: { id: EdgeId; state: 'flow' | 'done' | 'idle' | 'off' }) {
  const e = EDGES[id]
  return (
    <g className={`edge e-${state}`}>
      {(state === 'flow' || state === 'done') && <path d={e.d} className="edge-glow" />}
      <path d={e.d} className="edge-line" markerEnd={`url(#arrow-${state})`} />
      {state === 'flow' && [0, 0.45, 0.9].map((delay) => (
        <circle key={delay} r="3.2" className="particle">
          <animateMotion dur="1.35s" begin={`${delay}s`} repeatCount="indefinite" path={e.d} />
        </circle>
      ))}
      {e.label && <text x={e.lx} y={e.ly} className="edge-label" textAnchor="middle">{e.label}</text>}
    </g>
  )
}

function Node({ id, state, line, sub }: { id: NodeId; state: NodeState; line: string; sub?: string }) {
  const m = META[id]
  return (
    <g className={`node n-${state}`} transform={`translate(${X[id]} ${Y})`}>
      {(state === 'active' || state === 'waiting') && (
        <rect className="node-pulse" x="-4" y="-4" width={NODE_W + 8} height={NODE_H + 8} rx="14" />
      )}
      <rect className="node-box" width={NODE_W} height={NODE_H} rx="11" />
      <g transform="translate(12 12)" className="node-icon"><Icon id={id} /></g>
      <text x="34" y="24" className="node-title">{m.title}</text>
      <text x="12" y="46" className="node-agent">{m.agent}{sub ?? ''}</text>
      <text x="12" y="64" className="node-line">{line.length > 21 ? `${line.slice(0, 20)}…` : line}</text>
      {(state === 'done' || state === 'flag') && (
        <g transform={`translate(${NODE_W - 8} -6)`}>
          <circle cx="6" cy="6" r="8" className="badge" />
          {state === 'done' ? <path d="M3 6.2l2 2 4-4.2" className="badge-mark" /> : <path d="M6 2.8v4.2M6 9.2v.1" className="badge-mark" />}
        </g>
      )}
    </g>
  )
}

export function AgentFlow({ item, status, rows }: { item: Item | null; status: Status | null; rows: InboxRow[] }) {
  const view = item && status ? itemView(item, status) : systemView(rows)
  const allEdges = Object.keys(EDGES) as EdgeId[]
  return (
    <div className="flow">
      <div className="flow-head">
        <span className="flow-title">{item ? `Agent workflow · ${item.patient.name}` : 'Agent workflow · whole inbox'}</span>
        <span className="flow-legend">
          <span className="lg lg-flow" />running
          <span className="lg lg-done" />done
          <span className="lg lg-flag" />needs attention
        </span>
      </div>
      <svg viewBox={`0 0 ${W} 190`} className="flow-svg" role="img" aria-label="Agent workflow">
        <defs>
          <pattern id="dots" width="16" height="16" patternUnits="userSpaceOnUse">
            <circle cx="1" cy="1" r="1" className="grid-dot" />
          </pattern>
          <filter id="glow" x="-50%" y="-50%" width="200%" height="200%">
            <feGaussianBlur stdDeviation="3.2" />
          </filter>
          {(['flow', 'done', 'idle', 'off'] as const).map((s) => (
            <marker key={s} id={`arrow-${s}`} viewBox="0 0 10 10" refX="9" refY="5" markerWidth="7" markerHeight="7" orient="auto-start-reverse">
              <path d="M 0 0 L 10 5 L 0 10 z" className={`arrow a-${s}`} />
            </marker>
          ))}
        </defs>
        <rect width={W} height="190" fill="url(#dots)" />
        <rect x={X.chart_review - 14} y={Y - 14} width={X.draft + NODE_W - X.chart_review + 28} height={NODE_H + 40} rx="16" className="group" />
        <text x={X.chart_review} y={Y + NODE_H + 18} className="group-label">MedGemma 2 · System 2 · on-device</text>
        {allEdges.map((id) => <Edge key={id} id={id} state={view.edges[id] ?? 'idle'} />)}
        {ORDER.map((id) => <Node key={id} id={id} {...view.nodes[id]} />)}
      </svg>
    </div>
  )
}
