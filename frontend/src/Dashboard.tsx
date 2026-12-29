import { Facts, Pager, useLocalPage, ValueHelp } from './farmers/tables'
import { t } from './language'
import { isAxiosError } from 'axios'
import { useState } from 'react'
import { ArrowDownRight, BarChart3, CalendarDays, Camera, ChevronRight, ClipboardCheck, Layers, MapPin, ShoppingBasket, Sprout, TriangleAlert, Users } from 'lucide-react'
import { Link, Navigate, useNavigate, useSearchParams } from 'react-router-dom'
import { api, readTimeout, type User } from './api'
import { Badge, Empty, Header, LinkButton, MetricCards, Panel, Pending, RecordDialog, RecordTableRow, label, prettyDate, today, useData } from './shared'
import type { Area, Survey } from './types'
import { FieldWorkSummary } from './FieldAssignments'

function SurveyRows({rows, dest, action}: {rows: Survey[]; dest?: string; action: string}) {
  const navigate=useNavigate()
  const path=(row:Survey)=>'/surveys/'+row._id+(dest?'/'+dest:'')
  return rows.length ? <div className="table-wrap"><table><thead><tr><th>{t("Area / section")}</th><th>{t("Supervisor")}</th><th>{t("Survey date")}</th><th>{t("Status")}</th><th><span className="sr">{t("Open")}</span></th></tr></thead><tbody>
    {rows.map(s => <RecordTableRow key={s._id} onOpen={()=>navigate(path(s))}><td><strong>{s.area_name}</strong><small>{[s.farmer_name,s.section].filter(Boolean).join(' · ')}{s.source==='seeded'?' · Demo':''}</small></td><td>{s.supervisor_name}</td>
      <td>{prettyDate(s.survey_date)}</td><td><Badge value={s.state}/></td><td><Link className="table-link" to={path(s)}>{t(action)} <ArrowDownRight size={15}/></Link></td></RecordTableRow>)}
  </tbody></table></div> : <Empty>{t("No surveys match this view.")}</Empty>
}
type AreaSnapshot = {
  _id: string; survey_id: string; state: string; tree_count?: number; tree_is_mock?: boolean
  fruit_checks?: {condition?: string; disposition?: string}[]
}
type WorkSurvey = Pick<Survey, '_id'|'area_name'|'review'>
type Overview = {
  areas: AreaSnapshot[]; surveys_today: number | string; ready_for_review: number | string; harvest_requests: number
  review?: WorkSurvey; pending: WorkSurvey[]; compatibility?: boolean
}

type SurveyPageData = {items: Survey[]; total: number}

async function loadOverview(path: string, signal: AbortSignal): Promise<Overview> {
  try {
    return (await api.get<Overview>(path,{signal,timeout:readTimeout})).data
  } catch (error) {
    if (!isAxiosError(error) || error.response?.status!==404) throw error
  }

  // Earlier API processes still support the scoped survey and request lists.
  const [{data:recent},{data:pending}] = await Promise.all([
    api.get<SurveyPageData>('/surveys?limit=100',{signal,timeout:readTimeout}),
    api.get<SurveyPageData>('/surveys?state=submitted&limit=5',{signal,timeout:readTimeout}),
  ])
  const latest=new Map<string,Survey>()
  for (const survey of [...recent.items].sort((a,b)=>b.survey_date.localeCompare(a.survey_date))) {
    if (!latest.has(survey.area_id)) latest.set(survey.area_id,survey)
  }
  return {
    compatibility:true,
    areas:[...latest.values()].map(survey=>({_id:survey.area_id,survey_id:survey._id,state:survey.state})),
    surveys_today:recent.total<=recent.items.length?recent.items.filter(survey=>survey.survey_date===today()).length:'—',
    ready_for_review:'—',
    harvest_requests:pending.total,
    pending:pending.items,
  }
}

function fruitStatus(snapshot?: AreaSnapshot) {
  const checks = snapshot?.fruit_checks || []
  if (!checks.length) return null
  const conditions = [...new Set(checks.map(check=>check.condition).filter(Boolean))]
  const dispositions = [...new Set(checks.map(check=>check.disposition||'unknown'))]
  return {condition: conditions.length>1?'mixed':conditions[0], readiness: dispositions.length>1?'mixed':dispositions[0]}
}

export function Dashboard({user, telugu}: {user: User; telugu: boolean}) {
  const navigate=useNavigate()
  const [selectedArea,setSelectedArea]=useState<Area>()
  const {data: areas, error, reload: reloadAreas} = useData<Area[]>('/areas')
  const {data, error: overviewError, reload: reloadOverview} = useData<Overview>('/overview?survey_date='+today(),0,loadOverview)
  const areaPage=useLocalPage(areas||[])
  const manager = user.role==='manager'
  const heading = <Header title={telugu?(manager?'మేనేజర్ అవలోకనం':'పర్యవేక్షకుడి అవలోకనం'):(manager?t('Manager Overview'):t('Supervisor Overview'))}
    action={<Link className="button" to={manager?"/reviews":"/uploads"}>{t(manager?"Survey Reviews":"Start survey")} <ChevronRight size={18}/></Link>} intro={manager?t('See key updates from all areas and make harvest decisions.'):t('Track surveys, review AI results, and manage harvest requests.')}/>
  if (!areas || !data) return <>{heading}<Panel title={t("Survey overview")}><Pending error={error||overviewError} retry={()=>{reloadAreas();reloadOverview()}}/></Panel></>
  const latest = new Map(data.areas.map(row=>[row._id,row]))
  const fieldChecks = data.areas.flatMap(row=>row.fruit_checks||[])
  const decision = data.review?.review?.candidate_ids?.length ? data.review : undefined
  const work = [
    {icon:Camera, text:t('Capture a survey'), to:'/uploads'},
    {icon:BarChart3,text:data.review?t('Review AI results for ')+data.review.area_name:t('Review AI results'),
      to:data.review?'/surveys/'+data.review._id+'/results':'/results'},
    {icon:ShoppingBasket,text:decision?t('Send harvest request for ')+decision.area_name:t('Review harvest requests'),
      to:decision?'/surveys/'+decision._id+'/review':'/review-send'},
  ]
  return <>
    {heading}
    {data.compatibility&&<p className="callout" role="status">{t("Survey details are available. Restart the backend to restore analysis totals.")}</p>}
    {(error||overviewError)&&<Pending error={error||overviewError} retry={()=>{reloadAreas();reloadOverview()}}/>}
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
      {manager?<Panel title={t("Area Summary")}>{areas.length?<div className="table-wrap"><table><thead><tr><th>{t("Area")}</th><th>{t("Fruit Check")}</th><th>{t("Harvest Status")}</th></tr></thead><tbody>
        {areaPage.items.map(area=>{const snapshot=latest.get(area._id);const fruit=fruitStatus(snapshot);return <RecordTableRow key={area._id} onOpen={()=>setSelectedArea(area)}>
          <td><button type="button" className="text-button" onClick={()=>setSelectedArea(area)}>{area.name}</button></td>
          <td>{fruit?.condition?<Badge value={fruit.condition}/>: '—'}</td><td>{snapshot?<Badge value={snapshot.state}/>:'—'}</td></RecordTableRow>})}</tbody></table></div>:<Empty>{t("No assigned areas.")}</Empty>}{areaPage.pager.total>10&&<Pager {...areaPage.pager}/>}</Panel>:
      <Panel title={t("Today’s Work")}><div className="work-list">{work.map(({icon:Icon,text,to})=><Link key={to} to={to}><span className="work-icon"><Icon size={19}/></span><div>{text}</div><ChevronRight size={17}/></Link>)}</div></Panel>}
      {manager?<Panel title={t("Pending Decisions")}>{data.pending.length?<div className="table-wrap"><table><thead><tr><th>{t("Area")}</th><th>{t("Selected Bunches")}</th><th>{t("Proposed Date")}</th><th>{t("Status")}</th></tr></thead><tbody>
        {data.pending.map(s=><RecordTableRow key={s._id} onOpen={()=>navigate('/surveys/'+s._id+'/decision')}>
          <td><Link to={'/surveys/'+s._id+'/decision'}>{s.area_name}</Link></td><td>{s.review?.candidate_ids?.length??0}</td><td>{prettyDate(s.review?.proposed_date)}</td><td><Badge value="pending"/></td></RecordTableRow>)}</tbody></table></div>:<Empty>{t("No requests are waiting.")}</Empty>}</Panel>:
      <Panel title={t("Area Status")}>
        {areas.length?<div className="table-wrap"><table className="area-status"><thead><tr><th>{t("Area")}</th><th>{t("Tree Count")}</th><th>{t("Tree Health")}</th><th>{t("Fruit Check")}</th><th>{t("Ready for Harvest")}</th></tr></thead><tbody>
          {areaPage.items.map(area=>{const snapshot=latest.get(area._id);const fruit=fruitStatus(snapshot);return <RecordTableRow key={area._id}
            onOpen={()=>snapshot?navigate('/surveys/'+snapshot.survey_id):setSelectedArea(area)}>
            <td>{snapshot?<Link to={'/surveys/'+snapshot.survey_id}>{area.name}</Link>:
              <button type="button" className="text-button" onClick={()=>setSelectedArea(area)}>{area.name}</button>}</td>
            <td>{snapshot?.tree_count?.toLocaleString('en-IN')??'—'}{snapshot?.tree_is_mock&&<small>{t("Demo")}</small>}</td>
            <td title={t("Tree health is unavailable")}>—</td><td>{fruit?.condition?<Badge value={fruit.condition}/>:'—'}</td>
            <td>{fruit?<Badge value={fruit.readiness==='ready'?'yes':fruit.readiness==='not_ready'?'no':fruit.readiness}/>:'—'}</td>
          </RecordTableRow>})}
        </tbody></table></div>:<Empty>{t("No assigned areas.")}</Empty>}
        {areaPage.pager.total>10&&<Pager {...areaPage.pager}/>}
      </Panel>}
    </div>
    <FieldWorkSummary supervisor={!manager}/>
    {selectedArea&&<RecordDialog title={selectedArea.name} onClose={()=>setSelectedArea(undefined)}>
      <Facts items={ [['Farm',selectedArea.farm],['Supervisor',selectedArea.supervisor_name],
        ['Sections',selectedArea.sections.join(', ')]] }/>
      {latest.get(selectedArea._id)&&<Link to={'/surveys/'+latest.get(selectedArea._id)?.survey_id}>{t('View Survey')}</Link>}
    </RecordDialog>}
  </>
}

export function Areas() {
  const navigate=useNavigate()
  const {data,error,reload}=useData<Area[]>('/areas')
  const {data: requests}=useData<SurveyPageData>('/surveys?limit=100&state=submitted')
  const [supervisor,setSupervisor]=useState('')
  const [area,setArea]=useState('')
  const assignments=data||[]
  const supervisors=[...new Map(assignments.map(item=>[item.supervisor_id,item.supervisor_name]))]
  const filteredAreas=assignments.filter(item=>!supervisor||item.supervisor_id===supervisor)
  const supervisorsPage=useLocalPage(supervisors.filter(([id])=>filteredAreas.some(item=>item.supervisor_id===id&&(!area||item._id===area))),supervisor+':'+area)
  return <>
    <Header title={t("Supervisors & Land Areas")} intro={t("View your supervisors and the land areas they manage.")} action={<LinkButton to="/areas/map">{t("Land map")}</LinkButton>}/>
    {!data?<Panel title={t("My Supervisors")}><Pending error={error} retry={reload}/></Panel>:<>
      <MetricCards items={[
        {icon:Users,name:'Supervisors',value:supervisors.length},
        {icon:Layers,name:'Land Areas',value:data.length,tone:'green'},
        {icon:ClipboardCheck,name:'Pending Approvals',value:requests?.total??'—',tone:'amber'},
      ]}/>
      <Panel title={t("My Supervisors")}>
        <div className="filters">
          <label>{t("Supervisor")}<select value={supervisor} onChange={e=>{setSupervisor(e.target.value);setArea('')}}><option value="">{t("All supervisors")}</option>{supervisors.map(([id,name])=><option value={id} key={id}>{name}</option>)}</select></label>
          <label>{t("Land area")}<select value={area} onChange={e=>setArea(e.target.value)}><option value="">{t("All areas")}</option>{filteredAreas.map(item=><option value={item._id} key={item._id}>{item.name}</option>)}</select></label>
        </div>
        {filteredAreas.length?<div className="table-wrap"><table><thead><tr><th>{t("Supervisor")}</th><th>{t("Assigned land areas")}</th><th>{t("Pending approvals")}</th><th>{t("Action")}</th></tr></thead><tbody>
          {supervisorsPage.items.map(([id,name])=>{
            const rows=filteredAreas.filter(item=>item.supervisor_id===id&&(!area||item._id===area))
            if(!rows.length)return null
            const count=requests&&requests.total<=requests.items.length?requests.items.filter(item=>rows.some(row=>row._id===item.area_id)).length:'—'
            const query=new URLSearchParams({supervisor:id,supervisor_name:name,...(area?{area}:{})})
            const path='/reviews?'+query
            return <RecordTableRow key={id} onOpen={()=>navigate(path)}><td><span className="table-link"><Users size={16}/>{name}</span></td><td>{rows.map(item=>item.name).join(', ')}</td><td>{count}</td>
              <td><Link className="table-link" to={path}>{t("View areas")}</Link></td></RecordTableRow>
          })}
        </tbody></table></div>:<Empty>{t("No land areas have been assigned.")}</Empty>}
        {supervisorsPage.pager.total>10&&<Pager {...supervisorsPage.pager}/>}
      </Panel>
    </>}
  </>
}
export function SectionMap({area,section}: {area?: Area; section?: string}) {
  if(!area)return <Empty>{t("Select a survey area to view its sections.")}</Empty>
  return <div className="section-map" aria-label={t("Schematic section layout")}>
    {area.sections.map(name=><div key={name} className={name===section?'current':''}><MapPin size={17}/>{name}</div>)}
  </div>
}
type Queue = 'reports'|'uploads'|'results'|'review-send'|'reviews'|'decisions'|'plans'
const queueCopy = {
  reports: {title:'Reports',intro:'Search and open your survey records.',panel:'Survey Records',empty:'No surveys match these filters.',action:'Open'},
  uploads: {title:'Resume a survey',intro:'Resume a survey to add top-view or close-view images.',panel:'Open Surveys',empty:'There are no draft surveys to upload. Start a survey to add images.',action:'Open upload'},
  results: {title:'AI Analysis Results',intro:'Open a survey to inspect its images, fruit findings and harvest assessment.',panel:'Analysis Surveys',empty:'No surveys match these filters.',action:'View results'},
  'review-send': {title:'Review & Send to Manager',intro:'Choose Tree Count, Fruit Health, or both. Review harvest requests separately.',panel:'Supervisor Review Queue',empty:'No surveys are waiting for review.',action:'Open review'},
  reviews: {title:'Survey Reviews',intro:'Inspect the evidence and notes submitted by your supervisors.',panel:'Submitted Surveys',empty:'There are no survey reviews waiting for you.',action:'Open review'},
  decisions: {title:'Harvest Decisions',intro:'Approve, return for recheck, or reject a submitted request.',panel:'Pending Harvest Requests',empty:'There are no harvest requests waiting for a decision.',action:'Open decision'},
  plans: {title:'Approved Harvest Plans',intro:'See approved harvest work and follow progress.',panel:'Approved Work List',empty:'No approved harvest plans match these filters.',action:'Open plan'},
}
const queueSteps: Partial<Record<Queue,string>> = {
  uploads:'upload',results:'results','review-send':'review',reviews:'review',decisions:'decision',plans:'decision',
}
const surveyFilters=['survey_from','survey_to','harvest_from','harvest_to','analysis_mode','author_role','execution','assigned_only','open_only','order']

export function SurveyList({kind, manager=false}: {kind: Queue;manager?:boolean}) {
  const navigate=useNavigate()
  const [params,setParams]=useSearchParams()
  const area=params.get('area')||''
  const query=params.get('q')||''
  const supervisor=params.get('supervisor')||''
  const closed=['reviews','decisions','plans'].includes(kind)
  const editable=kind==='uploads'||kind==='review-send'
  const state=params.get('state')||(kind==='review-send'?'reviewable':editable?'draft':'')
  const pageParam=Number(params.get('page'))
  const page=Number.isSafeInteger(pageParam)&&pageParam>=0?pageParam:0
  const status=kind==='plans'?'approved':closed?'submitted':state
  const farmer=params.get('farmer_id')||'', farm=params.get('farm_id')||''
  const {data: areas,error: areasError,reload: reloadAreas}=useData<Area[]>('/areas')
  const search=new URLSearchParams({limit:'25',offset:String(page*25)})
  if(kind==='uploads')search.set('for_upload','true')
  if(kind==='review-send')search.set('for_review','true')
  if(status)search.set('state',status)
  if(area)search.set('area',area)
  if(query)search.set('q',query)
  if(supervisor)search.set('supervisor',supervisor)
  if(farmer)search.set('farmer_id',farmer)
  if(farm)search.set('farm_id',farm)
  for(const key of surveyFilters)if(params.get(key))search.set(key,params.get(key)!)
  const {data,error,reload}=useData<SurveyPageData>('/surveys?'+search)
  const plans=kind==='plans'
  const copy=queueCopy[kind]
  function filter(name: string, value: string) {
    const next=new URLSearchParams(params)
    if(value)next.set(name,value)
    else next.delete(name)
    if(name!=='page')next.delete('page')
    setParams(next)
  }
  const scopedAreas=areas?.filter(item=>!supervisor||item.supervisor_id===supervisor)
  const options=(title:string,key:string,values:[string,string][]) => <label key={key}>{t(title)}
    <select value={params.get(key)||''} onChange={e=>filter(key,e.target.value)}>{values.map(([value,text])=><option value={value} key={value}>{t(text)}</option>)}</select>
  </label>
  const dateFilter=(key:string,title:string)=><label key={key}>{t(title)}<input type="date" value={params.get(key)||''} onChange={e=>filter(key,e.target.value)}/></label>
  if(kind==='uploads'&&(!farmer||!farm))return <Navigate to="/uploads" replace/>
  return <>
    <Header title={copy.title} intro={kind==='uploads'?[params.get('farmer_name')||farmer,params.get('farm_name')||farm].join(' · '):query?t('Survey results for “')+query+'”':copy.intro}
      action={kind==='uploads'?<LinkButton to="/uploads">{t("New survey")}</LinkButton>:undefined}/>
    <Panel title={t("Filters")}>
      {(areasError)&&<Pending error={areasError} retry={reloadAreas}/>}
      <div className="filters queue-filters">
        {kind!=='uploads'&&<><ValueHelp label="Farmer" kind="farmer" value={farmer?{_id:farmer,name:params.get('farmer_name')||undefined}:null}
          onChange={row=>{const next=new URLSearchParams(params);['farmer_id','farmer_name','farm_id','farm_name','page'].forEach(k=>next.delete(k));if(row){next.set('farmer_id',row._id);next.set('farmer_name',row.name||'')}setParams(next)}}/>
        <ValueHelp label="Farm" kind="farm" disabled={!farmer} context={{farmer_id:farmer}} value={farm?{_id:farm,name:params.get('farm_name')||undefined}:null}
          onChange={row=>{const next=new URLSearchParams(params);['farm_id','farm_name','page'].forEach(k=>next.delete(k));if(row){next.set('farm_id',row._id);next.set('farm_name',row.name||'')}setParams(next)}}/>
        {(closed||manager)&&<ValueHelp label="Supervisor" kind="assigned_supervisor" value={supervisor?{_id:supervisor,name:params.get('supervisor_name')||areas?.find(item=>item.supervisor_id===supervisor)?.supervisor_name}:null} onChange={row=>{
          const next=new URLSearchParams(params)
          next.delete('supervisor');next.delete('supervisor_name')
          if(row){next.set('supervisor',row._id);if(row.name)next.set('supervisor_name',row.name)}
          next.delete('area');next.delete('page');setParams(next)
        }}/>}
        <label>{t("Area")}<select value={area} onChange={e=>filter('area',e.target.value)}><option value="">{t("All areas")}</option>{scopedAreas?.map(item=><option key={item._id} value={item._id}>{item.name}</option>)}</select></label>
        </>}
        {!closed&&<label>{t("Status")}<select value={state} onChange={e=>filter('state',e.target.value)}>{!editable&&<option value="">{t("All statuses")}</option>}{(kind==='uploads'?['draft','recheck']:editable?['reviewable','draft','recheck','supervisor_review']:['draft','supervisor_review','submitted','recheck','approved','rejected']).map(value=><option key={value} value={value}>{label(value)}</option>)}</select></label>}
        <form className="report-search" key={query} onSubmit={e=>{e.preventDefault();filter('q',String(new FormData(e.currentTarget).get('q')||'').trim())}}>
          <label>{t("Find survey")}<input type="search" name="q" defaultValue={query} maxLength={100} placeholder={t("Area, section or supervisor")}/></label><button className="button secondary">{t("Search")}</button>
        </form>
      </div>
      <details open={surveyFilters.some(key=>params.has(key))||undefined}>
        <summary>{t('More filters')}</summary>
        <div className="filters queue-filters">
          {dateFilter('survey_from','Survey date from')}{dateFilter('survey_to','Survey date to')}
          {options('Analysis module','analysis_mode',[['','All'],['tree','Tree counting'],['fruit','Fruit health'],['both','Tree counting and fruit health']])}
          {kind!=='uploads'&&options('Survey author','author_role',[['','All'],['supervisor','Supervisor'],['farmer','Farmer']])}
          {manager&&options('Responsibility','assigned_only',[['','All visible surveys'],['true','Assigned to me']])}
          {kind==='reports'&&options('Survey workload','open_only',[['','All'],['true','Open surveys']])}
          {plans&&<>{dateFilter('harvest_from','Harvest date from')}{dateFilter('harvest_to','Harvest date to')}
            {options('Execution status','execution',[['','All'],['not_started','Not started'],['in_progress','In progress'],['completed','Completed'],['overdue','Overdue']])}</>}
          {options('Sort by','order',[['','Last updated'],['newest','Newest survey date'],['oldest','Oldest survey date']])}
          <button type="button" className="button secondary" onClick={()=>{
            const next=new URLSearchParams(params);for(const key of [...surveyFilters,'page'])next.delete(key);setParams(next)
          }}>{t('Clear extra filters')}</button>
        </div>
      </details>
    </Panel>
    {closed&&data&&<MetricCards items={plans?[
      {icon:ClipboardCheck,name:'Approved Surveys',value:data.total,tone:'green'},
      {icon:MapPin,name:'Approved Areas',value:data.total===data.items.length?new Set(data.items.map(item=>item.area_id)).size:'—'},
      {icon:Users,name:'Assigned Supervisors',value:data.total===data.items.length?new Set(data.items.map(item=>item.supervisor_id)).size:'—'},
      {icon:CalendarDays,name:'Completed Surveys',value:data.total===data.items.length?data.items.filter(item=>item.plan?.progress==='completed').length:'—',tone:'green'},
    ]:[{icon:ClipboardCheck,name:'Awaiting Decision',value:data.total,tone:'green'}]}/>}
    <div className={plans?'dashboard-grid plan-grid':undefined}><Panel title={copy.panel}>
      {!data||error?<Pending error={error} retry={reload}/>:!data.items.length?<Empty>{t(copy.empty)}</Empty>:plans?<div className="table-wrap"><table><thead><tr><th>{t("Area / section")}</th><th>{t("Selected bunches")}</th><th>{t("Harvest date")}</th><th>{t("Supervisor")}</th><th>{t("Execution")}</th><th>{t("Action")}</th></tr></thead><tbody>
        {data.items.map(survey=><RecordTableRow key={survey._id} onOpen={()=>navigate('/surveys/'+survey._id+'/decision')}>
          <td>{survey.area_name} / {survey.section}</td><td>{survey.review?.candidate_ids?.length??0}</td><td>{prettyDate(survey.plan?.approved_date)}</td>
          <td>{survey.supervisor_name}</td><td><Badge value={survey.plan?.progress||'not_started'}/></td>
          <td><Link to={'/surveys/'+survey._id+'/decision'} className="table-link">{copy.action}</Link></td></RecordTableRow>)}
      </tbody></table></div>:<SurveyRows rows={data.items} dest={queueSteps[kind]} action={copy.action}/>}
      {data&&(page>0||data.total>25)&&<div className="queue-pagination"><span>{t("Page")} {page+1} of {Math.max(1,Math.ceil(data.total/25))}</span>
        <button className="button secondary" disabled={!page} onClick={()=>filter('page',String(page-1))}>{t("Previous")}</button>
        <button className="button secondary" disabled={(page+1)*25>=data.total} onClick={()=>filter('page',String(page+1))}>{t("Next")}</button></div>}
    </Panel>{plans&&<Panel title={t("Next Steps")}><ol className="next-steps">
      <li>{t("Open the approved work for each area.")}</li><li>{t("Confirm dates with the assigned supervisor.")}</li><li>{t("Update field progress as work is completed.")}</li>
    </ol></Panel>}</div>
  </>
}
