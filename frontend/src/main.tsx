import { AnalyticsPage, Overview } from './overview'
import { ApplicationsPage, ApplicationDetail } from './applications'
import { CalendarPage } from './calendar'
import { DraftDetail, DraftList } from './drafts'
import { JobDetail, JobsPage } from './jobs'
import { ProfilePage } from './profile'
import { api, hasSession, save, setSession, useAction, useData } from './api'
import { initials, Loading, Notice } from './ui'
import type { Profile, Reminder, User } from './types'
import { ArrowRight, BarChart3, Bell, BriefcaseBusiness, CalendarDays, ChevronDown, ClipboardCheck, FileText,
  LayoutDashboard, LogOut, Menu, Search, Sparkles, UserRound } from 'lucide-react'
import { useEffect, useState } from 'react'
import { createRoot } from 'react-dom/client'
import './styles.css'

const navigation = [
  { caption: 'Workspace', links: [
    ['Overview', '/', LayoutDashboard], ['Discover jobs', '/jobs', Search], ['Recommended', '/recommended', Sparkles],
    ['Application drafts', '/drafts', FileText], ['Approval queue', '/approvals', ClipboardCheck],
    ['Application tracker', '/applications', BriefcaseBusiness],
  ] },
  { caption: 'Planning', links: [
    ['Calendar', '/calendar', CalendarDays], ['Analytics', '/analytics', BarChart3], ['Candidate profile', '/profile', UserRound],
  ] },
] as const

function Brand() {
  return <div className="brand"><span className="brand-symbol"><BriefcaseBusiness size={20}/></span><strong>Apply<span>Ledger</span></strong></div>
}

function Auth({ done }: {done: () => void}) {
  const [register, setRegister] = useState(false)
  const action = useAction()
  return <main className="auth-layout">
    <div className="auth-side">
      <Brand/>
      <div className="auth-intro"><h1>A clearer way to manage your job search.</h1>
        <p>Discover eligible roles, prepare evidence-based applications, and keep every next step in view.</p></div>
      <div className="auth-art" aria-hidden="true"><i/><i/><i/><i/></div>
    </div>
    <div className="auth-form"><div>
      <h2>{register ? 'Create your account' : 'Sign in to ApplyLedger'}</h2>
      <p>{register ? 'Set up your candidate workspace.' : 'Open your candidate workspace.'}</p>
      <Notice error={action.error}/>
      <form className="stack" onSubmit={event => {
        event.preventDefault(); const fields = new FormData(event.currentTarget)
        const credentials = {email: fields.get('email'), password: fields.get('password')}
        void action.run(async () => {
          if (register) await save('/auth/register', 'POST', {...credentials, full_name: fields.get('full_name') || null})
          const access = await save<{access_token: string}>('/auth/login', 'POST', credentials)
          setSession(access.access_token)
          done()
        })
      }}>
        {register && <label>Full name<input name="full_name" autoComplete="name" maxLength={255}/></label>}
        <label>Email<input type="email" name="email" autoComplete="username" required/></label>
        <label>Password<input type="password" name="password" autoComplete={register ? 'new-password' : 'current-password'}
          minLength={register ? 8 : undefined} maxLength={128} required/></label>
        <button className="button primary full" disabled={action.busy} type="submit">{register ? 'Create account' : 'Sign in'} <ArrowRight size={17}/></button>
      </form>
      <p className="auth-switch">{register ? 'Already have an account?' : 'New to ApplyLedger?'} <button className="text-link" onClick={() => setRegister(!register)}>{register ? 'Sign in' : 'Create an account'}</button></p>
    </div></div>
  </main>
}

function Workspace({ user, logout }: {user: User; logout: () => void}) {
  const [hash, setHash] = useState(window.location.hash.slice(1) || '/')
  const [mobile, setMobile] = useState(false)
  const [notifications, setNotifications] = useState(false)
  const profile = useData<Profile>('/profile')
  const reminders = useData<Reminder[]>('/applications/reminders')
  useEffect(() => {
    const navigate = () => {
      setHash(window.location.hash.slice(1) || '/')
      setMobile(false); setNotifications(false)
      window.scrollTo(0, 0)
    }
    window.addEventListener('hashchange', navigate)
    return () => window.removeEventListener('hashchange', navigate)
  }, [])
  const [route, query = ''] = hash.split('?')
  const [, section, resource] = route.split('/')
  const displayName = profile.data?.full_name || user.email.split('@')[0]
  let page
  if (section === 'jobs' && resource) page = <JobDetail key={resource} id={resource}/>
  else if (section === 'jobs' || section === 'recommended') page = <JobsPage key={section} recommended={section === 'recommended'}/>
  else if (section === 'profile') page = <ProfilePage user={user} changed={profile.reload} logout={logout}/>
  else if (section === 'drafts') page = resource ? <DraftDetail key={resource} id={resource}/> : <DraftList/>
  else if (section === 'applications' && resource) page = <ApplicationDetail key={resource} id={resource} preparation={new URLSearchParams(query).get('preparation') || ''}/>
  else if (section === 'applications' || section === 'approvals') page = <ApplicationsPage key={section} approvals={section === 'approvals'}/>
  else if (section === 'analytics') page = <AnalyticsPage/>
  else if (section === 'calendar') page = <CalendarPage/>
  else page = <Overview name={displayName}/>

  const heading = navigation.flatMap(group => [...group.links]).find(([, href]) => href === '/' + section)?.[0] || 'Overview'
  return <div className="layout">
    <aside className={`sidebar ${mobile ? 'sidebar-open' : ''}`}>
      <a href="#/" aria-label="ApplyLedger overview"><Brand/></a>
      <nav aria-label="Workspace navigation">{navigation.map(group => <div className="nav-group" key={group.caption}>
        <div className="nav-caption">{group.caption}</div>
        {group.links.map(([name, href, Icon]) => {
          const active = href === '/' ? route === '/' : route === href || route.startsWith(href + '/')
          return <a key={href} href={'#' + href} aria-current={active ? 'page' : undefined} className={active ? 'active' : ''}>
            <Icon size={17} strokeWidth={1.8}/><span>{name}</span>
          </a>
        })}
      </div>)}</nav>
      <button className="logout" onClick={logout}><LogOut size={17}/> Sign out</button>
    </aside>
    {mobile && <button className="sidebar-overlay" aria-label="Close navigation" onClick={() => setMobile(false)}/>}
    <div className="workspace">
      <header className="topbar">
        <div><button className="icon-button menu-button" aria-label="Open navigation" onClick={() => setMobile(!mobile)}><Menu size={22}/></button>
          <span className="breadcrumb">Workspace <span>/</span> <strong>{heading}</strong></span></div>
        <div className="account-tools">
          <button className="icon-button notifications" aria-label="Follow-up notifications" aria-expanded={notifications} onClick={() => {
            if (!notifications) reminders.reload()
            setNotifications(!notifications)
          }}><Bell size={19}/>{Boolean(reminders.data?.length) && <i/>}</button>
          {notifications && <div className="notification-popover"><h3>Due follow-ups</h3><Notice error={reminders.error}/>
            {!reminders.data?.length ? <p className="muted">No follow-ups due.</p> : reminders.data.map(item =>
              <a className="job-line" href={`#/applications/${item.application_id}`} key={item.id}>{item.note}</a>)}
          </div>}
          <a href="#/profile" className="account-link"><span className="avatar">{initials(displayName)}</span>
            <span>{displayName}</span><ChevronDown size={15}/></a>
        </div>
      </header>
      <main className="content">{page}</main>
    </div>
  </div>
}

function App() {
  const [active, setActive] = useState(hasSession)
  const [user, setUser] = useState<User>()
  const [error, setError] = useState('')
  function logout() { setUser(undefined); setSession(null); setActive(false) }
  useEffect(() => {
    window.addEventListener('session-expired', logout)
    return () => window.removeEventListener('session-expired', logout)
  }, [])
  useEffect(() => {
    if (!active) return
    const controller = new AbortController()
    api<User>('/auth/me', {signal: controller.signal}).then(value => {
      if (!controller.signal.aborted) setUser(value)
    }).catch(error => {
      if (!controller.signal.aborted && hasSession()) { setError(error.message); setActive(false) }
    })
    return () => controller.abort()
  }, [active])
  if (!active) return <>{error && <Notice error={error}/>}<Auth done={() => {setError(''); setActive(true)}}/></>
  return user ? <Workspace user={user} logout={logout}/> : <Loading/>
}

createRoot(document.getElementById('root')!).render(<App />)
