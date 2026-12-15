import { ArrowLeft, ArrowRight, ArrowUpRight, BriefcaseBusiness, MapPin, Plus, Sparkles } from 'lucide-react'
import { useState } from 'react'
import { save, useAction, useData } from './api'
import type { Application, Job, JobPage, Preparation, Requirements } from './types'
import { Badge, Dialog, Empty, JobMark, Loading, MatchChecks, Notice, PageTitle, Panel, formatDate, jobSource, label, safeLink, splitValues } from './ui'

function JobComposer({ close, done }: {close: () => void; done: (job: Job) => void}) {
  const [mode, setMode] = useState('paste')
  const action = useAction()
  return <Dialog title="Add a vacancy" close={close}>
    <div className="tabs"><button className={mode === 'paste' ? 'selected' : ''} onClick={() => setMode('paste')}>Paste description</button>
      <button className={mode === 'url' ? 'selected' : ''} onClick={() => setMode('url')}>Import by URL</button></div>
    <form className="form-grid" onSubmit={event => {
      event.preventDefault()
      const fields = new FormData(event.currentTarget)
      const url = String(fields.get('url') || '').trim()
      const required = splitValues(fields.get('required'))
      const preferred = splitValues(fields.get('preferred'))
      void action.run(async () => {
        const job = mode === 'url' ? await save<Job>('/jobs/from-url', 'POST', {url}) : await save<Job>('/jobs', 'POST', {
          company: fields.get('company'), title: fields.get('title'), description: fields.get('description'),
          location: fields.get('location') || null, workplace: fields.get('workplace') || null,
          employment_type: fields.get('employment_type') || null, application_url: url || null,
          ...(fields.has('reviewed') || required.length || preferred.length ? {requirements: {
            required_skills: required, preferred_skills: preferred, review_required: !fields.has('reviewed'),
          }} : {}),
        })
        done(job)
      })
    }}>
      {mode === 'paste' && <>
        <label>Company<input name="company" required maxLength={255}/></label>
        <label>Job title<input name="title" required maxLength={255}/></label>
        <label>Location<input name="location" maxLength={255}/></label>
        <label>Workplace<select name="workplace"><option value="">Unspecified</option><option value="remote">Remote</option><option value="hybrid">Hybrid</option><option value="on_site">On-site</option></select></label>
        <label>Employment type<input name="employment_type" placeholder="Full-time" maxLength={255}/></label>
        <label className="span-two">Job description<textarea name="description" required rows={5} maxLength={60000}/></label>
        <label>Mandatory skills<input name="required" placeholder="Python, SQL"/></label>
        <label>Preferred skills<input name="preferred" placeholder="Docker"/></label>
        <label className="check-field span-two"><input name="reviewed" type="checkbox"/> I reviewed the requirements listed above</label>
      </>}
      <label className="span-two">{mode === 'url' ? 'Greenhouse or Lever posting URL' : 'Application URL (optional)'}<input type="url" name="url" required={mode === 'url'} placeholder="https://"/></label>
      <div className="span-two"><Notice error={action.error}/></div>
      <div className="form-actions span-two"><button type="button" className="button secondary-button" onClick={close}>Cancel</button>
        <button className="button primary" disabled={action.busy}>{mode === 'url' ? 'Import job' : 'Save vacancy'}</button></div>
    </form>
  </Dialog>
}

export function JobsPage({ recommended }: {recommended: boolean}) {
  const [location, setLocation] = useState('')
  const [posted, setPosted] = useState('')
  const [eligibility, setEligibility] = useState(recommended ? 'eligible' : '')
  const [sort, setSort] = useState('relevance')
  const [offset, setOffset] = useState(0)
  const [composer, setComposer] = useState(false)
  const query = new URLSearchParams({ sort, offset: String(offset), limit: '12' })
  if (location.trim()) query.set('location', location.trim())
  if (posted) query.set('posted_after', posted)
  if (eligibility) query.set('eligibility', eligibility)
  const jobs = useData<JobPage>(`/jobs?${query}`)
  return <>
    <PageTitle title={recommended ? 'Recommended jobs' : 'Discover jobs'}
      description={recommended ? 'Explore vacancies that meet your current eligibility checks.' : 'Browse vacancies, evaluate your fit, and add opportunities you find.'}>
      <button className="button primary" onClick={() => setComposer(true)}><Plus size={17}/> Add a vacancy</button>
    </PageTitle>
    <div className="tabs nav-tabs"><a href="#/jobs" className={!recommended ? 'selected' : ''}>All vacancies</a>
      <a href="#/recommended" className={recommended ? 'selected' : ''}><Sparkles size={16}/> Recommended</a></div>
    <Panel>
      <div className="filters">
        <label>Location<input placeholder="e.g. Bengaluru" value={location} onChange={event => { setOffset(0); setLocation(event.target.value) }}/></label>
        <label>Eligibility<select value={eligibility} onChange={event => { setOffset(0); setEligibility(event.target.value) }}>
          <option value="">All decisions</option><option value="eligible">Eligible</option><option value="uncertain">Uncertain</option><option value="ineligible">Ineligible</option>
        </select></label>
        <label>Posted since<input type="date" value={posted} onChange={event => { setOffset(0); setPosted(event.target.value) }}/></label>
        <label>Sort by<select value={sort} onChange={event => { setOffset(0); setSort(event.target.value) }}>
          <option value="relevance">Relevance</option><option value="date">Most recent</option><option value="location">Location</option><option value="eligibility">Eligibility</option>
        </select></label>
      </div>
    </Panel>
    <Notice error={jobs.error}/>
    {jobs.busy && !jobs.data ? <Loading/> : !jobs.data?.items.length ? <Panel><Empty title="No vacancies found" detail="Adjust the filters or add a vacancy."/></Panel>
      : <>
        <div className="list-meta">{jobs.data.total} {jobs.data.total === 1 ? 'vacancy' : 'vacancies'}</div>
        <div className="job-grid">{jobs.data.items.map(job => <article className="panel job-card" key={job.id}>
          <header><JobMark job={job}/><Badge value={job.match.eligibility}/></header>
          <h2><a href={`#/jobs/${job.id}`}>{job.title}</a></h2><p>{job.company}</p>
          <div className="job-meta"><span><MapPin size={15}/>{job.location || 'Location unspecified'}</span>
            {job.employment_type && <span><BriefcaseBusiness size={15}/>{job.employment_type}</span>}</div>
          <div className="chips">{job.requirements.required_skills.slice(0, 4).map(skill => <span key={skill}>{skill}</span>)}</div>
          <footer><span>{jobSource(job)}{job.match.relevance !== null && ` · ${Math.round(job.match.relevance * 100)}/100 fit`}</span><a className="text-link" href={`#/jobs/${job.id}`}>View job <ArrowRight size={15}/></a></footer>
        </article>)}</div>
        <div className="pagination"><button className="button secondary-button" disabled={offset === 0} onClick={() => setOffset(offset - 12)}>Previous</button>
          <button className="button secondary-button" disabled={offset + 12 >= jobs.data.total} onClick={() => setOffset(offset + 12)}>Next</button></div>
      </>}
    {composer && <JobComposer close={() => setComposer(false)} done={job => { setComposer(false); window.location.hash = `/jobs/${job.id}` }}/>}
  </>
}

function RequirementEditor({ job, close, done }: {job: Job; close: () => void; done: (job: Job) => void}) {
  const action = useAction()
  return <Dialog title="Review job requirements" close={close}>
    <form className="form-grid" onSubmit={event => {
      event.preventDefault()
      const fields = new FormData(event.currentTarget)
      const requirements: Requirements = { ...job.requirements,
        required_skills: splitValues(fields.get('required')), preferred_skills: splitValues(fields.get('preferred')),
        minimum_degree: String(fields.get('education') || '') || null,
        fields_of_study: splitValues(fields.get('fields')),
        minimum_experience_years: fields.get('years') ? Number(fields.get('years')) : null,
        graduation_year_min: fields.get('graduation_min') ? Number(fields.get('graduation_min')) : null,
        graduation_year_max: fields.get('graduation_max') ? Number(fields.get('graduation_max')) : null,
        experience_scope: fields.get('scope') === 'including_internships' ? 'including_internships' : 'employment',
        work_authorization: String(fields.get('authorization') || '') || null,
        review_required: !fields.has('reviewed'),
      }
      void action.run(async () => done(await save<Job>(`/jobs/${job.id}/requirements`, 'PUT', requirements)))
    }}>
      <label>Mandatory skills<input name="required" defaultValue={job.requirements.required_skills.join(', ')}/></label>
      <label>Preferred skills<input name="preferred" defaultValue={job.requirements.preferred_skills.join(', ')}/></label>
      <label>Minimum degree<select name="education" defaultValue={job.requirements.minimum_degree || ''}>
        <option value="">Unspecified</option>{['high_school', 'associate', 'bachelor', 'master', 'doctorate'].map(value => <option key={value} value={value}>{label(value)}</option>)}
      </select></label>
      <label>Fields of study<input name="fields" defaultValue={job.requirements.fields_of_study?.join(', ')}/></label>
      <label>Minimum years of experience<input name="years" type="number" min="0" max="60" step="0.1" defaultValue={job.requirements.minimum_experience_years ?? ''}/></label>
      <label>Experience counted<select name="scope" defaultValue={job.requirements.experience_scope || 'employment'}><option value="employment">Employment</option><option value="including_internships">Employment and internships</option></select></label>
      <label>Earliest graduation year<input name="graduation_min" type="number" min="1900" max="2200" defaultValue={job.requirements.graduation_year_min ?? ''}/></label>
      <label>Latest graduation year<input name="graduation_max" type="number" min="1900" max="2200" defaultValue={job.requirements.graduation_year_max ?? ''}/></label>
      <label>Work authorization<input name="authorization" defaultValue={job.requirements.work_authorization || ''}/></label>
      <label className="check-field span-two"><input name="reviewed" type="checkbox" defaultChecked={!job.requirements.review_required}/> I reviewed the full posting</label>
      <div className="span-two"><Notice error={action.error}/></div>
      <div className="form-actions span-two"><button className="button primary" disabled={action.busy}>Save requirements</button></div>
    </form>
  </Dialog>
}

export function JobDetail({ id }: {id: string}) {
  const resource = useData<Job>(`/jobs/${id}`)
  const action = useAction()
  const [edit, setEdit] = useState(false)
  const [cover, setCover] = useState(false)
  if (!resource.data) return resource.error ? <Notice error={resource.error}/> : <Loading/>
  const job = resource.data
  const groups = [
    ['Matched mandatory skills', job.match.matched_required_skills],
    ['Missing mandatory skills', job.match.missing_mandatory_skills],
    ['Unconfirmed mandatory skills', job.match.unconfirmed_mandatory_skills],
    ['Missing preferred skills', job.match.missing_preferred_skills],
  ] as const
  return <>
    <a className="text-link back-link" href="#/jobs"><ArrowLeft size={15}/> All vacancies</a>
    <PageTitle title={job.title} description={`${job.company} · ${job.location || 'Location unspecified'} · ${jobSource(job)}`}>
      {safeLink(job.application_url) && <a className="button secondary-button" href={safeLink(job.application_url)} target="_blank" rel="noreferrer">Open posting <ArrowUpRight size={16}/></a>}
    </PageTitle>
    <Notice error={action.error || resource.error}/>
    <div className="detail-grid">
      <div className="stack">
        <Panel title="Eligibility and match" action={<Badge value={job.match.eligibility}/>}>
          {job.match.relevance !== null && <p className="match-score"><strong>{Math.round(job.match.relevance * 100)}</strong><span> / 100 relevance</span></p>}
          <MatchChecks match={job.match}/>
          <button className="button secondary-button" onClick={() => setEdit(true)}>Review requirements</button>
        </Panel>
        <Panel title="About the role"><p className="plain-text">{job.description}</p></Panel>
      </div>
      <div className="stack">
        <Panel title="Application">
          <dl className="details"><div><dt>Availability</dt><dd><Badge value={job.availability}/></dd></div>
            <div><dt>Posted</dt><dd>{formatDate(job.posted_on)}</dd></div></dl>
          <label className="check-field"><input type="checkbox" checked={cover} onChange={event => setCover(event.target.checked)}/> Include a cover letter</label>
          <button className="button primary full" disabled={action.busy || job.match.eligibility === 'ineligible'} onClick={() => void action.run(async () => {
            const draft = await save<Preparation>('/preparations', 'POST', {job_id: id, include_cover_letter: cover,
              form_fields: ['name', 'email', 'skills', 'experience', 'projects', 'availability', 'work_authorization']})
            window.location.hash = `/drafts/${draft.id}`
          })}><Sparkles size={16}/> Prepare application</button>
          <button className="button secondary-button full" disabled={action.busy} onClick={() => void action.run(async () => {
            const app = await save<Application>('/applications', 'POST', {job_id: id})
            window.location.hash = `/applications/${app.id}`
          })}>Open tracking record <ArrowRight size={15}/></button>
        </Panel>
        <Panel title="Skills breakdown">
          {groups.filter(([, list]) => list.length).map(([title, list]) => <div className="skill-block" key={title}>
            <h3>{title}</h3><div className="chips">{list.map(skill => <span key={skill}>{skill}</span>)}</div>
          </div>)}
          {groups.every(([, list]) => !list.length) && <p className="muted">No structured skills for this posting.</p>}
        </Panel>
      </div>
    </div>
    {edit && <RequirementEditor job={job} close={() => setEdit(false)} done={reviewed => {
      setEdit(false); resource.setData(reviewed); window.location.hash = `/jobs/${reviewed.id}`
    }}/>}
  </>
}
