import { useState, type FormEvent } from 'react'
import { ArrowDownRight, CalendarDays, ClipboardCheck, FilePlus2, Leaf, MapPin, Sprout } from 'lucide-react'
import { Link, useNavigate } from 'react-router-dom'
import { api, errorMessage, type User } from './api'
import { Badge, Empty, Header, LinkButton, Panel, Pending, prettyDate, today, useData } from './shared'
import type { Area, Survey } from './types'

export function SurveyRows({rows, dest}: {rows: Survey[]; dest?: string}) {
  return rows.length ? <div className="table-wrap"><table><thead><tr><th>Area / section</th><th>Supervisor</th><th>Survey date</th><th>Status</th><th><span className="sr">Open</span></th></tr></thead><tbody>
    {rows.map(s => <tr key={s._id}><td><strong>{s.area_name}</strong><small>{s.section}{s.source==='seeded'?' · Demo':''}</small></td><td>{s.supervisor_name}</td>
      <td>{prettyDate(s.survey_date)}</td><td><Badge value={s.state}/></td><td><Link className="table-link" to={'/surveys/'+s._id+(dest?'/'+dest:'')}>Open <ArrowDownRight size={15}/></Link></td></tr>)}
  </tbody></table></div> : <Empty>No surveys match this view.</Empty>
}
export function Dashboard({user, telugu}: {user: User; telugu: boolean}) {
  const { data: areas, error } = useData<Area[]>('/areas')
  const { data: data, error: surveyError } = useData<{items: Survey[]; total: number}>('/surveys?limit=100')
  const [area,setArea] = useState('')
  const [supervisor,setSupervisor] = useState('')
  if (error || surveyError || !areas || !data) return <Pending error={error||surveyError}/>
  const scope = areas.filter(a=>(!area||a._id===area)&&(!supervisor||a.supervisor_id===supervisor))
  const rows = data.items.filter(s=>scope.some(a=>a._id===s.area_id))
  const manager = user.role==='manager'
  const work = rows.filter(s => manager?s.state==='submitted':['draft','recheck'].includes(s.state))
  const approved = rows.filter(s => s.state==='approved')
  const counts = [
    [MapPin, telugu ? 'కేటాయించిన ప్రాంతాలు' : manager ? 'Portfolio areas' : 'Assigned areas', scope.length],
    [CalendarDays, telugu ? 'సర్వేలు' : 'Surveys in view', rows.length],
    [ClipboardCheck, telugu ? 'సమీక్షలు' : manager?'Pending decisions':'Awaiting manager', rows.filter(s=>s.state==='submitted').length],
    [Sprout, telugu ? 'ఆమోదించిన కోతలు' : 'Approved plans', approved.length],
  ] as const
  return <>
    <Header title={telugu?(manager?'మేనేజర్ అవలోకనం':'పర్యవేక్షకుడి అవలోకనం'):(manager?'Manager overview':'Supervisor overview')}
      intro={manager?'Review field work and make harvest decisions across your assigned areas.':'Manage field surveys, review fruit findings and send verified harvest requests.'}
      action={manager?<LinkButton to="/decisions">Harvest decisions</LinkButton>:<LinkButton to="/areas/new">New survey</LinkButton>}/>
    {manager && <div className="filters"><label>Supervisor<select value={supervisor} onChange={e=>{setSupervisor(e.target.value);setArea('')}}><option value="">All supervisors</option>{[...new Map(areas.map(a=>[a.supervisor_id,a.supervisor_name]))].map(([id,name])=><option key={id} value={id}>{name}</option>)}</select></label><label>Land area<select value={area} onChange={e=>setArea(e.target.value)}><option value="">All areas</option>{areas.filter(a=>!supervisor||a.supervisor_id===supervisor).map(a=><option key={a._id} value={a._id}>{a.name}</option>)}</select></label></div>}
    <div className="stats">{counts.map(([Icon,title,value])=><article key={title} className="stat"><span className="stat-icon"><Icon size={21}/></span><span>{title}</span><strong>{value}</strong></article>)}</div>
    <div className="dashboard-grid">
      <Panel title={manager?'Pending decisions':'Today’s work'} sub={manager?'Requests submitted by supervisors':'Surveys that need a capture or recheck'}>
        {work.length ? <div className="work-list">{work.slice(0,5).map(s=><Link key={s._id} to={'/surveys/'+s._id+(manager?'/decision':'/upload')}><span className="work-icon"><FilePlus2 size={20}/></span><div><strong>{s.area_name}</strong><small>Section {s.section} · {prettyDate(s.survey_date)}</small></div><Badge value={s.state}/><ArrowDownRight size={16}/></Link>)}</div> : <Empty>No work is waiting.</Empty>}
      </Panel>
      <Panel title="Area status" sub="Survey activity across assigned land">
        {scope.length>0 ? <div className="area-list">{scope.map(a=>{const current=rows.filter(s=>s.area_id===a._id); const last=current[0]; return <div key={a._id}><span className="work-icon"><Leaf size={19}/></span><div><strong>{a.name}</strong><small>{a.region} · {a.sections.length} sections</small></div>{last?<Link to={'/surveys/'+last._id}><Badge value={last.state}/></Link>:<Badge value="no surveys"/>}</div>})}</div>:<Empty>No assigned areas.</Empty>}
      </Panel>
    </div>
    <Panel title="Recent surveys" sub="Open evidence, review history and track harvest decisions."><SurveyRows rows={rows.slice(0,6)}/></Panel>
  </>
}

export function Areas({manager}: {manager: boolean}) {
  const {data,error}=useData<Area[]>('/areas')
  const {data: surveys}=useData<{items: Survey[]}>('/surveys?limit=100')
  const [supervisor,setSupervisor]=useState('')
  const [area,setArea]=useState('')
  if(error||!data)return <Pending error={error}/>
  const rows=data.filter(a=>(!supervisor||a.supervisor_id===supervisor)&&(!area||a._id===area))
  return <><Header title={manager?'Supervisors & land areas':'Survey areas'}
    intro={manager?'Browse reporting assignments and open surveys within your portfolio.':'Open an assigned area to confirm its survey sections.'}/>
    {manager&&<div className="filters"><label>Supervisor<select value={supervisor} onChange={e=>{setSupervisor(e.target.value);setArea('')}}><option value="">All supervisors</option>{[...new Map(data.map(a=>[a.supervisor_id,a.supervisor_name]))].map(([id,name])=><option value={id} key={id}>{name}</option>)}</select></label><label>Area<select value={area} onChange={e=>setArea(e.target.value)}><option value="">All areas</option>{data.filter(a=>!supervisor||a.supervisor_id===supervisor).map(a=><option value={a._id} key={a._id}>{a.name}</option>)}</select></label></div>}
    <Panel title="Land assignments">{rows.length?<div className="table-wrap"><table><thead><tr><th>Area</th><th>Supervisor</th><th>Sections</th><th>Pending decisions</th><th>Action</th></tr></thead><tbody>
      {rows.map(a=><tr key={a._id}><td><strong>{a.name}</strong><small>{a.region} · {a.farm}</small></td><td>{a.supervisor_name}</td><td>{a.sections.join(', ')}</td><td>{surveys ? surveys.items.filter(s=>s.area_id===a._id&&s.state==='submitted').length : '—'}</td>
      <td><Link className="table-link" to={manager?'/reviews?area='+a._id:'/areas/new?area='+a._id}>{manager?'View surveys':'Start survey'}</Link></td></tr>)}</tbody></table></div>:<Empty>No assigned areas match.</Empty>}</Panel></>
}
export function SectionMap({area,section}: {area?: Area; section?: string}) {
  return <div className="section-map" aria-label="Illustrative section layout">
    {(area?.sections||['A1','A2','A3','A4']).map(name=><div key={name} className={name===section?'current':''}><MapPin size={17}/>{name}</div>)}
  </div>
}
export function NewSurvey() {
  const {data,error}=useData<Area[]>('/areas')
  const [selected,setSelected]=useState(new URLSearchParams(window.location.search).get('area')||'')
  const [section,setSection]=useState('')
  const [msg,setMsg]=useState('')
  const [busy,setBusy]=useState(false)
  const navigate=useNavigate()
  if(error||!data)return <Pending error={error}/>
  const area=data.find(item=>item._id===selected)
  async function submit(e: FormEvent<HTMLFormElement>) {
    e.preventDefault()
    const form = new FormData(e.currentTarget)
    setMsg('');setBusy(true)
    try { const {data: survey}=await api.post<Survey>('/surveys',{area_id:selected,section,survey_date:form.get('survey_date'),notes:form.get('notes')});navigate('/surveys/'+survey._id+'/upload') }
    catch(err){setMsg(errorMessage(err))}finally{setBusy(false)}
  }
  return <><Header title="Survey area selection" intro="Confirm an assigned farm, section and date before uploading images."/>
    <div className="dashboard-grid"><Panel title="Survey details"><form className="form" onSubmit={submit}>
      <label>Area<select aria-label="Area" required value={selected} onChange={e=>{setSelected(e.target.value);setSection('')}}><option value="">Select an assigned area</option>{data.map(a=><option key={a._id} value={a._id}>{a.region} / {a.farm}</option>)}</select></label>
      <label>Section<select aria-label="Section" required value={section} onChange={e=>setSection(e.target.value)}><option value="">Select a section</option>{area?.sections.map(x=><option key={x}>{x}</option>)}</select></label>
      <label>Survey date<input type="date" name="survey_date" required defaultValue={today()}/></label>
      <label>Notes<textarea name="notes" rows={3} maxLength={3000}/></label>
      {msg&&<p className="alert" role="alert">{msg}</p>}<button className="button" disabled={busy}>{busy?'Creating…':'Confirm and upload'}</button>
    </form></Panel><Panel title="Survey plan" sub="Illustrative section layout"><SectionMap area={area} section={section}/>
      {area && <dl className="facts"><div><dt>Farm</dt><dd>{area.farm}</dd></div><div><dt>Flight height</dt><dd>{area.flight_plan?.altitude_m ?? '—'} m</dd></div><div><dt>Flight duration</dt><dd>{area.flight_plan?.duration_min ?? '—'} min</dd></div><div><dt>Image type</dt><dd>{area.flight_plan?.image_type ?? '—'}</dd></div></dl>}
    </Panel></div></>
}
export function SurveyList({title, kind, step}: {title: string; kind: 'all'|'reviews'|'decisions'|'plans'; step?: string}) {
  const initial=new URLSearchParams(window.location.search).get('area')||''
  const [area,setArea]=useState(initial)
  const [state,setState]=useState('')
  const [page,setPage]=useState(0)
  const status=kind==='plans'?'approved':kind==='reviews'||kind==='decisions'?'submitted':state
  const {data,error}=useData<{items: Survey[];total: number}>('/surveys?limit=25&offset='+page*25+(status?'&state='+status:'')+(area?'&area='+encodeURIComponent(area):''))
  const {data: areas}=useData<Area[]>('/areas')
  return <><Header title={title}/><div className="filters">
    <label>Area<select value={area} onChange={e=>{setArea(e.target.value);setPage(0)}}><option value="">All areas</option>{areas?.map(a=><option key={a._id} value={a._id}>{a.name}</option>)}</select></label>
    {kind==='all'&&<label>Status<select value={state} onChange={e=>{setState(e.target.value);setPage(0)}}><option value="">All statuses</option>{['draft','submitted','recheck','approved','rejected'].map(s=><option key={s}>{s}</option>)}</select></label>}
  </div><Panel title={kind==='plans'?'Approved work list':'Survey records'}>
    {!data||error?<Pending error={error}/>:kind==='plans'&&data.items.length?<div className="table-wrap"><table><thead><tr><th>Area / section</th><th>Approved date</th><th>Supervisor</th><th>Execution</th><th>Action</th></tr></thead><tbody>
      {data.items.map(s=><tr key={s._id}><td>{s.area_name} / {s.section}</td><td>{prettyDate(s.plan?.approved_date)}</td><td>{s.supervisor_name}</td><td><Badge value={s.plan?.progress||'not_started'}/></td><td><Link to={'/surveys/'+s._id+'/decision'} className="table-link">Open plan</Link></td></tr>)}</tbody></table></div>:
      <SurveyRows rows={data.items} dest={kind==='decisions'?'decision':kind==='reviews'?'review':step}/>}
    {data&&data.total>25&&<div className="actions"><button className="button secondary" disabled={!page} onClick={()=>setPage(page-1)}>Previous</button><button className="button secondary" disabled={(page+1)*25>=data.total} onClick={()=>setPage(page+1)}>Next</button></div>}
    </Panel></>
}
