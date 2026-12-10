export type Status = { state: string; step: string | null; error: string | null }

export type InboxRow = {
  id: string
  patient: { name: string; age: number; sex: string; mrn: string }
  channel: string
  subject: string
  snippet: string
  received_at: string
  live?: boolean
  status: Status
  triage: null | {
    urgency: number
    urgency_label: string
    route: string
    red_flag: boolean
    needs_review: boolean
  }
}

export type Sourced = { text: string; sources: string[] }

export type ChartItem = { id: string; text: string }
export type Lab = { id: string; name: string; value: string; unit: string; date: string; flag: string }
export type Note = { id: string; date: string; text: string }

export type Patient = {
  id: string
  name: string
  dob: string
  age: number
  sex: string
  mrn: string
  pcp: string
  problems: ChartItem[]
  meds: ChartItem[]
  allergies: ChartItem[]
  labs: Lab[]
  notes: Note[]
}

export type Triage = {
  urgency: { level: number; label: string; probabilities: Record<string, number>; confidence: number }
  route: { choice: string; model_choice: string; probabilities: Record<string, number>; confidence: number }
  red_flag: { flag: boolean; probability: number; model_flag: boolean; rule_hits: string[] }
  needs_visit: { probability: number }
  needs_review: boolean
  review_reasons: string[]
  latency_ms: number
  model: string
  calibrated: boolean
}

export type Item = {
  message: { id: string; channel: string; received_at: string; subject: string; body: string }
  patient: Patient
  status: Status
  triage: Triage | null
  chart_review: null | { key_points: Sourced[]; concerns: string[]; missing_information: string[] }
  draft: null | {
    reply_to_patient: string
    reply_source: string
    model_reply?: string
    suggested_actions: Sourced[]
    rationale: string
    suggested_route?: string
    suggested_urgency?: number
  }
  verification: null | {
    passed: boolean
    issues: string[]
    unknown_citations: string[]
    laya: { supported_probability: number; unsafe_advice_probability: number }
  }
  decision: null | { action: string; clinician: string; final_reply: string | null; route: string | null; note: string | null; edited: boolean }
  provenance: { step: string; engine: string; model?: string; seconds?: number; ms?: number; endpoint?: string }[]
}

export type Health = {
  boot: { stage: string; error: string | null }
  laya: { ready: boolean; model: string; error: string | null }
  llm: { ok: boolean; model: string; error?: string }
  audit_chain_ok: boolean
}

export type AuditEvent = { seq: number; at: string; actor: string; action: string; message_id: string | null; detail: Record<string, unknown>; hash: string }

let user = ''
export const setUser = (u: string) => { user = u }

async function call<T>(path: string, init?: RequestInit): Promise<T> {
  const res = await fetch(path, {
    ...init,
    headers: { 'Content-Type': 'application/json', 'X-Clinician': user, ...(init?.headers ?? {}) },
  })
  if (!res.ok) throw new Error(`${res.status} ${await res.text()}`)
  return res.json() as Promise<T>
}

export const api = {
  health: () => call<Health>('/api/health'),
  inbox: () => call<{ boot: Health['boot']; items: InboxRow[] }>('/api/inbox'),
  item: (id: string, opened = false) => call<Item>(`/api/items/${id}${opened ? '?opened=1' : ''}`),
  prioritize: (id: string) => call(`/api/items/${id}/prioritize`, { method: 'POST' }),
  retry: (id: string) => call(`/api/items/${id}/retry`, { method: 'POST' }),
  decide: (id: string, body: { action: string; final_reply?: string; route?: string; note?: string }) =>
    call(`/api/items/${id}/decision`, { method: 'POST', body: JSON.stringify(body) }),
  evaluation: () => call<Record<string, any>>('/api/eval'), // eslint-disable-line
  patients: () => call<{ id: string; name: string; age: number; sex: string }[]>('/api/patients'),
  newMessage: (body: { patient_id: string; channel: string; subject: string; body: string }) =>
    call<{ id: string }>('/api/messages', { method: 'POST', body: JSON.stringify(body) }),
  audit: () => call<{ chain_ok: boolean; events: AuditEvent[] }>('/api/audit'),
}
