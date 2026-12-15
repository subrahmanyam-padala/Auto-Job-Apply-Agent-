import { ArrowUpRight, BriefcaseBusiness, CheckCircle2, CircleHelp, LoaderCircle, Search, X } from 'lucide-react'
import { useEffect, useRef } from 'react'
import type { ReactNode } from 'react'
import type { FormAnswer, Job, Match } from './types'

export function label(value: string) { return value.replaceAll('_', ' ').replace(/^./, first => first.toUpperCase()) }
export function instant(value: string) { return new Date(value.length > 10 && !/[zZ]|[+-]\d\d:\d\d$/.test(value) ? value + 'Z' : value) }
export function formatDate(value: string | null | undefined, time = false) {
  if (!value) return '—'
  const options: Intl.DateTimeFormatOptions = { month: 'short', day: 'numeric' }
  if (time) { options.hour = 'numeric'; options.minute = '2-digit' }
  if (value.length === 10) options.timeZone = 'UTC'
  return instant(value).toLocaleString(undefined, options)
}
export function localDay(value: Date) {
  return [value.getFullYear(), String(value.getMonth() + 1).padStart(2, '0'),
    String(value.getDate()).padStart(2, '0')].join('-')
}
export function splitValues(value: FormDataEntryValue | null) {
  return String(value || '').split(/[,;\n]/).map(item => item.trim()).filter(Boolean)
}
export function jobSource(job: Job) { return job.origins.length ? label(job.origins[0].board.split(':')[0]) : 'Manual' }
export function initials(name: string) { return name.trim().split(/[\s@]+/).slice(0, 2).map(part => part[0]?.toUpperCase()).join('') }
export function safeLink(value: string | null) {
  if (!value) return undefined
  try { return ['http:', 'https:'].includes(new URL(value).protocol) ? value : undefined } catch { return undefined }
}

export function PageTitle({ title, description, children }: {title: string; description?: string; children?: ReactNode}) {
  return <header className="page-title"><div><h1>{title}</h1>{description && <p>{description}</p>}</div>{children && <div className="actions">{children}</div>}</header>
}
export function Panel({ title, action, children, className = '' }: { title?: string; action?: ReactNode; children: ReactNode; className?: string }) {
  return <section className={`panel ${className}`}>{title && <header className="panel-heading"><h2>{title}</h2>{action}</header>}{children}</section>
}
export function Badge({ value, children }: { value: string; children?: ReactNode }) {
  let tone = 'muted'
  if (['eligible', 'met', 'verified', 'approved', 'submitted', 'offer_received', 'succeeded', 'active'].includes(value)) tone = 'green'
  if (['uncertain', 'unknown', 'awaiting_review', 'awaiting_approval', 'due', 'submission_attempted', 'stale'].includes(value)) tone = 'amber'
  if (['ineligible', 'unmet', 'rejected', 'failed', 'submission_failed', 'blocked'].includes(value)) tone = 'red'
  if (['interview_scheduled', 'assessment_received', 'shortlisted_by_candidate', 'running', 'follow_up', 'interview'].includes(value)) tone = 'violet'
  return <span className={`badge ${tone}`}>{children || label(value)}</span>
}
export function Notice({ error, message }: {error?: string; message?: string}) {
  return <>{error && <div className="notice error" role="alert">{error}</div>}{message && <div className="notice success" role="status">{message}</div>}</>
}
export function Loading() { return <div className="loading" role="status"><LoaderCircle size={18} /> Loading</div> }
export function Empty({ title, detail, children }: {title: string; detail?: string; children?: ReactNode}) {
  return <div className="empty"><Search size={24} /><strong>{title}</strong>{detail && <p>{detail}</p>}{children}</div>
}
export function Dialog({ title, close, children }: {title: string; close: () => void; children: ReactNode}) {
  const dialog = useRef<HTMLElement>(null)
  useEffect(() => {
    const previous = document.activeElement as HTMLElement | null
    dialog.current?.focus()
    return () => previous?.focus()
  }, [])
  return <div className="dialog-backdrop" onClick={event => { if (event.target === event.currentTarget) close() }}>
    <section className="dialog" role="dialog" aria-modal="true" aria-label={title} tabIndex={-1} ref={dialog}
      onKeyDown={event => {
        if (event.key === 'Escape') close()
        if (event.key !== 'Tab') return
        const stops = Array.from(event.currentTarget.querySelectorAll<HTMLElement>(
          'button:not(:disabled), input:not(:disabled), select:not(:disabled), textarea:not(:disabled), a[href]',
        ))
        const first = stops[0], last = stops.at(-1)
        if (event.shiftKey && [first, dialog.current].includes(document.activeElement as HTMLElement)) {
          event.preventDefault(); last?.focus()
        } else if (!event.shiftKey && document.activeElement === last) {
          event.preventDefault(); first?.focus()
        }
      }}>
      <header className="panel-heading"><h2>{title}</h2><button className="icon-button" aria-label="Close dialog" onClick={close}><X size={19} /></button></header>
      {children}
    </section>
  </div>
}
export function JobMark({ job }: { job: Pick<Job, 'company'> }) {
  const color = (job.company.charCodeAt(0) || 0) % 4
  return <span className={`job-mark mark-${color}`} aria-hidden="true">{initials(job.company) || <BriefcaseBusiness size={17}/>}</span>
}
export function JobLine({ job }: { job: Job }) {
  return <a className="job-line" href={`#/jobs/${job.id}`}><JobMark job={job} /><span className="line-title"><strong>{job.title}</strong>
    <span>{job.company}{job.location ? ` · ${job.location}` : ''}</span></span><Badge value={job.match.eligibility}/><ArrowUpRight size={16} /></a>
}
export function MatchChecks({ match }: {match: Match}) {
  if (!match.checks.length) return <p className="muted">The saved vacancy has no mandatory requirements to check.</p>
  return <ul className="checks">{match.checks.map((check, index) => <li key={index}>
    {check.status === 'met' ? <CheckCircle2 size={18} /> : <CircleHelp size={18} />}
    <div><strong>{check.requirement}</strong>{check.candidate_evidence.length > 0 && <p>{check.candidate_evidence.join(' · ')}</p>}</div>
    <Badge value={check.status} />
  </li>)}</ul>
}
export function Answers({ answers }: {answers: FormAnswer[]}) {
  return answers.length ? <dl className="details">{answers.map(item => <div key={item.field}><dt>{label(item.field)}</dt><dd>{item.answer || 'Needs your input'}</dd></div>)}</dl>
    : <p className="muted">No form fields were selected.</p>
}
