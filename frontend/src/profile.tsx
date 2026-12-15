import { Download, Plus, Trash2, Upload } from 'lucide-react'
import { useState } from 'react'
import { api, download, save, useAction, useData } from './api'
import { Background } from './overview'
import type { FactRecord, Profile, Resume, User } from './types'
import { Badge, Dialog, Empty, Loading, Notice, PageTitle, Panel, formatDate, label, splitValues } from './ui'

const qualifications = [
  { title: 'Education', kind: 'education', field: 'educations', fields: ['institution', 'degree', 'field_of_study', 'start_year', 'end_year'] },
  { title: 'Experience', kind: 'experience', field: 'experiences', fields: ['role', 'company', 'experience_type', 'start_date', 'end_date', 'description'] },
  { title: 'Projects', kind: 'projects', field: 'projects', fields: ['title', 'technologies', 'description'] },
  { title: 'Certifications', kind: 'certifications', field: 'certifications', fields: ['name', 'issuer', 'issue_year', 'credential_url'] },
] as const

export function ProfilePage({ user, changed, logout }: {user: User; changed: () => void; logout: () => void}) {
  const profile = useData<Profile>('/profile')
  const resumes = useData<Resume[]>('/resumes')
  const action = useAction()
  const [upload, setUpload] = useState(false)
  const [edit, setEdit] = useState<{ config: typeof qualifications[number]; record?: FactRecord }>()
  if (!profile.data) return profile.error ? <Notice error={profile.error}/> : <Loading/>
  const data = profile.data
  const prefs = data.job_preferences
  const confirmationKey = (name: string) => name.trim().toLowerCase().replace(/\s+/g, ' ')
  const confirmedSkills = new Set(data.evidences.filter(item => item.claim_type === 'skill'
    && item.source_type === 'candidate_confirmed').map(item => confirmationKey(item.claim_text)))
  return <>
    <PageTitle title="Candidate profile" description="Manage the facts and preferences used to match jobs and prepare applications.">
      <button className="button primary" onClick={() => setUpload(true)}><Upload size={17}/> Upload resume</button>
    </PageTitle>
    <Notice error={action.error || profile.error} message={action.message}/>
    <div className="grid-two">
      <Panel title="Personal details">
        <form className="form-grid" onSubmit={event => {
          event.preventDefault()
          const form = new FormData(event.currentTarget)
          void action.run(async () => {
            await save('/profile', 'PATCH', {full_name: form.get('full_name') || null, location: form.get('location') || null,
              phone: form.get('phone') || null, graduation_year: form.get('year') ? Number(form.get('year')) : null,
              summary: form.get('summary') || null})
            profile.reload(); changed()
          }, 'Profile saved.')
        }}>
          <label>Full name<input name="full_name" defaultValue={data.full_name || ''} maxLength={255}/></label>
          <label>Email<input readOnly value={user.email}/></label>
          <label>Location<input name="location" defaultValue={data.location || ''} maxLength={255}/></label>
          <label>Phone<input name="phone" type="tel" defaultValue={data.phone || ''} maxLength={50}/></label>
          <label>Graduation year<input name="year" type="number" min="1900" max="2200" defaultValue={data.graduation_year ?? ''}/></label>
          <label className="span-two">Professional summary<textarea name="summary" rows={3} defaultValue={data.summary || ''}/></label>
          <div className="form-actions span-two"><button className="button primary" disabled={action.busy}>Save profile</button></div>
        </form>
      </Panel>
      <Panel title="Job preferences">
        <form className="form-grid" onSubmit={event => {
          event.preventDefault(); const form = new FormData(event.currentTarget)
          void action.run(async () => {
            await save('/profile/preferences', 'PUT', { preferred_roles: splitValues(form.get('roles')),
              preferred_locations: splitValues(form.get('locations')), remote_only: form.has('remote'),
              work_authorization: form.get('authorization') || null, availability: form.get('availability') || null })
            profile.reload()
          }, 'Preferences saved.')
        }}>
          <label className="span-two">Preferred roles<input name="roles" defaultValue={prefs?.preferred_roles.join(', ')}/></label>
          <label className="span-two">Preferred locations<input name="locations" defaultValue={prefs?.preferred_locations.join(', ')}/></label>
          <label>Work authorization<input name="authorization" maxLength={120} defaultValue={prefs?.work_authorization || ''}/></label>
          <label>Availability<input name="availability" maxLength={100} defaultValue={prefs?.availability || ''}/></label>
          <label className="check-field span-two"><input name="remote" type="checkbox" defaultChecked={prefs?.remote_only}/> Remote roles only</label>
          <div className="form-actions span-two"><button className="button primary" disabled={action.busy}>Save preferences</button></div>
        </form>
      </Panel>
    </div>
    <div className="grid-two">
      <Panel title="Skills">
        <div className="stack compact">{data.skills.map(skill => <div className="job-line" key={skill.id}>
          <span className="line-title"><strong>{skill.name}</strong></span>
          <select aria-label={`Verification for ${skill.name}`} className="compact-select"
            value={skill.verification_status === 'verified' && !confirmedSkills.has(confirmationKey(skill.name))
              ? 'unconfirmed' : skill.verification_status} disabled={action.busy}
            onChange={event => void action.run(async () => {
              await save(`/profile/skills/${skill.id}`, 'PATCH', {verification_status: event.target.value}); profile.reload()
            })}>
            <option value="verified">Verified</option><option value="foundational">Foundational</option><option value="unconfirmed">Unconfirmed</option>
          </select><button className="icon-button" aria-label={`Remove ${skill.name}`} onClick={() => void action.run(async () => {
            await save(`/profile/skills/${skill.id}`, 'DELETE'); profile.reload()
          })}><Trash2 size={16}/></button>
        </div>)}</div>
        <form className="inline-form" onSubmit={event => {
          event.preventDefault()
          const element = event.currentTarget
          const form = new FormData(element)
          void action.run(async () => {
            await save('/profile/skills', 'POST', {name: form.get('skill'), verification_status: form.has('verified') ? 'verified' : 'unconfirmed'})
            element.reset(); profile.reload()
          })
        }}>
          <input name="skill" aria-label="Skill name" placeholder="Add a skill" required maxLength={120}/>
          <label className="check-field"><input name="verified" type="checkbox"/> Verified</label>
          <button className="button secondary-button" disabled={action.busy}><Plus size={16}/> Add skill</button>
        </form>
      </Panel>
      <Panel title="Resume library">
        <Notice error={resumes.error}/>
        {!resumes.data?.length && <Empty title="No resumes uploaded" detail="Upload a PDF to extract profile details."/>}
        {resumes.data?.map(resume => <div key={resume.id} className="resume-item">
          <header><strong>{resume.title}</strong><button className="icon-button" aria-label={`Delete ${resume.title}`} onClick={() => {
            if (window.confirm(`Delete ${resume.title} and all its uploaded versions?`)) void action.run(async () => {
              await save(`/resumes/${resume.id}`, 'DELETE'); resumes.reload(); profile.reload()
            })
          }}><Trash2 size={16}/></button></header>
          {[...resume.versions].reverse().map(version => <div className="job-line" key={version.id}>
            <span className="line-title"><strong>Version {version.version_number}</strong><span>{formatDate(version.created_at)}</span></span>
            {version.is_active && <Badge value="active"/>}
            <button className="icon-button" aria-label={`Download resume version ${version.version_number}`} onClick={() => void action.run(() =>
              download(`/resumes/${resume.id}/versions/${version.version_number}/pdf`, `resume-v${version.version_number}.pdf`))}><Download size={17}/></button>
          </div>)}
        </div>)}
      </Panel>
    </div>
    <div className="grid-two">{qualifications.map(config => <Panel title={config.title} key={config.kind} action={
      <button className="button secondary-button small" onClick={() => setEdit({config})}><Plus size={15}/> Add</button>
    }>
      {data[config.field].length === 0 && <p className="muted">No entries yet.</p>}
      {data[config.field].map(record => <div className="job-line" key={record.id}><span className="line-title"><strong>{String(record[config.fields[0]] || '')}</strong>
        <span>{String(record[config.fields[1]] || '')}</span></span><Badge value={record.is_verified ? 'verified' : 'unconfirmed'}/>
        <button className="button ghost small" onClick={() => setEdit({config, record})}>Edit</button></div>)}
    </Panel>)}</div>
    <div className="grid-two"><Background/><Panel title="Account data"><p>Remove your profile, resumes, drafts, application records and Gmail connection from this workspace.</p>
      <button className="button danger" onClick={() => {
        if (window.confirm('Permanently delete your account and its data?')) void action.run(async () => {
          await save('/auth/me', 'DELETE'); logout()
        })
      }}>Delete account</button></Panel></div>
    {upload && <Dialog title="Upload a PDF resume" close={() => setUpload(false)}>
      <form className="stack" onSubmit={event => {
        event.preventDefault(); const form = new FormData(event.currentTarget)
        if (!form.get('resume_id')) form.delete('resume_id')
        if (!form.get('title')) form.delete('title')
        void action.run(async () => {
          await api('/resumes/upload', {method: 'POST', body: form})
          setUpload(false); profile.reload(); resumes.reload(); changed()
        }, 'Resume uploaded. Review the extracted information.')
      }}>
        <label>PDF file<input type="file" name="file" accept=".pdf,application/pdf" required/></label>
        <label>Resume title<input name="title" maxLength={255}/></label>
        <label>Save as<select name="resume_id"><option value="">New resume</option>{resumes.data?.map(item => <option key={item.id} value={item.id}>New version of {item.title}</option>)}</select></label>
        <Notice error={action.error}/><button className="button primary" disabled={action.busy}>{action.busy ? 'Reading PDF…' : 'Upload PDF'}</button>
      </form>
    </Dialog>}
    {edit && <Dialog title={edit.record ? `Edit ${edit.config.title.toLowerCase()} entry` : `Add ${edit.config.title.toLowerCase()} entry`} close={() => setEdit(undefined)}>
      <form className="form-grid" onSubmit={event => {
        event.preventDefault()
        const fields = new FormData(event.currentTarget)
        const values: Record<string, unknown> = {is_verified: fields.has('verified')}
        for (const field of edit.config.fields) {
          const raw = fields.get(field)
          values[field] = field === 'technologies' ? splitValues(raw) : field.endsWith('_year') && raw ? Number(raw) : raw || null
        }
        void action.run(async () => {
          if (edit.record) await save(`/profile/records/${edit.config.kind}/${edit.record.id}`, 'PATCH', values)
          else await save(`/profile/${edit.config.kind}`, 'POST', values)
          setEdit(undefined); profile.reload()
        }, 'Profile entry saved.')
      }}>
        {edit.config.fields.map((field, index) => <label key={field}>{label(field)}
          {field === 'description' ? <textarea name={field} rows={3} defaultValue={String(edit.record?.[field] || '')}/>
          : field === 'experience_type' ? <select name={field} defaultValue={String(edit.record?.[field] || 'employment')}><option value="employment">Employment</option><option value="internship">Internship</option></select>
          : <input required={index === 0 || field === 'company'} name={field} type={field.endsWith('_year') ? 'number' : field.endsWith('_date') ? 'date' : 'text'}
            defaultValue={Array.isArray(edit.record?.[field]) ? (edit.record?.[field] as string[]).join(', ') : String(edit.record?.[field] || '')}/>}
        </label>)}
        <label className="check-field span-two"><input type="checkbox" name="verified" defaultChecked={edit.record?.is_verified ?? true}/> I confirm this information is accurate</label>
        <div className="span-two"><Notice error={action.error}/></div>
        <div className="form-actions span-two">{edit.record && <button type="button" className="button danger" onClick={() => {
          if (window.confirm('Delete this profile entry?')) void action.run(async () => {
            await save(`/profile/${edit.config.kind}/${edit.record?.id}`, 'DELETE'); setEdit(undefined); profile.reload()
          })
        }}>Delete entry</button>}<button className="button primary" disabled={action.busy}>Save entry</button></div>
      </form>
    </Dialog>}
  </>
}
