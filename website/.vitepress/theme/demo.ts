import { ref } from 'vue'

export const API = (import.meta.env.VITE_DEMO_API ?? 'https://amtics298--gutcheck-demo-web.us-east.modal.run').replace(/\/$/, '')

export type Answer = {
  type: 'noul' | 'choice' | 'score'
  noul?: number
  choice?: string
  probabilities?: Record<string, number>
  answer_probability: number
  verdict: 'act' | 'review' | 'escalate'
  calibration?: 'session'
}

export type Decision = {
  trace_id: string
  model: string
  answers: Record<string, Answer>
  latency_ms: number
}

export const activity = ref(0)

export class DemoError extends Error {
  constructor(
    message: string,
    readonly offline = false,
  ) {
    super(message)
  }
}

export function sessionId(): string {
  try {
    let id = sessionStorage.getItem('gc-session')
    if (!id) {
      id = crypto.randomUUID().replace(/-/g, '')
      sessionStorage.setItem('gc-session', id)
    }
    return id
  } catch {
    return (window as unknown as { __gcSession?: string }).__gcSession ??= crypto.randomUUID().replace(/-/g, '')
  }
}

async function call<T>(path: string, body?: unknown): Promise<{ data: T; wallMs: number }> {
  const start = performance.now()
  let res: Response
  try {
    res = await fetch(`${API}${path}`, {
      method: body === undefined ? 'GET' : 'POST',
      headers: body === undefined ? undefined : { 'Content-Type': 'application/json' },
      body: body === undefined ? undefined : JSON.stringify(body),
    })
  } catch {
    throw new DemoError('The live demo server is not reachable right now.', true)
  }
  if (!res.ok) {
    let detail = `Request failed (${res.status})`
    try {
      const data = await res.json()
      if (typeof data.detail === 'string') detail = data.detail
    } catch {}
    throw new DemoError(detail, res.status >= 500 && res.status !== 503)
  }
  return { data: await res.json(), wallMs: performance.now() - start }
}

export async function decide(body: unknown): Promise<{ decision: Decision; wallMs: number }> {
  const { data, wallMs } = await call<Decision>('/v1/decide', body)
  activity.value++
  return { decision: data, wallMs }
}

export async function feedback(traceId: string, questionId: string, label: { correct: boolean } | { answer: string | boolean }) {
  await call('/v1/feedback', { trace_id: traceId, session: sessionId(), answers: { [questionId]: label } })
  activity.value++
}

export type Refit = {
  calibration_key: string
  question_id: string | null
  n: number
  temperature: number | null
  accuracy: number | null
  ece_before: number | null
  ece_after: number | null
}

export async function calibrate(): Promise<{ min_samples: number; questions: Refit[] }> {
  return (await call<{ min_samples: number; questions: Refit[] }>('/v1/calibrate', { session: sessionId() })).data
}

export type Stats = {
  hours: number
  decisions: number
  per_hour: { hour: string; decisions: number }[]
  latency_ms: { p50: number | null; p95: number | null }
  verdicts: Record<string, number>
  questions: {
    calibration_key: string
    question_id: string | null
    type: string | null
    instructions: string | null
    answers: number
    verdicts: Record<string, number>
    feedback: number
    accuracy: number | null
  }[]
}

export async function stats(hours: number): Promise<Stats> {
  return (await call<Stats>(`/v1/stats?hours=${hours}`)).data
}

export async function health(): Promise<{ loaded: string[] } | null> {
  try {
    const res = await fetch(`${API}/healthz`)
    if (!res.ok) return null
    return (await res.json()).engine
  } catch {
    return null
  }
}
