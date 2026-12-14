import { useState, type FormEvent } from 'react'
import { ArrowDownRight, BarChart3, CalendarDays, Camera, ChevronRight, ClipboardCheck, Layers, MapPin, ShoppingBasket, Sprout, TriangleAlert, Users } from 'lucide-react'
import { Link, useNavigate, useSearchParams } from 'react-router-dom'
import { api, errorMessage, type User } from './api'
import { Badge, Empty, Header, LinkButton, MetricCards, Panel, Pending, prettyDate, today, useData } from './shared'
import type { Area, Survey } from './types'

export function SurveyRows({rows, dest}: {rows: Survey[]; dest?: string}) {
  return rows.length ? <div className="table-wrap"><table><thead><tr><th>Area / section</th><th>Supervisor</th><th>Survey date</th><th>Status</th><th><span className="sr">Open</span></th></tr></thead><tbody>
    {rows.map(s => <tr key={s._id}><td><strong>{s.area_name}</strong><small>{s.section}{s.source==='seeded'?' · Demo':''}</small></td><td>{s.supervisor_name}</td>
      <td>{prettyDate(s.survey_date)}</td><td><Badge value={s.state}/></td><td><Link className="table-link" to={'/surveys/'+s._id+(dest?'/'+dest:'')}>Open <ArrowDownRight size={15}/></Link></td></tr>)}
  </tbody></table></div> : <Empty>No surveys match this view.</Empty>
}
type AreaSnapshot = {
  _id: string; survey_id: string; state: string; tree_count?: number; tree_is_mock?: boolean
  fruit_checks?: {condition?: string; disposition?: string}[]
}
type WorkSurvey = Pick<Survey, '_id'|'area_name'|'review'>
type Overview = {
  areas: AreaSnapshot[]; surveys_today: number; ready_for_review: number; harvest_requests: number
  capture?: WorkSurvey; review?: WorkSurvey; pending: WorkSurvey[]
}

function fruitStatus(snapshot?: AreaSnapshot) {
  const checks = snapshot?.fruit_checks || []
  if (!checks.length) return null
  const conditions = [...new Set(checks.map(check=>check.condition).filter(Boolean))]
  const dispositions = [...new Set(checks.map(check=>check.disposition||'unknown'))]
  return {condition: conditions.length>1?'mixed':conditions[0], readiness: dispositions.length>1?'mixed':dispositions[0]}
}

export function Dashboard({user, telugu}: {user: User; telugu: boolean}) {
  const {data: areas, error} = useData<Area[]>('/areas')
  const {data, error: overviewError} = useData<Overview>('/overview?survey_date='+today())
  if (error || overviewError || !areas || !data) return <Pending error={error||overviewError}/>
  const manager = user.role==='manager'
  const latest = new Map(data.areas.map(row=>[row._id,row]))
  const fieldChecks = data.areas.flatMap(row=>row.fruit_checks||[])
  const decision = data.review?.review?.candidate_ids?.length ? data.review : undefined
  const work = [
    {icon:Camera, text:data.capture?'Capture survey for '+data.capture.area_name:'Capture a survey',
      to:data.capture?'/surveys/'+data.capture._id+'/upload':'/areas/new'},
    {icon:BarChart3,text:data.review?'Review AI results for '+data.review.area_name:'Review AI results',
      to:data.review?'/surveys/'+data.review._id+'/results':'/results'},
    {icon:ShoppingBasket,text:decision?'Send harvest request for '+decision.area_name:'Review harvest requests',
      to:decision?'/surveys/'+decision._id+'/review':'/review-send'},
  ]
  return <>
    <Header title={telugu?(manager?'మేనేజర్ అవలోకనం':'పర్యవేక్షకుడి అవలోకనం'):(manager?'Manager Overview':'Supervisor Overview')}
      intro={manager?'See key updates from all areas and make harvest decisions.':'Track surveys, review AI results, and manage harvest requests.'}/>
    <MetricCards items={manager?[
      {icon:MapPin,name:'Total Areas',value:areas.length},
      {icon:Sprout,name:'Fruit Checks Ready',value:fieldChecks.length?fieldChecks.filter(c=>c.disposition==='ready').length:'—',hint:'Bunch findings from the latest survey in each area'},
      {icon:ClipboardCheck,name:'Approval Requests',value:data.harvest_requests,tone:'green'},
      {icon:TriangleAlert,name:'Fruit Checks to Inspect',value:fieldChecks.length?fieldChecks.filter(c=>c.disposition==='requires_inspection').length:'—',tone:'amber'},
    ]:[
      {icon:MapPin,name:'Assigned Areas',value:areas.length},
      {icon:CalendarDays,name:'Surveys Today',value:data.surveys_today},
      {icon:ClipboardCheck,name:'Ready for Review',value:data.ready_for_review,tone:'green'},
      {icon:ShoppingBasket,name:'Harvest Requests',value:data.harvest_requests,tone:'green',hint:'Requests awaiting a manager decision'},
    ]}/>
    <div className={'dashboard-grid overview-grid '+(manager?'manager-overview':'')}>
      {manager?<Panel title="Area Summary">{areas.length?<div className="table-wrap"><table><thead><tr><th>Area</th><th>Fruit Check</th><th>Harvest Status</th></tr></thead><tbody>
        {areas.map(area=>{const snapshot=latest.get(area._id);const fruit=fruitStatus(snapshot);return <tr key={area._id}><td>{area.name}</td><td>{fruit?.condition?<Badge value={fruit.condition}/>: '—'}</td><td>{snapshot?<Badge value={snapshot.state}/>:'—'}</td></tr>})}</tbody></table></div>:<Empty>No assigned areas.</Empty>}</Panel>:
      <Panel title="Today’s Work"><div className="work-list">{work.map(({icon:Icon,text,to})=><Link key={to} to={to}><span className="work-icon"><Icon size={19}/></span><div>{text}</div><ChevronRight size={17}/></Link>)}</div></Panel>}
      {manager?<Panel title="Pending Decisions">{data.pending.length?<div className="table-wrap"><table><thead><tr><th>Area</th><th>Selected Bunches</th><th>Proposed Date</th><th>Status</th></tr></thead><tbody>
        {data.pending.map(s=><tr key={s._id}><td><Link to={'/surveys/'+s._id+'/decision'}>{s.area_name}</Link></td><td>{s.review?.candidate_ids?.length??0}</td><td>{prettyDate(s.review?.proposed_date)}</td><td><Badge value="pending"/></td></tr>)}</tbody></table></div>:<Empty>No requests are waiting.</Empty>}</Panel>:
      <Panel title="Area Status">
        {areas.length?<div className="table-wrap"><table className="area-status"><thead><tr><th>Area</th><th>Tree Count</th><th>Tree Health</th><th>Fruit Check</th><th>Ready for Harvest</th></tr></thead><tbody>
          {areas.map(area=>{const snapshot=latest.get(area._id);const fruit=fruitStatus(snapshot);return <tr key={area._id}>
            <td>{snapshot?<Link to={'/surveys/'+snapshot.survey_id}>{area.name}</Link>:area.name}</td>
            <td>{snapshot?.tree_count?.toLocaleString('en-IN')??'—'}{snapshot?.tree_is_mock&&<small>Demo</small>}</td>
            <td title="Tree health is unavailable">—</td><td>{fruit?.condition?<Badge value={fruit.condition}/>:'—'}</td>
            <td>{fruit?<Badge value={fruit.readiness==='ready'?'yes':fruit.readiness==='not_ready'?'no':fruit.readiness}/>:'—'}</td>
          </tr>})}
        </tbody></table></div>:<Empty>No assigned areas.</Empty>}
      </Panel>}
    </div>
  </>
}

export function Areas({manager}: {manager: boolean}) {
  const {data,error}=useData<Area[]>('/areas')
  const {data: surveys}=useData<{items: Survey[]; total: number}>('/surveys?limit=100&state=submitted')
  const [supervisor,setSupervisor]=useState('')
  const [area,setArea]=useState('')
  if(error||!data)return <Pending error={error}/>
  const rows=data.filter(a=>(!supervisor||a.supervisor_id===supervisor)&&(!area||a._id===area))
  return <><Header title={manager?'Supervisors & Land Areas':'Survey Areas'}
    action={!manager?<LinkButton to='/areas/new'>New survey</LinkButton>:undefined}
    intro={manager?'Browse reporting assignments and open surveys within your portfolio.':'Open an assigned area to confirm its survey sections.'}/>
    {manager&&<MetricCards items={[
      {icon:Users,name:'Supervisors',value:new Set(data.map(a=>a.supervisor_id)).size},
      {icon:Layers,name:'Land Areas',value:data.length,tone:'green'},
      {icon:ClipboardCheck,name:'Pending Approvals',value:surveys?.total??'—',tone:'amber'},
    ]}/>}
    <Panel title={manager?'My Supervisors':'Land Assignments'}>{manager&&<div className="filters"><label>Supervisor<select value={supervisor} onChange={e=>{setSupervisor(e.target.value);setArea('')}}><option value="">All supervisors</option>{[...new Map(data.map(a=>[a.supervisor_id,a.supervisor_name]))].map(([id,name])=><option value={id} key={id}>{name}</option>)}</select></label><label>Area<select value={area} onChange={e=>setArea(e.target.value)}><option value="">All areas</option>{data.filter(a=>!supervisor||a.supervisor_id===supervisor).map(a=><option value={a._id} key={a._id}>{a.name}</option>)}</select></label></div>}
    {rows.length?<div className="table-wrap"><table><thead><tr><th>Area</th><th>Supervisor</th><th>Sections</th><th>Pending decisions</th><th>Action</th></tr></thead><tbody>
      {rows.map(a=><tr key={a._id}><td><strong>{a.name}</strong><small>{a.region} · {a.farm}</small></td><td>{a.supervisor_name}</td><td>{a.sections.join(', ')}</td><td>{surveys&&surveys.total<=surveys.items.length?surveys.items.filter(s=>s.area_id===a._id).length:'—'}</td>
      <td><Link className="table-link" to={manager?'/reviews?area='+a._id:'/areas/new?area='+a._id}>{manager?'View surveys':'Start survey'}</Link></td></tr>)}</tbody></table></div>:<Empty>No assigned areas match.</Empty>}</Panel></>
}
export function SectionMap({area,section}: {area?: Area; section?: string}) {
  if(!area)return <Empty>Select a survey area to view its sections.</Empty>
  return <div className="section-map" aria-label="Schematic section layout">
    {area.sections.map(name=><div key={name} className={name===section?'current':''}><MapPin size={17}/>{name}</div>)}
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
  return <><Header title="Survey Area Selection" intro="Choose the region and sections before uploading survey images."/>
    <Panel title="Survey Details"><form className="form selection-form" onSubmit={submit}>
      <label>Area<select aria-label="Area" required value={selected} onChange={e=>{setSelected(e.target.value);setSection('')}}><option value="">Select an assigned area</option>{data.map(a=><option key={a._id} value={a._id}>{a.region} / {a.farm}</option>)}</select></label>
      <label>Section<select aria-label="Section" required value={section} onChange={e=>setSection(e.target.value)}><option value="">Select a section</option>{area?.sections.map(x=><option key={x}>{x}</option>)}</select></label>
      <label>Survey date<input type="date" name="survey_date" required defaultValue={today()}/></label>
      <label className="wide">Notes<textarea name="notes" rows={1} maxLength={3000} placeholder="Add notes (optional)"/></label>
      {msg&&<p className="alert" role="alert">{msg}</p>}<button className="button" disabled={busy}>{busy?'Creating…':'Confirm and upload'}</button>
    </form></Panel><div className="dashboard-grid plan-grid"><Panel title="Survey Area Map"><SectionMap area={area} section={section}/>{area&&<small>Schematic section layout</small>}</Panel><Panel title="Survey Plan">
      {area && <dl className="facts"><div><dt>Selected area</dt><dd>{area.region} · {area.farm}</dd></div><div><dt>Total sections</dt><dd>{area.sections.length} ({area.sections.join(", ")})</dd></div><div><dt>Flight height</dt><dd>{area.flight_plan?.altitude_m ?? '—'} m</dd></div><div><dt>Flight duration</dt><dd>{area.flight_plan?.duration_min ?? '—'} min</dd></div><div><dt>Image type</dt><dd>{area.flight_plan?.image_type ?? '—'}</dd></div></dl>}
    </Panel></div></>
}
export function SurveyList({title, kind, step}: {title: string; kind: 'all'|'reviews'|'decisions'|'plans'; step?: string}) {
  const [params]=useSearchParams()
  const initial=params.get('area')||''
  const query=params.get('q')||''
  const [area,setArea]=useState(initial)
  const [state,setState]=useState('')
  const [page,setPage]=useState(0)
  const status=kind==='plans'?'approved':kind==='reviews'||kind==='decisions'?'submitted':state
  const {data,error}=useData<{items: Survey[];total: number}>('/surveys?limit=25&offset='+page*25+(status?'&state='+status:'')+(area?'&area='+encodeURIComponent(area):'')+(query?'&q='+encodeURIComponent(query):''))
  const {data: areas}=useData<Area[]>('/areas')
  const plans=kind==='plans'
  const fullPage=data!=null&&data.total===data.items.length
  const dates=data?.items.flatMap(s=>s.plan?.approved_date?[s.plan.approved_date]:[]).sort()||[]
  return <><Header title={title} intro={plans?'See approved harvest work and follow progress.':query?'Survey results for “'+query+'”':undefined} action={title==='Reports'?<LinkButton to="/performance">Model Performance</LinkButton>:undefined}/><div className="filters">
    <label>Area<select value={area} onChange={e=>{setArea(e.target.value);setPage(0)}}><option value="">All areas</option>{areas?.map(a=><option key={a._id} value={a._id}>{a.name}</option>)}</select></label>
    {kind==='all'&&<label>Status<select value={state} onChange={e=>{setState(e.target.value);setPage(0)}}><option value="">All statuses</option>{['draft','submitted','recheck','approved','rejected'].map(s=><option key={s}>{s}</option>)}</select></label>}
  </div>{plans&&<MetricCards items={[
    {icon:MapPin,name:'Approved Areas',value:fullPage?new Set(data.items.map(s=>s.area_id)).size:'—'},
    {icon:CalendarDays,name:'Planned Harvest Date',value:fullPage?prettyDate(dates[0]):'—'},
    {icon:Users,name:'Assigned Supervisors',value:fullPage?new Set(data.items.map(s=>s.supervisor_id)).size:'—',tone:'green'},
    {icon:ClipboardCheck,name:'Completed Surveys',value:fullPage?data.items.filter(s=>s.plan?.progress==='completed').length:'—',tone:'green'},
  ]}/>}<div className={plans?'dashboard-grid plan-grid':undefined}><Panel title={plans?'Approved Work List':'Survey Records'}>
    {!data||error?<Pending error={error}/>:kind==='plans'&&data.items.length?<div className="table-wrap"><table><thead><tr><th>Area / section</th><th>Selected bunches</th><th>Harvest date</th><th>Supervisor</th><th>Execution</th><th>Action</th></tr></thead><tbody>
      {data.items.map(s=><tr key={s._id}><td>{s.area_name} / {s.section}</td><td>{s.review.candidate_ids?.length??0}</td><td>{prettyDate(s.plan?.approved_date)}</td><td>{s.supervisor_name}</td><td><Badge value={s.plan?.progress||'not_started'}/></td><td><Link to={'/surveys/'+s._id+'/decision'} className="table-link">Open plan</Link></td></tr>)}</tbody></table></div>:
      <SurveyRows rows={data.items} dest={kind==='decisions'?'decision':kind==='reviews'?'review':step}/>}
    {data&&data.total>25&&<div className="actions"><button className="button secondary" disabled={!page} onClick={()=>setPage(page-1)}>Previous</button><button className="button secondary" disabled={(page+1)*25>=data.total} onClick={()=>setPage(page+1)}>Next</button></div>}
    </Panel>{plans&&<Panel title="Next Steps"><ol className="next-steps">
      <li>Open the approved work for each area.</li><li>Confirm dates with the assigned supervisor.</li><li>Update field progress as work is completed.</li>
    </ol></Panel>}</div></>
}
