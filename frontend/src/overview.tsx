import { ArrowDownRight, ArrowRight, ArrowUpRight, BriefcaseBusiness, CalendarDays, CheckCircle2, CircleHelp, Send, Target } from 'lucide-react'
import { useState } from 'react'
import { useData } from './api'
import type { Analytics, CalendarEvent, Group, JobPage, Worker } from './types'
import { Badge, Empty, JobLine, Loading, Notice, PageTitle, Panel, formatDate, instant, label } from './ui'

const kpis = [
  { key: 'discovered', title: 'Jobs discovered', icon: BriefcaseBusiness, tone: 'purple', hint: 'Vacancies in this period' },
  { key: 'eligible', title: 'Eligible vacancies', icon: CheckCircle2, tone: 'mint', hint: 'Meet the current checks' },
  { key: 'submitted', title: 'Applications sent', icon: Send, tone: 'blue', hint: 'Confirmed submissions' },
  { key: 'recruiter_responses', title: 'Recruiter responses', icon: Target, tone: 'peach', hint: 'Applications with a reply' },
] as const

function Window({ days, onChange }: {days: number; onChange: (days: number) => void}) {
  return <select className="compact-select" aria-label="Analytics window" value={days} onChange={event => onChange(Number(event.target.value))}>
    <option value={7}>Last 7 days</option><option value={30}>Last 30 days</option><option value={90}>Last 90 days</option>
  </select>
}

function useAnalytics(days: number) {
  const start = new Date()
  start.setUTCDate(start.getUTCDate() - days + 1)
  return useData<Analytics>('/analytics?start=' + start.toISOString().slice(0, 10))
}

function MetricCards({ stats }: {stats: Analytics}) {
  return <div className="metric-grid">{kpis.map(({ key, title, icon: Icon, tone, hint }) =>
    <div className="metric" key={key}><span className={`metric-icon ${tone}`}><Icon size={18} /></span>
      <p>{title}</p><strong>{stats[key]}</strong><small>{hint}</small></div>)}</div>
}

function Activity({ data }: { data: Analytics['activity'] }) {
  const interval = Math.ceil(data.length / 7)
  const bins = Array.from({ length: Math.ceil(data.length / interval) }, (_, index) => {
    const days = data.slice(index * interval, (index + 1) * interval)
    return { date: days[0].date, found: days.reduce((total, day) => total + day.discovered, 0),
      sent: days.reduce((total, day) => total + day.submitted, 0) }
  })
  const maximum = Math.max(4, ...bins.flatMap(item => [item.found, item.sent]))
  return <>
    <div className="chart-key"><span><i/> Jobs discovered</span><span><i/> Applications sent</span></div>
    <div className="chart" role="img" aria-label={bins.map(bin => `${formatDate(bin.date)}: ${bin.found} discovered, ${bin.sent} sent`).join('; ')}>
      <div className="chart-scale">{[maximum, Math.round(maximum * .75), Math.round(maximum * .5), Math.round(maximum * .25), 0].map((v, i) =>
        <span key={i}>{v}</span>)}</div>
      <div className="columns">{bins.map(bin => <div key={bin.date} className="column" title={`${bin.found} discovered · ${bin.sent} sent`}>
        <div className="column-bars"><i style={{height: (bin.found / maximum * 100) + '%'}}/><i style={{height: (bin.sent / maximum * 100) + '%'}}/></div>
        <small>{formatDate(bin.date)}</small>
      </div>)}</div>
    </div>
  </>
}

function Rates({ stats }: { stats: Analytics }) {
  const percent = (value: number | null) => value === null ? '—' : new Intl.NumberFormat(undefined, { style: 'percent', maximumFractionDigits: 1 }).format(value)
  return <div className="rates">
    <div><span><ArrowUpRight size={16}/> Response rate</span><strong>{percent(stats.response_rate)}</strong><small>{stats.recruiter_responses} of {stats.submitted} confirmed submissions</small></div>
    <div><span><ArrowDownRight size={16}/> Interview conversion</span><strong>{percent(stats.interview_conversion_rate)}</strong><small>{stats.interviews} of {stats.submitted} confirmed submissions</small></div>
  </div>
}

export function Overview({ name }: {name: string}) {
  const [days, setDays] = useState(30)
  const stats = useAnalytics(days)
  const jobs = useData<JobPage>('/jobs?eligibility=eligible&limit=4')
  const now = new Date()
  const until = new Date(now.getTime() + 14 * 86400000)
  const upcoming = useData<CalendarEvent[]>(`/calendar?start=${now.toISOString().slice(0, 10)}&end=${until.toISOString().slice(0, 10)}`)
  const displayName = name.split(' ')[0]
  return <>
    <PageTitle title={`Welcome, ${displayName}`} description="Here’s what’s happening with your job search.">
      <Window days={days} onChange={setDays}/><a className="button primary" href="#/jobs">Explore jobs <ArrowRight size={16}/></a>
    </PageTitle>
    <Notice error={stats.error}/>
    {stats.busy && !stats.data ? <Loading/> : stats.data && <>
      <MetricCards stats={stats.data}/>
      <div className="overview-grid">
        <Panel title="Search activity" action={<a className="text-link" href="#/analytics">View analytics <ArrowRight size={14}/></a>}>
          <Activity data={stats.data.activity}/>
        </Panel>
        <Panel title="Application outcomes" action={<a href="#/applications" className="icon-button" aria-label="Open application tracker"><ArrowUpRight size={19}/></a>}>
          <div className="outcome-stack">{[
            ['Your shortlisted vacancies', stats.data.candidate_shortlisted, 'purple'],
            ['Assessments received', stats.data.assessments, 'blue'],
            ['Interviews scheduled', stats.data.interviews, 'peach'],
            ['Offers received', stats.data.offers, 'mint'],
          ].map(([title, count, tone]) => <div key={title}><i className={String(tone)}/><span>{title}</span><strong>{count}</strong></div>)}</div>
          <Rates stats={stats.data}/>
        </Panel>
      </div>
    </>}
    <div className="overview-grid secondary">
      <Panel title="Recommended jobs" action={<a href="#/recommended" className="text-link">See matches <ArrowRight size={14}/></a>}>
        <Notice error={jobs.error}/>{jobs.busy && !jobs.data ? <Loading/> : jobs.data?.items.length
          ? jobs.data.items.map(job => <JobLine key={job.id} job={job}/>) : <Empty title="No eligible matches yet" detail="Discover jobs and confirm skills to see recommendations."/>}
      </Panel>
      <Panel title="Coming up" action={<a href="#/calendar" className="icon-button" aria-label="Open calendar"><CalendarDays size={18}/></a>}>
        <Notice error={upcoming.error}/>{upcoming.busy && !upcoming.data ? <Loading/> : upcoming.data?.some(event => instant(event.when) >= now)
          ? upcoming.data.filter(event => instant(event.when) >= now).slice(0, 3).map(event =>
            <a key={event.application_id + event.kind} className="job-line" href={`#/applications/${event.application_id}`}>
              <span className="line-title"><strong>{event.title}</strong><span>{formatDate(event.when, true)} · {event.company}</span></span><Badge value={event.kind}/>
            </a>)
          : <Empty title="No events scheduled" detail="Interviews and follow-ups appear here."/>}
      </Panel>
    </div>
  </>
}

function Breakdown({ items }: {items: Group[]}) {
  if (!items.length) return <Empty title="No confirmed submissions in this window"/>
  const max = Math.max(...items.map(item => item.count))
  return <div className="breakdown">{items.map(item => <div key={item.label}>
    <span>{item.label}</span><strong>{item.count}</strong><div><i style={{width: `${item.count / max * 100}%`}}/></div>
  </div>)}</div>
}

export function AnalyticsPage() {
  const [days, setDays] = useState(30)
  const stats = useAnalytics(days)
  const data = stats.data
  return <>
    <PageTitle title="Analytics" description="Measure activity and confirmed recruitment outcomes."><Window days={days} onChange={setDays}/></PageTitle>
    <Notice error={stats.error}/>
    {stats.busy && !data ? <Loading/> : data && <>
      <MetricCards stats={data}/>
      <div className="overview-grid">
        <Panel title="Activity"><Activity data={data.activity}/></Panel>
        <Panel title="Recruitment conversion"><Rates stats={data}/>
          <dl className="details">{(['candidate_shortlisted', 'assessments', 'interviews', 'rejections', 'offers'] as const)
            .map(item => <div key={item}><dt>{label(item)}</dt><dd>{data[item]}</dd></div>)}</dl>
        </Panel>
      </div>
      <div className="grid-two"><Panel title="Applications by role"><Breakdown items={data.by_role}/></Panel>
        <Panel title="Applications by discovery source"><Breakdown items={data.by_source}/></Panel></div>
      <details className="panel"><summary>How these numbers are calculated</summary><p>Dates are grouped in UTC. Eligibility reflects your current profile for the vacancies discovered during this window. Both conversion rates divide unique applications with the recorded outcome by confirmed submissions in the window. Candidate shortlisting records your own selection.</p></details>
    </>}
  </>
}

export function Background() {
  const system = useData<Worker[]>('/background')
  return <Panel title="Background tasks" action={<button className="icon-button" aria-label="Refresh background tasks" onClick={system.reload}><CircleHelp size={18}/></button>}>
    <Notice error={system.error}/>{system.busy && !system.data && <Loading/>}
    {system.data?.map(task => <div className="job-line" key={task.name}><span className="line-title"><strong>{label(task.name)}</strong><span>Last run {formatDate(task.finished_at, true)}</span></span><Badge value={task.status}/></div>)}
  </Panel>
}
