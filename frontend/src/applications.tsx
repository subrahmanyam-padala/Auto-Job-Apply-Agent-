import { ArrowLeft, ArrowRight, ArrowUpRight, CalendarPlus, Download, Mail, Send } from 'lucide-react'
import { useState } from 'react'
import { download, save, useAction, useData } from './api'
import type { Application, ApprovedPreparation, Audit, Reminder } from './types'
import { Answers, Badge, Empty, Loading, Notice, PageTitle, Panel, formatDate, instant, label, safeLink } from './ui'

const queue = new Set(['awaiting_approval', 'approved', 'submission_attempted', 'submission_failed'])
const outcomeStatuses = ['submitted', 'assessment_received', 'interview_scheduled', 'rejected', 'offer_received']

export function ApplicationsPage({ approvals }: {approvals: boolean}) {
  const [offset, setOffset] = useState(0)
  const list = useData<Application[]>(`/applications?limit=50&offset=${offset}&approval_queue=${approvals}`)
  const applications = list.data || []
  const groups = approvals ? [{title: 'Delivery queue', entries: applications}] : [
    { title: 'Preparing', entries: applications.filter(app => !app.submitted_at && !queue.has(app.status)) },
    { title: 'Approval and delivery', entries: applications.filter(app => queue.has(app.status)) },
    { title: 'Recruitment', entries: applications.filter(app => app.submitted_at) },
  ]
  return <>
    <PageTitle title={approvals ? 'Approval queue' : 'Application tracker'}
      description={approvals ? 'Inspect delivery drafts and resolve submission attempts.' : 'Follow each vacancy from your shortlist through recruitment.'}>
      <a className="button primary" href="#/jobs">Explore jobs <ArrowRight size={16}/></a>
    </PageTitle>
    <div className="tabs nav-tabs"><a href="#/applications" className={!approvals ? 'selected' : ''}>Tracking board</a>
      <a href="#/approvals" className={approvals ? 'selected' : ''}>Approval queue</a></div>
    <Notice error={list.error}/>
    {list.busy && !list.data ? <Loading/> : !applications.length ? <Panel><Empty title={approvals ? 'Nothing in the approval queue' : 'No tracked applications'}
      detail={approvals ? 'Delivery drafts appear here after you prepare them.' : 'Open a vacancy to start tracking it.'}/></Panel>
      : <div className={`board ${approvals ? 'one-column' : ''}`}>{groups.map(group => <section className="board-column" key={group.title}>
        <header><h2>{group.title}</h2><span>{group.entries.length}</span></header>
        {!group.entries.length && <p className="muted">No applications in this stage.</p>}
        {group.entries.map(application => <a key={application.id} href={`#/applications/${application.id}`} className="board-card">
          <strong>{application.job_title || 'Application'}</strong><span>{application.company || 'Vacancy'}</span>
          <Badge value={application.status}/>
        </a>)}
      </section>)}</div>}
    {(offset > 0 || list.data?.length === 50) && <div className="pagination"><button className="button secondary-button" disabled={!offset}
      onClick={() => setOffset(offset - 50)}>Previous</button><button className="button secondary-button"
      disabled={list.data?.length !== 50} onClick={() => setOffset(offset + 50)}>Next</button></div>}
  </>
}

function GmailConnection() {
  const connection = useData<{email: string | null}>('/gmail')
  const action = useAction()
  const [authorization, setAuthorization] = useState<string>()
  return <Panel title="Gmail connection"><Notice error={action.error || connection.error} message={action.message}/>
    {connection.data?.email
      ? <><p>Connected as <strong>{connection.data.email}</strong></p><button className="button secondary-button" disabled={action.busy} onClick={() =>
        void action.run(async () => { await save('/gmail', 'DELETE'); connection.reload() }, 'Gmail disconnected.')}>Disconnect</button></>
      : <>
        <button className="button secondary-button" disabled={action.busy} onClick={() => void action.run(async () => {
          setAuthorization((await save<{authorization_url: string}>('/gmail/connect', 'POST')).authorization_url)
        })}><Mail size={16}/> Connect Gmail</button>
        {authorization && <a className="text-link full" href={safeLink(authorization)} target="_blank" rel="noreferrer">Open Google consent <ArrowUpRight size={15}/></a>}
        {authorization && <form className="stack compact" onSubmit={event => {
          event.preventDefault(); const values = new FormData(event.currentTarget)
          void action.run(async () => {
            await save('/gmail/confirm', 'POST', {connection_code: values.get('code'), email: values.get('email')})
            setAuthorization(undefined); connection.reload()
          }, 'Gmail connected.')
        }}>
          <p className="muted">After consent, copy the email and connection code from the callback.</p>
          <label>Google-verified email<input required name="email" type="email"/></label>
          <label>Connection code<input required name="code" autoComplete="off"/></label>
          <button className="button primary" disabled={action.busy}>Confirm sender</button>
        </form>}
      </>}
  </Panel>
}

export function ApplicationDetail({ id, preparation }: {id: string; preparation: string}) {
  const path = `/applications/${id}`
  const item = useData<Application>(path)
  const audit = useData<Audit[]>(path + '/audit')
  const mayDraft = Boolean(item.data && !item.data.submitted_at && item.data.status !== 'submission_attempted')
  const approved = useData<ApprovedPreparation[]>(mayDraft ? path + '/approved-preparations' : null)
  const reminder = useData<Reminder>(item.data?.submitted_at ? path + '/reminder' : null)
  const action = useAction()
  const [channel, setChannel] = useState<'manual' | 'gmail'>('manual')
  const [selectedPreparation, setSelectedPreparation] = useState(preparation)
  const [status, setStatus] = useState('interview_scheduled')
  if (!item.data) return item.error ? <Notice error={item.error}/> : <Loading/>
  const application = item.data
  const draft = application.draft
  const compatible = approved.data || []
  const preferred = selectedPreparation || draft?.preparation_id
  const preparationValue = compatible.find(item => item.id === preferred)?.id
    || (compatible.length === 1 ? compatible[0].id : '')
  async function update(part: string, method: string, payload?: unknown, headers?: Record<string, string>) {
    const result = await save<Application>(path + part, method, payload, headers)
    item.setData(result); audit.reload()
    return result
  }
  const retry = application.latest_attempt?.retry_at
  const maySend = draft?.channel === 'gmail' && (application.status === 'approved' || application.status === 'submission_failed' && retry)
  const manualConfirmation = draft && (draft.channel === 'manual' && application.status === 'approved'
    || draft.channel === 'gmail' && application.status === 'submission_attempted' && application.latest_attempt?.outcome === 'unknown')
  return <>
    <a className="text-link back-link" href="#/applications"><ArrowLeft size={15}/> Application tracker</a>
    <PageTitle title={application.job_title || 'Application'} description={application.company || undefined}>
      <a className="button secondary-button" href={`#/jobs/${application.job_id}`}>View vacancy <ArrowUpRight size={16}/></a>
    </PageTitle>
    <Notice error={action.error || item.error} message={action.message}/>
    <div className="detail-grid">
      <div className="stack">
        <Panel title="Delivery preview" action={<Badge value={application.status}/>}>
          {draft ? <>
            {draft.channel === 'gmail' ? <><dl className="details">
              <div><dt>From</dt><dd>{draft.sender}</dd></div><div><dt>To</dt><dd>{draft.recipient}</dd></div>
              <div><dt>Subject</dt><dd>{draft.subject}</dd></div></dl><p className="plain-text message-box">{draft.body}</p></>
              : <><a className="button secondary-button" href={safeLink(draft.application_url)} target="_blank" rel="noreferrer">Open application portal <ArrowUpRight size={16}/></a>
              <h3>Prepared form answers</h3><Answers answers={draft.form_answers}/></>}
            <div className="attachment"><button className="button secondary-button" onClick={() => void action.run(() =>
              download(`${path}/drafts/${draft.id}/resume.pdf`, draft.attachment.filename))}><Download size={16}/> {draft.attachment.filename}</button>
              <span>Approved resume version {draft.resume_version} · {Math.ceil(draft.attachment.size / 1024)} KB</span></div>
            {draft.cover_letter && <details><summary>{draft.cover_letter_attachment?.filename || 'Cover letter'}</summary><p className="plain-text">{draft.cover_letter}</p></details>}
            {application.status === 'awaiting_approval' && <button className="button primary" disabled={action.busy} onClick={() =>
              void action.run(() => update('/approve', 'POST', {draft_id: draft.id}), 'Delivery draft approved.')}>Approve delivery draft</button>}
            {maySend && <div className="stack compact">
              {retry && <p className="muted">Retry available {formatDate(retry, true)}.</p>}
              <button className="button primary" disabled={action.busy || Boolean(retry && instant(retry) > new Date())}
                onClick={() => {
                  if (!window.confirm(`Send the approved application to ${draft.recipient}?`)) return
                  const slot = `delivery:${draft.id}:${application.latest_attempt?.number || 0}`
                  const key = sessionStorage.getItem(slot) || crypto.randomUUID()
                  sessionStorage.setItem(slot, key)
                  void action.run(() => update('/submit', 'POST', {draft_id: draft.id}, {'Idempotency-Key': key}))
                }}><Send size={16}/> {retry ? 'Retry approved email' : 'Send approved email'}</button>
            </div>}
            {manualConfirmation && <form className="stack compact" onSubmit={event => {
              event.preventDefault(); const form = new FormData(event.currentTarget)
              void action.run(() => update('/confirm-submission', 'POST', {draft_id: draft.id, confirmation: form.get('confirmation')}), 'Submission confirmation saved.')
            }}>
              <label>Submission confirmation<input name="confirmation" placeholder="Confirmation number or evidence from Sent" required maxLength={500}/></label>
              <button className="button primary" disabled={action.busy}>Record confirmed submission</button>
            </form>}
            {application.latest_attempt && <dl className="details attempt-details">
              <div><dt>Attempt {application.latest_attempt.number}</dt><dd>{label(application.latest_attempt.outcome)}</dd></div>
              <div><dt>Message ID</dt><dd className="wrap">{application.latest_attempt.provider_message_id || application.latest_attempt.message_id}</dd></div>
            </dl>}
          </> : <Empty title="No delivery draft yet" detail="Approve a resume in Application drafts, then prepare delivery."/>}
        </Panel>
        {mayDraft && <Panel title={draft ? 'Replace delivery draft' : 'Prepare delivery'}>
          <Notice error={approved.error}/>
          {approved.data?.length === 0 && <p>Approve a resume for this vacancy in <a className="text-link" href="#/drafts">Application drafts</a>.</p>}
          <form className="form-grid" onSubmit={event => {
            event.preventDefault(); const form = new FormData(event.currentTarget)
            void action.run(() => update('/drafts', 'POST', {preparation_id: form.get('preparation'), channel,
              recipient: channel === 'gmail' ? form.get('recipient') : null}), 'Review the new delivery preview.')
          }}>
            <label>Approved preparation<select required name="preparation" value={preparationValue}
              disabled={!compatible.length}
              onChange={event => setSelectedPreparation(event.target.value)}>
              <option value="">{approved.busy ? 'Loading preparations…' : 'Select a preparation'}</option>
              {compatible.map(item => <option key={item.id} value={item.id}>{item.job_title} · v{item.approved_version}</option>)}
            </select></label>
            <label>Delivery channel<select value={channel} onChange={event => setChannel(event.target.value as 'manual' | 'gmail')}>
              <option value="manual">Manual portal</option><option value="gmail">Gmail</option></select></label>
            {channel === 'gmail' && <label className="span-two">Recruiter email<input type="email" required name="recipient"/></label>}
            <div className="form-actions span-two"><button className="button primary" disabled={action.busy || !preparationValue}>Create delivery preview</button></div>
          </form>
        </Panel>}
        {application.submitted_at && <Panel title="Recruitment outcome">
          <p>Submission confirmed {formatDate(application.submitted_at, true)}{application.submission_reference && ` · ${application.submission_reference}`}</p>
          <form className="form-grid" onSubmit={event => {
            event.preventDefault(); const form = new FormData(event.currentTarget)
            const interview = String(form.get('interview') || '')
            void action.run(() => update('/outcome', 'PATCH', {status, note: form.get('note'), correct_previous: form.has('correct'),
              ...(status === 'interview_scheduled' && {interview_at: interview ? new Date(interview).toISOString() : null})}), 'Outcome saved.')
          }}>
            <label>Recruitment status<select value={status} onChange={event => setStatus(event.target.value)}>{outcomeStatuses.map(item => <option key={item} value={item}>{label(item)}</option>)}</select></label>
            {status === 'interview_scheduled' && <label>Interview date and time<input name="interview" type="datetime-local"/></label>}
            <label className="span-two">Outcome note<input name="note" required maxLength={500}/></label>
            <label className="check-field span-two"><input name="correct" type="checkbox"/> Correct the current outcome</label>
            <div className="form-actions span-two"><button className="button primary" disabled={action.busy}>Save outcome</button></div>
          </form>
          <form className="inline-form" onSubmit={event => {
            event.preventDefault(); const form = new FormData(event.currentTarget)
            void action.run(() => update('/responses', 'POST', {note: form.get('reply')}), 'Recruiter response recorded.')
          }}><input aria-label="Recruiter response" name="reply" required maxLength={500} placeholder="Recruiter response note"/>
            <button className="button secondary-button" disabled={action.busy}>Record response</button></form>
        </Panel>}
      </div>
      <div className="stack">
        {(application.status === 'discovered' || application.status === 'eligible') && <Panel title="Candidate shortlist"><button className="button primary"
          disabled={action.busy} onClick={() => void action.run(() => update('/shortlist', 'POST'), 'Added to your shortlist.')}>Shortlist vacancy</button></Panel>}
        {mayDraft && channel === 'gmail' && <GmailConnection/>}
        {application.submitted_at && <Panel title="Follow-up reminder">
          {reminder.data && <p>{formatDate(reminder.data.remind_at, true)} · {reminder.data.note} <Badge value={reminder.data.status}/></p>}
          <form className="stack compact" onSubmit={event => {
            event.preventDefault(); const form = new FormData(event.currentTarget)
            void action.run(async () => {
              await save(path + '/reminder', 'PUT', {remind_at: new Date(String(form.get('when'))).toISOString(), note: form.get('note')})
              reminder.reload(); audit.reload()
            }, 'Follow-up saved.')
          }}>
            <label>Follow-up date and time<input name="when" type="datetime-local" required/></label>
            <label>Reminder note<input name="note" required maxLength={500}/></label>
            <button className="button primary" disabled={action.busy}><CalendarPlus size={16}/> Save reminder</button>
          </form>
          {reminder.data && reminder.data.status !== 'dismissed' && <button className="button ghost full" onClick={() => void action.run(async () => {
            await save(path + '/reminder', 'DELETE'); reminder.reload(); audit.reload()
          })}>Dismiss reminder</button>}
        </Panel>}
        <Panel title="Application history"><Notice error={audit.error}/><div className="history">
          {[...(audit.data || [])].reverse().map((event, index) => <div key={index}><span><strong>{label(event.action)}</strong>
            <small>{formatDate(event.created_at, true)}</small></span>{event.detail && <small className="wrap">{event.detail}</small>}</div>)}
        </div></Panel>
      </div>
    </div>
  </>
}
