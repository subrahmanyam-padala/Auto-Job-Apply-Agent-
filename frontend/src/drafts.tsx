import { ArrowDown, ArrowLeft, ArrowRight, ArrowUp, Download, Pencil, RefreshCw } from 'lucide-react'
import { useState } from 'react'
import { download, save, useAction, useData } from './api'
import type { Application, Comparison, DraftPlan, Evidence, EvidenceSection, Preparation, Version } from './types'
import { Answers, Badge, Empty, Loading, MatchChecks, Notice, PageTitle, Panel, formatDate, label } from './ui'

export function DraftList() {
  const list = useData<Preparation[]>('/preparations')
  return <><PageTitle title="Application drafts" description="Review tailored materials and compare resume versions."/>
    <Notice error={list.error}/><Panel>{list.busy ? <Loading/> : !list.data?.length
      ? <Empty title="No application drafts" detail="Open an eligible vacancy to prepare your first application."><a className="button primary" href="#/jobs">Explore jobs</a></Empty>
      : list.data.map(draft => <a className="job-line" key={draft.id} href={`#/drafts/${draft.id}`}>
        <span className="line-title"><strong>{draft.analysis?.title || 'Application preparation'}</strong>
          <span>{draft.analysis?.company || 'Vacancy'}{draft.latest_version ? ` · Version ${draft.latest_version.number}` : ''}</span></span>
        <Badge value={draft.status}/><ArrowRight size={16}/>
      </a>)}</Panel></>
}

const sections: [EvidenceSection, string, string][] = [
  ['skill_ids', 'skill', 'Skills'], ['experience_ids', 'experience', 'Experience'],
  ['project_ids', 'project', 'Projects'], ['education_ids', 'education', 'Education'],
  ['certification_ids', 'certification', 'Certifications'],
]

function PlanEditor({ evidence, initial, submit, cancel, busy }: { evidence: Evidence[]; initial: DraftPlan;
  submit: (value: DraftPlan) => void; cancel: () => void; busy: boolean }) {
  const [plan, setPlan] = useState(() => structuredClone(initial))
  function replace(field: EvidenceSection, ids: string[]) {
    setPlan(value => ({ ...value, resume: { ...value.resume, [field]: ids },
      message: { ...value.message, focus_ids: value.message.focus_ids.filter(id => ids.includes(id) || !value.resume[field].includes(id)) } }))
  }
  function move(field: EvidenceSection, id: string, direction: number) {
    const ids = [...plan.resume[field]]
    const previous = ids.indexOf(id), next = previous + direction
    if (next < 0 || next >= ids.length) return
    ;[ids[previous], ids[next]] = [ids[next], ids[previous]]
    replace(field, ids)
  }
  const selected = new Set(sections.flatMap(([field]) => plan.resume[field]))
  return <div className="stack">
    {sections.map(([field, kind, title]) => {
      const rows = evidence.filter(item => item.kind === kind).sort((a, b) => {
        const order = (id: string) => plan.resume[field].includes(id) ? plan.resume[field].indexOf(id) : Infinity
        return order(a.id) - order(b.id) || a.label.localeCompare(b.label)
      })
      return rows.length > 0 && <div key={field}><h3>{title}</h3>{rows.map(item => {
        const checked = selected.has(item.id)
        return <div className="job-line" key={item.id}><label className="check-field line-title"><input type="checkbox" checked={checked}
          onChange={() => replace(field, checked ? plan.resume[field].filter(id => id !== item.id) : [...plan.resume[field], item.id])}/>{item.label}</label>
          {checked && <><button className="icon-button" aria-label={`Move ${item.label} up`} onClick={() => move(field, item.id, -1)}><ArrowUp size={14}/></button>
          <button className="icon-button" aria-label={`Move ${item.label} down`} onClick={() => move(field, item.id, 1)}><ArrowDown size={14}/></button></>}</div>
      })}</div>
    })}
    <div className="form-grid"><label>Resume detail<select value={plan.resume.detail} onChange={event => setPlan({ ...plan, resume: {
      ...plan.resume, detail: event.target.value as DraftPlan['resume']['detail'] } })}><option value="full">Full detail</option><option value="concise">Compact</option></select></label>
    <label>Email greeting<select value={plan.message.greeting} onChange={event => setPlan({ ...plan, message: {
      ...plan.message, greeting: event.target.value as DraftPlan['message']['greeting'] } })}><option value="hiring_team">Hiring team</option><option value="recruiting_team">Recruiting team</option></select></label></div>
    <div><h3>Message highlights</h3><div className="chips">{evidence.filter(item => selected.has(item.id)).map(item => {
      const included = plan.message.focus_ids.includes(item.id)
      return <label className="check-field" key={item.id}><input type="checkbox" checked={included} disabled={!included && plan.message.focus_ids.length >= 4}
        onChange={() => setPlan({ ...plan, message: { ...plan.message, focus_ids: included
          ? plan.message.focus_ids.filter(id => id !== item.id) : [...plan.message.focus_ids, item.id] } })}/>{item.label}</label>
    })}</div></div>
    <div className="actions"><button className="button primary" disabled={busy} onClick={() => submit(plan)}>Save draft edits</button>
      <button className="button secondary-button" onClick={cancel}>Cancel</button></div>
  </div>
}

export function DraftDetail({ id }: {id: string}) {
  const path = `/preparations/${id}`
  const item = useData<Preparation>(path)
  const all = useData<Version[]>(path + '/versions')
  const [versionNumber, setVersion] = useState(0)
  const [against, setAgainst] = useState(0)
  const [tab, setTab] = useState('resume')
  const [editing, setEditing] = useState(false)
  const [acknowledge, setAcknowledge] = useState(false)
  const current = item.data?.latest_version
  const version = all.data?.find(v => v.number === versionNumber) || current
  const evidence = useData<Evidence[]>(editing ? path + '/evidence' : null)
  const comparison = useData<Comparison>(version && tab === 'compare' ? `${path}/compare?from_version=${against}&to_version=${version.number}` : null)
  const action = useAction()
  if (!item.data) return item.error ? <Notice error={item.error}/> : <Loading/>
  const draft = item.data
  const latest = version?.number === current?.number
  const mayEdit = latest && draft.status === 'awaiting_review'
  const review = (decision: string) => void action.run(async () => {
    if (current) item.setData(await save(path + '/review', 'POST', {version: current.number, decision, acknowledge_uncertainty: acknowledge}))
  })
  return <>
    <a className="text-link back-link" href="#/drafts"><ArrowLeft size={15}/> Application drafts</a>
    <PageTitle title={draft.analysis?.title || 'Application draft'} description={draft.analysis?.company}>
      <button className="button secondary-button" disabled={action.busy} onClick={() => void action.run(async () => {
        item.setData(await save(path + '/refresh', 'POST')); setVersion(0); all.reload(); setEditing(false)
      })}><RefreshCw size={16}/> Refresh draft</button>
      {version && <button className="button secondary-button" onClick={() => void action.run(() =>
        download(`${path}/versions/${version.number}/resume.pdf`, `resume-v${version.number}.pdf`))}><Download size={16}/> Download PDF</button>}
    </PageTitle>
    <Notice error={action.error || draft.error || all.error} message={action.message}/>
    <div className="detail-grid">
      <div className="stack">
        {version && <Panel title="Draft materials" action={<select aria-label="Resume version" value={versionNumber} onChange={event => {
          setVersion(Number(event.target.value)); setEditing(false)
        }}><option value={0}>Latest version</option>{all.data?.map(v => <option key={v.number} value={v.number}>Version {v.number}</option>)}</select>}>
          <div className="tabs">{['resume', 'email', 'cover letter', 'form answers', 'compare'].map(name => <button className={name === tab ? 'selected' : ''} key={name}
            onClick={() => { setTab(name); setEditing(false) }}>{label(name)}</button>)}</div>
          {editing ? <>
            <Notice error={evidence.error}/>
            {evidence.data ? <PlanEditor key={version.number} initial={version.plan} evidence={evidence.data} busy={action.busy}
              cancel={() => setEditing(false)} submit={plan => void action.run(async () => {
                item.setData(await save(path + '/draft', 'PUT', {base_version: version.number, ...plan}))
                all.reload(); setVersion(0); setEditing(false)
              })}/> : <Loading/>}
          </> : <>
            {tab === 'resume' && <div className="resume-preview">
              <div className="resume-heading"><div><h2>{version.materials.resume.contact.name || version.materials.resume.contact.email}</h2>
                <p>{version.materials.resume.contact.email}{version.materials.resume.contact.phone && ` · ${version.materials.resume.contact.phone}`}</p></div>
                {mayEdit && <button className="button secondary-button small" onClick={() => setEditing(true)}><Pencil size={15}/> Edit draft</button>}</div>
              {version.materials.resume.sections.map(section => <section key={section.title}><h3>{section.title}</h3>
                {section.entries.map(fact => <div key={fact.id}><strong>{fact.label}</strong>{fact.context && <p>{fact.context}</p>}{fact.detail && <p className="plain-text">{fact.detail}</p>}</div>)}
              </section>)}
            </div>}
            {tab === 'email' && <><h3>{version.materials.email.subject}</h3><p className="plain-text">{version.materials.email.body}</p></>}
            {tab === 'cover letter' && (version.materials.cover_letter ? <p className="plain-text">{version.materials.cover_letter.body}</p> : <Empty title="No cover letter for this version"/>)}
            {tab === 'form answers' && <Answers answers={version.materials.form_answers}/>}
            {tab === 'compare' && <><label>Compare from<select value={against} onChange={event => setAgainst(Number(event.target.value))}>
              <option value={0}>Standard resume</option>{all.data?.filter(v => v.number !== version.number).map(v => <option key={v.number} value={v.number}>Version {v.number}</option>)}
            </select></label><Notice error={comparison.error}/>{comparison.busy ? <Loading/> : comparison.data?.unified_diff
              ? <pre className="diff">{comparison.data.unified_diff.split('\n').map((line, index) => <span key={index}
                className={line.startsWith('+') ? 'diff-add' : line.startsWith('-') ? 'diff-remove' : ''}>{line || ' '}</span>)}</pre>
              : <Empty title="No changes between these versions"/>}</>}
          </>}
        </Panel>}
        {draft.eligibility && <Panel title="Eligibility checks" action={<Badge value={draft.eligibility.eligibility}/>}><MatchChecks match={draft.eligibility}/></Panel>}
      </div>
      <div className="stack">
        <Panel title="Review" action={<Badge value={draft.status}/>}>
          {version?.reused_standard_resume && <p>This draft reuses your standard resume.</p>}
          {mayEdit && <>
            {draft.eligibility?.eligibility === 'uncertain' && <label className="check-field"><input type="checkbox" checked={acknowledge}
              onChange={event => setAcknowledge(event.target.checked)}/> I reviewed the uncertain eligibility checks</label>}
            <button className="button primary full" disabled={action.busy || (draft.eligibility?.eligibility === 'uncertain' && !acknowledge)}
              onClick={() => review('approve')}>Approve resume version</button>
            <button className="button secondary-button full" disabled={action.busy} onClick={() => review('reject')}>Reject draft</button>
          </>}
          {draft.approved_version && <button className="button primary full" disabled={action.busy} onClick={() => void action.run(async () => {
            const application = await save<Application>('/applications', 'POST', {job_id: draft.job_id})
            window.location.hash = `/applications/${application.id}?preparation=${draft.id}`
          })}>Prepare delivery <ArrowRight size={16}/></button>}
        </Panel>
        <Panel title="Execution history"><div className="history">{draft.history.slice().reverse().map((event, index) => <div key={index}>
          <span><strong>{label(event.step)}</strong><small>Attempt {event.attempt} · {formatDate(event.created_at, true)}</small></span><Badge value={event.outcome}/>
        </div>)}</div></Panel>
      </div>
    </div>
  </>
}
