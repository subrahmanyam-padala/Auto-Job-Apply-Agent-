import { ArrowUpRight, ChevronLeft, ChevronRight } from 'lucide-react'
import { useState } from 'react'
import { useData } from './api'
import type { CalendarEvent } from './types'
import { Badge, Empty, Loading, Notice, PageTitle, Panel, formatDate, instant, localDay } from './ui'

const weekdays = ['Mon', 'Tue', 'Wed', 'Thu', 'Fri', 'Sat', 'Sun']

export function CalendarPage() {
  const today = new Date()
  const [month, setMonth] = useState(() => new Date(today.getFullYear(), today.getMonth(), 1))
  const start = new Date(month.getFullYear(), month.getMonth(), 1 - (month.getDay() + 6) % 7)
  const finish = new Date(start.getFullYear(), start.getMonth(), start.getDate() + 41)
  const low = new Date(start.getTime() - 86400000)
  const high = new Date(finish.getTime() + 86400000)
  const events = useData<CalendarEvent[]>(`/calendar?start=${low.toISOString().slice(0, 10)}&end=${high.toISOString().slice(0, 10)}`)
  const rows = (events.data || []).filter(event => instant(event.when).getMonth() === month.getMonth())
  const days = Array.from({length: 42}, (_, index) => new Date(start.getFullYear(), start.getMonth(), start.getDate() + index))
  const go = (direction: number) => setMonth(new Date(month.getFullYear(), month.getMonth() + direction, 1))
  return <>
    <PageTitle title="Calendar" description="See scheduled interviews and follow-up reminders in your local time.">
      <button className="button secondary-button" onClick={() => setMonth(new Date(today.getFullYear(), today.getMonth(), 1))}>Today</button>
    </PageTitle>
    <Notice error={events.error}/>
    <Panel title={month.toLocaleDateString(undefined, {month: 'long', year: 'numeric'})} action={<div className="actions">
      <button className="icon-button" aria-label="Previous month" onClick={() => go(-1)}><ChevronLeft size={19}/></button>
      <button className="icon-button" aria-label="Next month" onClick={() => go(1)}><ChevronRight size={19}/></button>
    </div>}>
      <div className="calendar-scroll"><div className="calendar-grid">{weekdays.map(day => <div key={day} className="weekday">{day}</div>)}
        {days.map(day => {
          const iso = localDay(day)
          return <div className={`calendar-cell ${day.getMonth() === month.getMonth() ? '' : 'outside'}`} key={iso}>
            <span className={iso === localDay(today) ? 'date-today' : ''}>{day.getDate()}</span>
            {(events.data || []).filter(event => localDay(instant(event.when)) === iso).map(event =>
              <a key={event.kind + event.application_id} className={`calendar-event ${event.kind}`} href={`#/applications/${event.application_id}`}>{event.kind === 'interview' ? 'Interview' : 'Follow-up'} · {event.company}</a>)}
          </div>
        })}
      </div></div>
    </Panel>
    <Panel title="This month">
      {events.busy && !events.data ? <Loading/> : rows.length ? rows.map(event =>
        <a className="job-line" key={event.application_id + event.kind} href={`#/applications/${event.application_id}`}>
          <span className="line-title"><strong>{event.title} · {event.company}</strong><span>{formatDate(event.when, true)}{event.note && ` · ${event.note}`}</span></span>
          <Badge value={event.kind}/></a>) : <Empty title="No events this month" detail="Add interviews and follow-ups from a confirmed application."/>}
    </Panel>
  </>
}
