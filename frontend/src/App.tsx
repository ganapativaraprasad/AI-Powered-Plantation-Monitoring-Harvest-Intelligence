import { t, setLanguage, isTelugu } from './language'
import { lazy, Suspense, useEffect, useLayoutEffect, useState, type FormEvent } from 'react'
import { ArrowRight, BarChart3, Bell, ChevronDown, CircleHelp, ClipboardCheck, ClipboardList, FileText, LayoutGrid, Leaf, LogOut, MapPin, Menu, Search, Send, Sprout, Upload, UserRound, X } from 'lucide-react'
import { Link, NavLink, Navigate, Route, Routes, useLocation, useNavigate } from 'react-router-dom'
import { api, login, logout, refreshSession, errorMessage, type User } from './api'
import { Areas, Dashboard, SurveyList } from './Dashboard'
import { SurveyPage } from './Survey'
import { AnalysisReports, reportPath, reportTitles } from './AnalysisReports'
import { Empty, Header, Panel, PasswordField, Pending, label, prettyDate, useData } from './shared'
import type { Notice } from './types'
import { ScreenPopover } from './popups'
import { Pager, type Page } from './farmers/tables'
import { StaffManagement } from './Administration'
import { FarmAssignments } from './FieldAssignments'
import { AccountProfile, type AccountDetails } from './Profile'

const SurveyAreas = lazy(() => import('./SurveyAreas'))
const registry = () => import('./farmers/Directory')
const farmPages = () => import('./farmers/FarmPage')
const Farmers = lazy(() => registry().then(module => ({default:module.Farmers})))
const FarmerForm = lazy(() => registry().then(module => ({default:module.FarmerForm})))
const FarmerEditPage = lazy(() => registry().then(module => ({default:module.FarmerEditPage})))
const FarmerProfile = lazy(() => registry().then(module => ({default:module.FarmerProfile})))
const FarmForm = lazy(() => registry().then(module => ({default:module.FarmForm})))
const FarmEditPage = lazy(() => registry().then(module => ({default:module.FarmEditPage})))
const FarmList = lazy(() => registry().then(module => ({default:module.FarmList})))
const FarmerHome = lazy(() => farmPages().then(module => ({default:module.FarmerHome})))
const FarmPage = lazy(() => farmPages().then(module => ({default:module.FarmPage})))
const FarmSurveyForm = lazy(() => farmPages().then(module => ({default:module.FarmSurveyForm})))
const FarmSurveys = lazy(() => farmPages().then(module => ({default:module.FarmSurveys})))
const Harvests = lazy(() => import('./farmers/Harvests').then(module => ({default:module.Harvests})))

function Brand(){return <div className="brand"><span className="brand-icon"><Leaf size={25}/></span><strong>{t("Plantation Intelligence")}</strong></div>}

function SignIn({signed}: {signed:(u:User)=>void}){
  const [te,switchLogin]=useState(isTelugu)
  const [pending,setPending]=useState(false)
  const [error,setError]=useState('')
  async function submit(e:FormEvent<HTMLFormElement>){
    e.preventDefault()
    const form=new FormData(e.currentTarget)
    setPending(true);setError('')
    try{signed(await login(String(form.get('email')),String(form.get('password'))))}
    catch(err){setError(errorMessage(err))}finally{setPending(false)}
  }
  return <main className="login-page"><div className="login-card"><div className="login-head"><Brand/><button type="button" className="button secondary" onClick={()=>{setLanguage(!te);switchLogin(!te)}}>{te?"English":"తెలుగు"}</button></div><h1>{t("Sign in")}</h1><p>{t("Open your plantation workspace.")}</p>
    <form className="form" onSubmit={submit}>
      <label>{t("Username, email or Farmer ID")}<input name="email" type="text" required autoComplete="username" autoCapitalize="none" spellCheck={false}/></label>
      <PasswordField label="Password" name="password" required autoComplete="current-password"/>
      {error&&<p className="alert" role="alert">{error}</p>}
      <button className="button" disabled={pending}>{pending?t('Signing in…'):t('Continue')} <ArrowRight size={17}/></button>
    </form></div><div className="login-side"><div className="login-emblem"><Sprout size={60}/></div><h2>{t("Field surveys.")}<br/>{t("Harvest decisions.")}</h2><p>{t("Review plantation evidence and coordinate harvest work from one place.")}</p></div></main>
}

function Notifications(){
  const [offset,setOffset]=useState(0),[limit,setLimit]=useState(10)
  const {data,error,reload}=useData<Page<Notice>>('/notifications/page?offset='+offset+'&limit='+limit)
  const [updating,setUpdating]=useState('')
  const [updateError,setUpdateError]=useState('')
  async function markRead(notice: Notice) {
    setUpdating(notice._id);setUpdateError('')
    try { await api.patch('/notifications/'+notice._id);reload() }
    catch (error) { setUpdateError(errorMessage(error)) }
    finally { setUpdating('') }
  }
  return <>
    <Header title={t("Notifications")} intro={t("Follow survey submissions and harvest decisions.")}/>
    <Panel title={t("Survey Updates")}>
      {updateError&&<p className="alert" role="alert">{updateError}</p>}
      {error||!data?<Pending error={error} retry={reload}/>:data.items.length?<div className="work-list">
        {data.items.map(notice=><div className="notice-row" key={notice._id}>
          <span className="work-icon"><Bell size={17}/></span>
          <div><Link to={notice.report_kind
            ?reportPath(notice.survey_id,notice.report_kind,notice.report_kind==='harvest'&&notice.status==='submitted')
            :'/surveys/'+notice.survey_id}>
            {notice.report_kind?notice.subject+' · '+t(reportTitles[notice.report_kind])+' · '+label(notice.status):notice.status?notice.subject+' · '+label(notice.status):notice.message}
          </Link><small>{prettyDate(notice.created_at)}</small></div>
          {!notice.read&&<button className="text-button" disabled={Boolean(updating)} onClick={()=>void markRead(notice)}>{t("Mark read")}</button>}
        </div>)}
      </div>:<Empty>{t("No notifications yet.")}</Empty>}
      {data&&data.total>10&&<Pager total={data.total} offset={offset} limit={limit} change={(start,size)=>{setOffset(start);setLimit(size)}}/>}
    </Panel>
  </>
}

function Shell({user,signout,onUserChange}: {user:User;signout:()=>Promise<void>;onUserChange:(user:User)=>void}){
  const admin=user.role==='admin'
  const manager=user.role==='manager'
  const farmer=user.role==='farmer'
  const [telugu,setTelugu]=useState(()=>localStorage.getItem('plantation-language')==='te'),[drawer,setDrawer]=useState(false),[error,setError]=useState('')
  const location=useLocation()
  const navigate=useNavigate()
  useLayoutEffect(()=>{window.scrollTo(0,0)},[location.pathname])
  const [menu,setMenu]=useState<'help'|'account'|null>(null)
  useEffect(()=>{setDrawer(false);setMenu(null)},[location.pathname,location.search])
  function chooseLanguage(te:boolean){setLanguage(te);setTelugu(te)}
  function updateUser(next:User){
    if(next.language&&next.language!==user.language)chooseLanguage(next.language==='te')
    onUserChange(next)
  }
  const account=useData<AccountDetails>('/account/me')
  const noticesEnabled=account.data?.preferences.notifications_enabled!==false
  const notices=useData<Notice[]>(admin||!noticesEnabled?'':'/notifications',20000)
  const nav=admin?[
    ['Overview','అవలోకనం','/',LayoutGrid],['Staff management','సిబ్బంది నిర్వహణ','/staff',UserRound],['Farm assignments','తోటల కేటాయింపు','/farm-assignments',MapPin],
  ] as const:farmer?[
    ['Overview','అవలోకనం','/',LayoutGrid],['My Farms','నా తోటలు','/my-farms',MapPin],['My Surveys','నా సర్వేలు','/my-surveys',ClipboardList],
    ['My Harvests','నా కోతలు','/my-harvests',Sprout],['My Profile','నా ప్రొఫైల్','/my-profile',UserRound],
  ] as const:manager?[
    ['Overview','అవలోకనం','/',LayoutGrid],['Farmers','రైతులు','/farmers',UserRound],['Supervisors & Areas','పర్యవేక్షకులు, ప్రాంతాలు','/areas',MapPin],
    ['Supervisor management','పర్యవేక్షకుల నిర్వహణ','/staff',UserRound],['Farm assignments','తోటల కేటాయింపు','/farm-assignments',MapPin],
    ['Survey Reviews','సర్వే సమీక్షలు','/reviews',ClipboardList],['Harvest Decisions','కోత నిర్ణయాలు','/decisions',ClipboardCheck],
    ['Approved Plans','ఆమోదించిన ప్రణాళికలు','/plans',Sprout],
  ] as const:[
    ['Overview','అవలోకనం','/',LayoutGrid],['Farmers','రైతులు','/farmers',UserRound],['Survey Areas','సర్వే ప్రాంతాలు','/areas',MapPin],
    ['My assignments','నా కేటాయింపులు','/my-assignments',ClipboardCheck],
    ['Upload Images','చిత్రాలను అప్‌లోడ్ చేయండి','/uploads',Upload],
    ['AI Results','AI ఫలితాలు','/results',BarChart3],['Review & Send','సమీక్షించి పంపండి','/review-send',Send],
  ] as const
  const match=location.pathname.match(/^[/]surveys[/][^/]+(?:[/]([^/]+))?$/)
  const detailNav=match && (farmer?'/my-surveys':manager ? (match[1]==='decision'?'/decisions':'/reviews')
    : (match[1]==='upload'?'/uploads':match[1]==='review'?'/review-send':'/results'))
  return <div className="app-shell" data-theme={account.data?.preferences.theme}>
    <a className="skip" href="#content">{t("Skip to content")}</a>
    <header className="topbar">
      <div className="top-left"><button className="icon-button menu-toggle" aria-label={t("Open navigation")} onClick={()=>setDrawer(true)}><Menu size={20}/></button><Link to="/" className="home-brand"><Brand/></Link></div>
      {!admin&&<form className="top-search" role="search" onSubmit={event=>{
        event.preventDefault()
        const query=String(new FormData(event.currentTarget).get('q')||'').trim()
        navigate((farmer?'/my-surveys':'/history')+(query?'?q='+encodeURIComponent(query):''))
      }}><Search size={15}/><input type="search" aria-label={t("Search surveys")} name="q" maxLength={100} placeholder={t("Search")}/></form>}
      <div className="top-actions" onKeyDown={event=>{if(event.key==='Escape')setMenu(null)}}>
        {!admin&&<Link className="icon-button notice-trigger" to="/notifications" aria-label={t("Notifications")}><Bell size={17}/>{noticesEnabled&&notices.data?.some(n=>!n.read)&&<i/>}</Link>}
        {!farmer&&!admin&&<div className="top-menu"><button type="button" className="icon-button" title={t("Help")} aria-label={t("Help")} aria-expanded={menu==='help'} onClick={()=>setMenu(menu==='help'?null:'help')}><CircleHelp size={17}/></button>
          {menu==='help'&&<ScreenPopover className="top-popover" matchAnchor={false} onDismiss={()=>setMenu(null)}><Link to="/history">{t("Reports")}</Link></ScreenPopover>}</div>}
        <div className="language-options" aria-label={t("Navigation language")}><button className="language" aria-pressed={!telugu} onClick={()=>chooseLanguage(false)}>English</button><button className="language" aria-pressed={telugu} onClick={()=>chooseLanguage(true)}>తెలుగు</button></div>
        <div className="top-menu"><button type="button" className="role-button" aria-label={t("Account")} aria-expanded={menu==='account'} onClick={()=>setMenu(menu==='account'?null:'account')}><UserRound size={15}/><span>{admin?t('Administrator'):farmer?t('Farmer'):manager?t('Manager'):t('Supervisor')}</span><ChevronDown size={13}/></button>
          {menu==='account'&&<ScreenPopover className="top-popover account-popover" matchAnchor={false} onDismiss={()=>setMenu(null)}><strong>{user.name}</strong><Link to={farmer?'/my-profile':'/account'}><UserRound size={15}/>{t('My Profile')}</Link>{farmer&&<Link to="/account">{t('Account details')}</Link>}<button onClick={()=>{void signout().catch(err=>setError(errorMessage(err)))}}><LogOut size={15}/>{t("Sign out")}</button></ScreenPopover>}</div>
      </div>
    </header>
    {drawer&&<button className="scrim" onClick={()=>setDrawer(false)} aria-label={t("Close navigation")}/>}
    <aside className={drawer?'sidebar open':'sidebar'}>
      <button className="icon-button side-close" aria-label={t("Close navigation")} onClick={()=>setDrawer(false)}><X size={20}/></button>
      <nav aria-label={t("Main navigation")}>
        <small className="nav-caption">{t("Field work")}</small>{nav.map(([word,translation,to,Icon])=><NavLink end={to==='/'} to={to} key={to} className={({isActive})=>isActive||detailNav===to?'active':undefined} aria-current={detailNav===to?'page':undefined}><Icon size={16}/>{telugu?translation:word}</NavLink>)}
        {!farmer&&!admin&&<><small className="nav-caption">{t("Records")}</small>
          <NavLink to="/history"><FileText size={16}/>{telugu?'నివేదికలు':t('Reports')}</NavLink></>}
        {!farmer&&<NavLink to="/account"><UserRound size={16}/>{t('My Profile')}</NavLink>}
      </nav>
    </aside>
    <div className="workspace">
      <main id="content" className="content">
        {error&&<p className="alert" role="alert">{error}</p>}
        <Suspense fallback={<Pending/>}>{admin?<Routes>
          <Route index element={<AdminOverview/>}/>
          <Route path="/staff" element={<StaffManagement user={user}/>}/>
          <Route path="/farm-assignments" element={<FarmAssignments user={user}/>}/>
          <Route path="/account" element={<AccountProfile user={user} signout={signout} onUserChange={updateUser} telugu={telugu} chooseLanguage={chooseLanguage} account={account}/>}/>
          <Route path="*" element={<Navigate to="/" replace/>}/>
        </Routes>:<Routes>
          <Route index element={farmer?<FarmerHome/>:<Dashboard user={user} telugu={telugu}/>}/>
          {!farmer&&<Route path="/farmers" element={<Farmers user={user}/>}/>}
          {!farmer&&<Route path="/farmers/:farmerId/:tab?" element={<FarmerProfile user={user} signout={signout}/>}/>}
          {user.role==='supervisor'&&<Route path="/farmers/new" element={<FarmerForm user={user}/>}/>}
          {user.role==='supervisor'&&<Route path="/farmers/:farmerId/edit" element={<FarmerEditPage user={user} onUserChange={updateUser}/>}/>}
          {user.role==='supervisor'&&<Route path="/farmers/:farmerId/new-farm" element={<FarmForm/>}/>}
          {user.role==='supervisor'&&<Route path="/farms/:farmId/edit" element={<FarmEditPage/>}/>}
          <Route path="/farms/:farmId/:tab?" element={<FarmPage user={user}/>}/>
          {!manager&&<Route path="/farms/:farmId/new-survey" element={<FarmSurveyForm user={user}/>}/>}
          {!manager&&<Route path="/farm-surveys/new" element={<FarmSurveyForm user={user}/>}/>}
          {farmer&&<Route path="/my-farms" element={<FarmList user={user} farmerId={user._id}/>}/>}
          {farmer&&<Route path="/my-surveys" element={<FarmSurveys user={user}/>}/>}
          {farmer&&<Route path="/my-harvests" element={<><Header title="My Harvests"/><Harvests user={user} farmerId={user._id}/></>}/>}
          {farmer&&<Route path="/my-profile/:tab?" element={<FarmerProfile user={user} signout={signout}/>}/>}
          {farmer&&<Route path="/my-profile/edit" element={<FarmerEditPage user={user} onUserChange={updateUser}/>}/>}
          <Route path="/account" element={<AccountProfile user={user} signout={signout} onUserChange={updateUser} telugu={telugu} chooseLanguage={chooseLanguage} account={account}/>}/>
          {!farmer&&<Route path="/areas" element={manager?<Areas/>:<SurveyAreas user={user}/>}/>}
          {!farmer&&<Route path="/areas/map" element={<SurveyAreas user={user}/>}/>}
          {!farmer&&!manager&&<Route path="/areas/new" element={<Navigate to="/uploads" replace/>}/>}
          {!farmer&&!manager&&<Route path="/uploads" element={<FarmSurveyForm user={user}/>}/>}
          {!farmer&&!manager&&<Route path="/uploads/drafts" element={<SurveyList kind="uploads"/>}/>}
          {!farmer&&!manager&&<Route path="/results" element={<SurveyList kind="results"/>}/>}
          {!farmer&&!manager&&<Route path="/review-send" element={<SurveyList kind="review-send"/>}/>}
          {manager&&<Route path="/reviews" element={<SurveyList kind="reviews"/>}/>}
          {manager&&<Route path="/decisions" element={<SurveyList kind="decisions"/>}/>}
          {manager&&<Route path="/plans" element={<SurveyList kind="plans"/>}/>}
          {manager&&<Route path="/staff" element={<StaffManagement user={user}/>}/>}
          {manager&&<Route path="/farm-assignments" element={<FarmAssignments user={user}/>}/>}
          {user.role==='supervisor'&&<Route path="/my-assignments" element={<FarmAssignments user={user}/>}/>}
          {!farmer&&<Route path="/history" element={<SurveyList kind="reports" manager={manager}/>}/>}
          <Route path="/analysis-reports" element={<AnalysisReports user={user}/>}/>
          <Route path="/surveys/:id/:step?" element={<SurveyPage user={user}/>}/>
          <Route path="/notifications" element={<Notifications/>}/>
          <Route path="*" element={<Navigate to="/" replace/>}/>
        </Routes>}</Suspense>
      </main>
    </div>
  </div>
}
function AdminOverview(){
  const managers=useData<Page<unknown>>('/administration/staff?role=manager&limit=1')
  const supervisors=useData<Page<unknown>>('/administration/staff?role=supervisor&limit=1')
  const farms=useData<Page<unknown>>('/administration/farms?limit=1')
  return <><Header title="Administrator overview" intro="Manage plantation staff and farm assignments."/>
    <div className="filter-grid">{[
      ['Managers',managers.data?.total,'/staff'],['Supervisors',supervisors.data?.total,'/staff'],['Registered farms',farms.data?.total,'/farm-assignments'],
    ].map(([name,count,path])=><Panel key={String(name)} title={String(name)}><h1>{count??'—'}</h1><Link className="button secondary" to={String(path)}>{t('View details')}</Link></Panel>)}</div>
    <Panel title="Manage plantation"><div className="actions"><Link className="button" to="/staff">{t('Staff management')}</Link><Link className="button secondary" to="/farm-assignments">{t('Farm assignments')}</Link></div></Panel></>
}
function ActivateFarmer({secret,close}:{secret:string;close:()=>void}) {
  const [busy,setBusy]=useState(false),[error,setError]=useState(''),[ready,setReady]=useState(false)
  async function activate(e:FormEvent<HTMLFormElement>) {
    e.preventDefault();setError('')
    const fields=new FormData(e.currentTarget), password=fields.get('password')
    if(password!==fields.get('confirm')){setError(t('The passwords must match.'));return}
    setBusy(true)
    try{await api.post('/auth/activate-farmer',{token:secret,username:fields.get('username'),password});setReady(true)}
    catch(err){setError(errorMessage(err))}finally{setBusy(false)}
  }
  return <main className="login-page"><div className="login-card"><Brand/><h1>{t('Activate Farmer Account')}</h1>
    {ready?<><p>{t('Account activated. Sign in with your username, email or Farmer ID.')}</p><button className="button" onClick={close}>{t('Sign in')}</button></>:
    <form className="form" onSubmit={e=>void activate(e)}>
      <label>{t('Username')}<input name="username" required minLength={3} maxLength={30} autoComplete="username" autoCapitalize="none" spellCheck={false}/></label>
      <label>{t('New Password')}<input name="password" type="password" minLength={5} maxLength={256} autoComplete="new-password" required/></label>
      <label>{t('Confirm Password')}<input name="confirm" type="password" minLength={5} maxLength={256} autoComplete="new-password" required/></label>
      {error&&<p className="alert" role="alert">{error}</p>}<button className="button" disabled={busy}>{t('Activate')}</button>
    </form>}</div></main>
}
export function App(){
  const location=useLocation()
  const navigate=useNavigate()
  const [activation,setActivation]=useState(()=>location.hash.startsWith('#/activate-farmer?')?new URLSearchParams(location.hash.split('?')[1]).get('token'):null)
  const [user,setUser]=useState<User|null|undefined>(undefined)
  useEffect(()=>{
    let alive=true
    void refreshSession().then(u=>{if(alive)setUser(u)}).catch(()=>{if(alive)setUser(null)})
    const expired=()=>setUser(null)
    window.addEventListener('plantation:expired',expired)
    return()=>{alive=false;window.removeEventListener('plantation:expired',expired)}
  },[])
  if(activation)return <ActivateFarmer secret={activation} close={()=>{setActivation(null);navigate('/',{replace:true})}}/>
  if(user===undefined)return <Pending/>
  if(!user)return <SignIn signed={next=>{if(next.language)setLanguage(next.language==='te');setUser(next)}}/>
  return <Shell user={user} onUserChange={setUser} signout={async()=>{await logout();setUser(null)}}/>
}
