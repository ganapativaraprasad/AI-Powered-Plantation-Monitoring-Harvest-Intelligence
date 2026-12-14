import { lazy, Suspense, useEffect, useState, type FormEvent } from 'react'
import { Activity, ArrowRight, Bell, BookOpen, ClipboardCheck, ClipboardList, Globe2, Home, Leaf, LogOut, MapPinned, Menu, ScanLine, Sprout, X } from 'lucide-react'
import { Link, NavLink, Navigate, Route, Routes, useLocation } from 'react-router-dom'
import { api, login, logout, refreshSession, errorMessage, type User } from './api'
import { Areas, Dashboard, NewSurvey, SurveyList } from './Dashboard'
import { SurveyPage } from './Survey'
const Performance = lazy(() => import('./Performance').then(module => ({default: module.Performance})))
import { Empty, Header, Panel, Pending, prettyDate, useData } from './shared'
import type { Notice } from './types'

function Brand(){return <div className="brand"><span className="brand-icon"><Leaf size={23}/></span><div><strong>Plantation</strong><span>Intelligence</span></div></div>}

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
  return <><Header title="Notifications"/><Panel title="Survey updates">{error||!data?<Pending error={error}/>:data.length?<div className="work-list">{data.map(n=><div className="notice-row" key={n._id}><span className="work-icon"><Bell size={17}/></span><div><Link to={'/surveys/'+n.survey_id}>{n.message}</Link><small>{prettyDate(n.created_at)}</small></div>{!n.read&&<button className="text-button" onClick={()=>{void api.patch('/notifications/'+n._id).then(reload).catch(reload)}}>Mark read</button>}</div>)}</div>:<Empty>No notifications yet.</Empty>}</Panel></>
}

function Shell({user,signout}: {user:User;signout:()=>Promise<void>}){
  const manager=user.role==='manager'
  const [telugu,setTelugu]=useState(false),[drawer,setDrawer]=useState(false),[error,setError]=useState('')
  const location=useLocation()
  useEffect(()=>{setDrawer(false)},[location.pathname])
  const notices=useData<Notice[]>('/notifications',20000)
  const nav=manager?[
    ['Overview','అవలోకనం','/',Home],['Supervisors & areas','పర్యవేక్షకులు, ప్రాంతాలు','/areas',MapPinned],
    ['Survey reviews','సర్వే సమీక్షలు','/reviews',ClipboardList],['Harvest decisions','కోత నిర్ణయాలు','/decisions',ClipboardCheck],
    ['Approved plans','ఆమోదించిన ప్రణాళికలు','/plans',Sprout],
  ] as const:[
    ['Overview','అవలోకనం','/',Home],['Survey areas','సర్వే ప్రాంతాలు','/areas',MapPinned],
    ['Upload images','చిత్రాలను అప్‌లోడ్ చేయండి','/uploads',ScanLine],
    ['AI results','AI ఫలితాలు','/results',Activity],['Review & send','సమీక్షించి పంపండి','/review-send',ClipboardCheck],
  ] as const
  return <div className="app-shell">
    <a className="skip" href="#content">Skip to content</a>
    {drawer&&<button className="scrim" onClick={()=>setDrawer(false)} aria-label="Close navigation"/>}
    <aside className={drawer?'sidebar open':'sidebar'}><Link to="/" className="home-brand"><Brand/></Link>
      <button className="icon-button side-close" aria-label="Close navigation" onClick={()=>setDrawer(false)}><X size={20}/></button>
      <nav aria-label="Main navigation">
        {nav.map(([word,translation,to,Icon])=><NavLink end={to==='/'} to={to} key={to}><Icon size={19}/>{telugu?translation:word}</NavLink>)}
        <div className="nav-rule"/>
        <NavLink to="/history"><BookOpen size={19}/>{telugu?'చరిత్ర':'Survey history'}</NavLink>
        <NavLink to="/performance"><Activity size={19}/>{telugu?'మోడల్ పనితీరు':'Model Performance'}</NavLink>
      </nav>
      <div className="sidebar-footer"><div className="avatar">{user.name[0]}</div><div><strong>{user.name}</strong><span>{manager?'Manager':'Supervisor'}</span></div></div>
    </aside>
    <div className="workspace">
      <header className="topbar"><div className="top-left"><button className="icon-button menu-toggle" aria-label="Open navigation" onClick={()=>setDrawer(true)}><Menu size={22}/></button><span>{manager?'Management workspace':'Field workspace'}</span></div>
        <div className="top-actions"><button className="language" aria-label="Switch navigation language" onClick={()=>setTelugu(v=>!v)}><Globe2 size={17}/>{telugu?'తెలుగు':'English'}</button>
          <Link className="icon-button notice-trigger" to="/notifications" aria-label="Notifications"><Bell size={20}/>{notices.data?.some(n=>!n.read)&&<i/>}</Link>
          <button className="icon-button" aria-label="Sign out" title="Sign out" onClick={()=>{void signout().catch(err=>setError(errorMessage(err)))}}><LogOut size={19}/></button></div>
      </header>
      <main id="content" className="content">
        {error&&<p className="alert" role="alert">{error}</p>}
        <Routes>
          <Route index element={<Dashboard user={user} telugu={telugu}/>}/>
          <Route path="/areas" element={<Areas manager={manager}/>}/>
          {!manager&&<Route path="/areas/new" element={<NewSurvey/>}/>}
          {!manager&&<Route path="/uploads" element={<SurveyList title="Upload survey images" kind="all" step="upload"/>}/>}
          {!manager&&<Route path="/results" element={<SurveyList title="AI analysis results" kind="all"/>}/>}
          {!manager&&<Route path="/review-send" element={<SurveyList title="Review & send to manager" kind="all" step="review"/>}/>}
          {manager&&<Route path="/reviews" element={<SurveyList title="Survey reviews" kind="reviews"/>}/>}
          {manager&&<Route path="/decisions" element={<SurveyList title="Harvest decisions" kind="decisions"/>}/>}
          {manager&&<Route path="/plans" element={<SurveyList title="Approved harvest plans" kind="plans"/>}/>}
          <Route path="/history" element={<SurveyList title="Survey history" kind="all"/>}/>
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
