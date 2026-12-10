import { useEffect, useState } from 'react'
import { api } from './api'

type Patient = { id: string; name: string; age: number; sex: string }

const PRESETS = [
  {
    label: 'Hives on new antibiotic',
    patient_id: 'pt-1005',
    subject: 'Rash after new antibiotic',
    body: 'Urgent care gave me amoxicillin yesterday for a sinus infection. This morning I have itchy hives all over my chest and arms. No trouble breathing. Should I keep taking it?',
  },
  {
    label: 'Sudden severe headache',
    patient_id: 'pt-1001',
    subject: 'Bad headache',
    body: 'About an hour ago I got the worst headache of my life out of nowhere while lifting boxes. My left hand feels weak and clumsy. Should I just take Tylenol and lie down?',
  },
  {
    label: 'Cough on BP pill',
    patient_id: 'pt-1002',
    subject: 'Cough that will not go away',
    body: 'I have had a dry, tickly cough for about three weeks. No fever, no cold symptoms. Could it be from my blood pressure pill?',
  },
]

export function Composer({ onClose, onSent }: { onClose: () => void; onSent: (id: string) => void }) {
  const [patients, setPatients] = useState<Patient[]>([])
  const [patientId, setPatientId] = useState(PRESETS[0].patient_id)
  const [channel, setChannel] = useState('Patient portal')
  const [subject, setSubject] = useState('')
  const [body, setBody] = useState('')
  const [busy, setBusy] = useState(false)
  const [err, setErr] = useState<string | null>(null)

  useEffect(() => { api.patients().then(setPatients).catch((e) => setErr(String(e))) }, [])
  useEffect(() => {
    const onKey = (e: KeyboardEvent) => { if (e.key === 'Escape') onClose() }
    window.addEventListener('keydown', onKey)
    return () => window.removeEventListener('keydown', onKey)
  }, [onClose])

  async function send() {
    setBusy(true); setErr(null)
    try {
      const r = await api.newMessage({ patient_id: patientId, channel, subject, body })
      onSent(r.id)
    } catch (e) {
      setErr(String(e))
      setBusy(false)
    }
  }

  return (
    <div className="modal-backdrop" onMouseDown={onClose}>
      <div className="card modal" role="dialog" aria-label="Simulate incoming message" onMouseDown={(e) => e.stopPropagation()}>
        <div className="card-head">
          <h3>Simulate incoming message</h3>
          <button className="link small" onClick={onClose}>Close</button>
        </div>
        <p className="muted small">Arrives in the inbox as if the patient sent it, then runs through the agents live.</p>

        <div className="presets">
          {PRESETS.map((p) => (
            <button key={p.label} className="btn small-btn" onClick={() => { setPatientId(p.patient_id); setSubject(p.subject); setBody(p.body) }}>
              {p.label}
            </button>
          ))}
        </div>

        <div className="form-row">
          <label className="field">
            <span>Patient</span>
            <select value={patientId} onChange={(e) => setPatientId(e.target.value)}>
              {patients.map((p) => <option key={p.id} value={p.id}>{p.name} · {p.age} {p.sex}</option>)}
            </select>
          </label>
          <label className="field">
            <span>Channel</span>
            <select value={channel} onChange={(e) => setChannel(e.target.value)}>
              <option>Patient portal</option>
              <option>Lab result</option>
              <option>Referral</option>
            </select>
          </label>
        </div>
        <label className="field">
          <span>Subject</span>
          <input value={subject} onChange={(e) => setSubject(e.target.value)} />
        </label>
        <label className="field">
          <span>Message</span>
          <textarea rows={5} value={body} onChange={(e) => setBody(e.target.value)} placeholder="Type what the patient wrote…" />
        </label>
        {err && <p className="small error-text">{err}</p>}
        <div className="actions">
          <button className="btn" onClick={onClose}>Cancel</button>
          <button className="btn primary" onClick={send} disabled={busy || !body.trim()}>{busy ? 'Triaging…' : 'Send to inbox'}</button>
        </div>
      </div>
    </div>
  )
}
