import { lazy, Suspense, useEffect, useLayoutEffect, useState, type FormEvent } from 'react'
import { ArrowRight, BarChart3, Bell, ChevronDown, CircleHelp, ClipboardCheck, ClipboardList, FileText, LayoutGrid, Leaf, LogOut, MapPin, Menu, Search, Send, Sprout, Upload, UserRound, X } from 'lucide-react'
import { Link, NavLink, Navigate, Route, Routes, useLocation, useNavigate } from 'react-router-dom'
import { api, login, logout, refreshSession, errorMessage, type User } from './api'
import { Areas, Dashboard, NewSurvey, SurveyList } from './Dashboard'
import { SurveyPage } from './Survey'
const Performance = lazy(() => import('./Performance').then(module => ({default: module.Performance})))
import { Empty, Header, Panel, Pending, prettyDate, useData } from './shared'
import type { Notice } from './types'

function Brand(){return <div className="brand"><span className="brand-icon"><Leaf size={25}/></span><strong>Plantation Intelligence</strong></div>}

function SignIn({signed}: {signed:(u:User)=>void}){
  const [pending,setPending]=useState(false)
  const [error,setError]=useState('')
  async function submit(e:FormEvent<HTMLFormElement>){
    e.preventDefault()
    const form=new FormData(e.currentTarget)
    setPending(true);setError('')
    try{signed(await login(String(form.get('email')),String(form.get('password'))))}
    catch(err){setError(errorMessage(err))}finally{setPending(false)}
  }
  return <main className="login-page"><div className="login-card"><Brand/><h1>Sign in</h1><p>Open your plantation workspace.</p>
    <form className="form" onSubmit={submit}>
      <label>Email address<input name="email" type="email" required autoComplete="username"/></label>
      <label>Password<input name="password" type="password" required autoComplete="current-password"/></label>
      {error&&<p className="alert" role="alert">{error}</p>}
      <button className="button" disabled={pending}>{pending?'Signing in…':'Continue'} <ArrowRight size={17}/></button>
    </form></div><div className="login-side"><div className="login-emblem"><Sprout size={60}/></div><h2>Field surveys.<br/>Harvest decisions.</h2><p>Review plantation evidence and coordinate harvest work from one place.</p></div></main>
}

function Notifications(){
  const {data,error,reload}=useData<Notice[]>('/notifications')
  const [updating,setUpdating]=useState('')
  const [updateError,setUpdateError]=useState('')
  async function markRead(notice: Notice) {
    setUpdating(notice._id);setUpdateError('')
    try { await api.patch('/notifications/'+notice._id);reload() }
    catch (error) { setUpdateError(errorMessage(error)) }
    finally { setUpdating('') }
  }
  return <>
    <Header title="Notifications" intro="Follow survey submissions and harvest decisions."/>
    <Panel title="Survey Updates">
      {updateError&&<p className="alert" role="alert">{updateError}</p>}
      {error||!data?<Pending error={error} retry={reload}/>:data.length?<div className="work-list">
        {data.map(notice=><div className="notice-row" key={notice._id}>
          <span className="work-icon"><Bell size={17}/></span>
          <div><Link to={'/surveys/'+notice.survey_id}>{notice.message}</Link><small>{prettyDate(notice.created_at)}</small></div>
          {!notice.read&&<button className="text-button" disabled={Boolean(updating)} onClick={()=>void markRead(notice)}>Mark read</button>}
        </div>)}
      </div>:<Empty>No notifications yet.</Empty>}
    </Panel>
  </>
}

function Shell({user,signout}: {user:User;signout:()=>Promise<void>}){
  const manager=user.role==='manager'
  const [telugu,setTelugu]=useState(()=>localStorage.getItem('plantation-language')==='te'),[drawer,setDrawer]=useState(false),[error,setError]=useState('')
  const location=useLocation()
  const navigate=useNavigate()
  useLayoutEffect(()=>{window.scrollTo(0,0)},[location.pathname])
  const [menu,setMenu]=useState<'help'|'account'|null>(null)
  useEffect(()=>{setDrawer(false);setMenu(null)},[location.pathname,location.search])
  useEffect(()=>{localStorage.setItem('plantation-language',telugu?'te':'en')},[telugu])
  const notices=useData<Notice[]>('/notifications',20000)
  const nav=manager?[
    ['Overview','అవలోకనం','/',LayoutGrid],['Supervisors & Areas','పర్యవేక్షకులు, ప్రాంతాలు','/areas',MapPin],
    ['Survey Reviews','సర్వే సమీక్షలు','/reviews',ClipboardList],['Harvest Decisions','కోత నిర్ణయాలు','/decisions',ClipboardCheck],
    ['Approved Plans','ఆమోదించిన ప్రణాళికలు','/plans',Sprout],
  ] as const:[
    ['Overview','అవలోకనం','/',LayoutGrid],['Survey Areas','సర్వే ప్రాంతాలు','/areas',MapPin],
    ['Upload Images','చిత్రాలను అప్‌లోడ్ చేయండి','/uploads',Upload],
    ['AI Results','AI ఫలితాలు','/results',BarChart3],['Review & Send','సమీక్షించి పంపండి','/review-send',Send],
  ] as const
  const match=location.pathname.match(/^[/]surveys[/][^/]+(?:[/]([^/]+))?$/)
  const detailNav=match && (manager ? (match[1]==='decision'?'/decisions':'/reviews')
    : (match[1]==='upload'?'/uploads':match[1]==='review'?'/review-send':'/results'))
  return <div className="app-shell">
    <a className="skip" href="#content">Skip to content</a>
    <header className="topbar">
      <div className="top-left"><button className="icon-button menu-toggle" aria-label="Open navigation" onClick={()=>setDrawer(true)}><Menu size={20}/></button><Link to="/" className="home-brand"><Brand/></Link></div>
      <form className="top-search" role="search" onSubmit={event=>{
        event.preventDefault()
        const query=String(new FormData(event.currentTarget).get('q')||'').trim()
        navigate('/history'+(query?'?q='+encodeURIComponent(query):''))
      }}><Search size={15}/><input type="search" aria-label="Search surveys" name="q" maxLength={100} placeholder="Search"/></form>
      <div className="top-actions" onKeyDown={event=>{if(event.key==='Escape')setMenu(null)}}>
        <Link className="icon-button notice-trigger" to="/notifications" aria-label="Notifications"><Bell size={17}/>{notices.data?.some(n=>!n.read)&&<i/>}</Link>
        <div className="top-menu"><button type="button" className="icon-button" title="Help" aria-label="Help" aria-expanded={menu==='help'} onClick={()=>setMenu(menu==='help'?null:'help')}><CircleHelp size={17}/></button>
          {menu==='help'&&<div className="top-popover"><Link to="/history">Reports</Link><Link to="/performance">Model Performance</Link></div>}</div>
        <div className="language-options" aria-label="Navigation language"><button className="language" aria-pressed={!telugu} onClick={()=>setTelugu(false)}>English</button><button className="language" aria-pressed={telugu} onClick={()=>setTelugu(true)}>తెలుగు</button></div>
        <div className="top-menu"><button type="button" className="role-button" aria-label="Account" aria-expanded={menu==='account'} onClick={()=>setMenu(menu==='account'?null:'account')}><UserRound size={15}/><span>{manager?'Manager':'Supervisor'}</span><ChevronDown size={13}/></button>
          {menu==='account'&&<div className="top-popover"><strong>{user.name}</strong><button onClick={()=>{void signout().catch(err=>setError(errorMessage(err)))}}><LogOut size={15}/>Sign out</button></div>}</div>
      </div>
    </header>
    {drawer&&<button className="scrim" onClick={()=>setDrawer(false)} aria-label="Close navigation"/>}
    <aside className={drawer?'sidebar open':'sidebar'}>
      <button className="icon-button side-close" aria-label="Close navigation" onClick={()=>setDrawer(false)}><X size={20}/></button>
      <nav aria-label="Main navigation">
        {nav.map(([word,translation,to,Icon])=><NavLink end={to==='/'} to={to} key={to} className={({isActive})=>isActive||detailNav===to?'active':undefined} aria-current={detailNav===to?'page':undefined}><Icon size={16}/>{telugu?translation:word}</NavLink>)}
        <NavLink to="/history" className={({isActive})=>isActive||location.pathname==='/performance'?'active':undefined}><FileText size={16}/>{telugu?'నివేదికలు':'Reports'}</NavLink>
      </nav>
    </aside>
    <div className="workspace">
      <main id="content" className="content">
        {error&&<p className="alert" role="alert">{error}</p>}
        <Routes>
          <Route index element={<Dashboard user={user} telugu={telugu}/>}/>
          <Route path="/areas" element={manager?<Areas/>:<NewSurvey/>}/>
          {!manager&&<Route path="/areas/new" element={<NewSurvey/>}/>}
          {!manager&&<Route path="/uploads" element={<SurveyList kind="uploads"/>}/>}
          {!manager&&<Route path="/results" element={<SurveyList kind="results"/>}/>}
          {!manager&&<Route path="/review-send" element={<SurveyList kind="review-send"/>}/>}
          {manager&&<Route path="/reviews" element={<SurveyList kind="reviews"/>}/>}
          {manager&&<Route path="/decisions" element={<SurveyList kind="decisions"/>}/>}
          {manager&&<Route path="/plans" element={<SurveyList kind="plans"/>}/>}
          <Route path="/history" element={<SurveyList kind="reports"/>}/>
          <Route path="/surveys/:id/:step?" element={<SurveyPage user={user}/>}/>
          <Route path="/performance" element={<Suspense fallback={<Pending/>}><Performance user={user}/></Suspense>}/>
          <Route path="/notifications" element={<Notifications/>}/>
          <Route path="*" element={<Navigate to="/" replace/>}/>
        </Routes>
      </main>
    </div>
  </div>
}
export function App(){
  const [user,setUser]=useState<User|null|undefined>(undefined)
  useEffect(()=>{
    let alive=true
    void refreshSession().then(u=>{if(alive)setUser(u)}).catch(()=>{if(alive)setUser(null)})
    const expired=()=>setUser(null)
    window.addEventListener('plantation:expired',expired)
    return()=>{alive=false;window.removeEventListener('plantation:expired',expired)}
  },[])
  if(user===undefined)return <Pending/>
  if(!user)return <SignIn signed={setUser}/>
  return <Shell user={user} signout={async()=>{await logout();setUser(null)}}/>
}
