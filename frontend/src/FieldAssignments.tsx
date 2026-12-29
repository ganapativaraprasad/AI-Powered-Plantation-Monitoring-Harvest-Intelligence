import { useState, type FormEvent, type ReactNode } from 'react'
import { Link } from 'react-router-dom'
import { api, errorMessage, type User } from './api'
import { PersonPicker, type Person } from './Administration'
import { t } from './language'
import { ModalDialog } from './popups'
import { Badge, Header, Panel, Pending, prettyDate, useData } from './shared'
import { activeOptions, Facts, FilterBar, FilterInput, fmt, Indicators, Pager, Table, useTable, type Page } from './farmers/tables'

type Priority = 'normal'|'high'|'urgent'
type VisitStatus = 'unscheduled'|'upcoming'|'today'|'overdue'|'completed'
type Assignment = {version:number;priority:Priority;next_visit_on?:string|null;instructions:string;
  updated_at?:string;visit_completed_at?:string;visit_notes?:string}
type Event = {action:string;at:string;actor_name?:string;previous_supervisor_name?:string;supervisor_name?:string;
  next_visit_on?:string|null;priority?:Priority;notes?:string}
type Farm = {_id:string;name:string;farmer_id?:string;farmer_name:string;manager_name?:string;supervisor_name?:string;supervisor_id?:string;
  status:string;district?:string;mandal?:string;village?:string;crop_type?:string;plantation_type?:string;land_area?:number;
  land_unit?:string;section_count:number;open_surveys:number;last_survey_date?:string;assignment:Assignment;visit_status:VisitStatus;history?:Event[]}
type FieldSummary = {active:number;unassigned:number;today:number;overdue:number;upcoming:number}
const priorities: [Priority,string][] = [['normal','Normal'],['high','High'],['urgent','Urgent']]
const visitStatuses: [VisitStatus,string][] = [['unscheduled','Unscheduled'],['upcoming','Upcoming'],['today','Due today'],['overdue','Overdue'],['completed','Completed']]
const visitLabel = (status:VisitStatus) => visitStatuses.find(([key])=>key===status)?.[1]||status

export function FieldWorkSummary({supervisor}:{supervisor:boolean}) {
  const {data,error,reload}=useData<FieldSummary>('/administration/field-summary')
  const path=supervisor?'/my-assignments':'/farm-assignments'
  return <Panel title="Field assignments">
    {error||!data?<Pending error={error} retry={reload}/>:<Indicators items={[
      ['Active farms', <Link to={path+'?status=active'}>{fmt(data.active)}</Link>],
      ['Visits due today', <Link to={path+'?status=active&visit_status=today'}>{fmt(data.today)}</Link>],
      ['Overdue visits', <Link to={path+'?status=active&visit_status=overdue'}>{fmt(data.overdue)}</Link>],
      ['Upcoming visits', <Link to={path+'?status=active&visit_status=upcoming'}>{fmt(data.upcoming)}</Link>],
      ...(!supervisor?[['Unassigned farms', <Link to={path+'?status=active&assignment_status=unassigned'}>{fmt(data.unassigned)}</Link>] as [string,ReactNode]]:[]),
    ]}/>}
    <div className="actions"><Link className="button secondary" to={path}>{t(supervisor?'My assignments':'Farm assignments')}</Link></div>
  </Panel>
}

function VisitBadge({status}:{status:VisitStatus}) {
  const tone=status==='completed'?'positive':status==='overdue'?'danger':status==='today'?'attention':'neutral'
  return <span className={'badge '+tone}>{t(visitLabel(status))}</span>
}

export function FarmAssignments({user}:{user:User}) {
  const supervisor=user.role==='supervisor'
  const controls=useTable('/administration/farms',{},'name')
  const page=useData<Page<Farm>>(controls.url)
  const fields={values:controls.draft,change:controls.setDraft}
  const [farmId,setFarmId]=useState('')
  const [notice,setNotice]=useState('')
  return <>
    <Header title={supervisor?'My assignments':'Farm assignments'} intro={supervisor?'See assigned farms, visit dates, and field instructions.':'Allocate farms, plan field visits, and track completed work.'}/>
    {notice&&<p role="status" className="badge positive">{notice}</p>}
    <FilterBar controls={controls} openByDefault>
      <FilterInput label="Search farms" name="q" {...fields}/><FilterInput label="Farm ID" name="_id" {...fields}/>
      <FilterInput label="Farm Name" name="name" {...fields}/><FilterInput label="Farmer" name="farmer_name" {...fields}/>
      {user.role==='admin'&&<FilterInput label="Manager" name="manager_name" {...fields}/>}
      {!supervisor&&<><FilterInput label="Supervisor" name="supervisor_name" {...fields}/>
        <FilterInput label="Assignment status" name="assignment_status" options={[['assigned','Assigned'],['unassigned','Unassigned']]} {...fields}/></>}
      <FilterInput label="District" name="district" {...fields}/><FilterInput label="Mandal" name="mandal" {...fields}/>
      <FilterInput label="Village" name="village" {...fields}/><FilterInput label="Crop Type" name="crop_type" {...fields}/>
      <FilterInput label="Plantation Type" name="plantation_type" options={[['oil_palm','Oil Palm'],['mixed','Mixed Plantation']]} {...fields}/>
      <FilterInput label="Status" name="status" options={activeOptions} {...fields}/>
      <FilterInput label="Priority" name="priority" options={priorities} {...fields}/>
      <FilterInput label="Visit status" name="visit_status" options={visitStatuses} {...fields}/>
      <FilterInput label="Visit date from" name="visit_from" type="date" {...fields}/>
      <FilterInput label="Visit date to" name="visit_to" type="date" {...fields}/>
      {fields.values.supervisor_id&&<FilterInput label="Supervisor ID" name="supervisor_id" {...fields}/>}
      {fields.values.manager_id&&<FilterInput label="Manager ID" name="manager_id" {...fields}/>}
    </FilterBar>
    <Panel title={supervisor?'Assigned farms':'Registered farms'}>
      {page.error||!page.data?<Pending error={page.error} retry={page.reload}/>:<>
        <Table items={page.data.items} onOpenRow={row=>setFarmId(row._id)} onSort={controls.order} sort={controls.sort} direction={controls.direction} columns={[
          {label:'Farm Name',key:'name',value:row=><><strong>{row.name}</strong><small>{row._id} · {row.farmer_name}</small></>},
          {label:'District',key:'district',value:row=><>{row.district||'—'}{row.village&&<small>{row.village}</small>}</>},
          {label:'Land Area',key:'land_acres',numeric:true,value:row=>row.land_area==null?'—':fmt(row.land_area)+' '+t(row.land_unit||'')},
          ...(supervisor?[]:[{label:'Supervisor',value:(row:Farm)=>row.supervisor_name||t('Unassigned')}]),
          {label:'Priority',value:row=><span className={'badge '+(row.assignment.priority==='urgent'?'danger':row.assignment.priority==='high'?'attention':'neutral')}>{t(priorities.find(([key])=>key===row.assignment.priority)?.[1]||'Normal')}</span>},
          {label:'Next visit',key:'assignment.next_visit_on',value:row=><>{prettyDate(row.assignment.next_visit_on)}<small><VisitBadge status={row.visit_status}/></small></>},
          {label:'Open surveys',numeric:true,value:row=>row.open_surveys},
          {label:'Status',key:'status',value:row=><Badge value={row.status}/>},
          {label:'Actions',value:row=><button className="button secondary" onClick={()=>setFarmId(row._id)}>{t(supervisor?'View assignment':'Manage assignment')}</button>},
        ]}/>
        <Pager total={page.data.total} offset={controls.offset} limit={controls.limit} change={controls.turn}/>
      </>}
    </Panel>
    {farmId&&<AssignmentDialog key={farmId} farmId={farmId} user={user} close={()=>setFarmId('')} saved={message=>{
      setFarmId('');setNotice(t(message));page.reload()
    }}/>}
  </>
}

function AssignmentDialog({farmId,user,close,saved}:{farmId:string;user:User;close:()=>void;saved:(message:string)=>void}) {
  const path='/administration/farms/'+farmId
  const {data,error,reload}=useData<Farm>(path+'/assignment')
  if(!data||error)return <ModalDialog title="Farm assignment" className="record-dialog" onClose={close} footer={
    <button type="button" className="button secondary" onClick={close}>{t('Cancel')}</button>
  }><Pending error={error} retry={reload}/></ModalDialog>
  return <AssignmentForm key={data.assignment.version} farm={data} path={path} user={user} close={close} saved={saved} reload={reload}/>
}

function AssignmentForm({farm,path,user,close,saved,reload}:{farm:Farm;path:string;user:User;close:()=>void;saved:(message:string)=>void;reload:()=>void}) {
  const supervisor=user.role==='supervisor'
  const [person,setPerson]=useState<Person>()
  const [busy,setBusy]=useState(false)
  const [error,setError]=useState('')
  const assignment=farm.assignment
  const target=person?._id||farm.supervisor_id
  const canComplete=supervisor&&farm.status==='active'&&!!assignment.next_visit_on&&!assignment.visit_completed_at
  const openSurveys='/history?'+new URLSearchParams({farm_id:farm._id,farm_name:farm.name,farmer_id:farm.farmer_id||'',
    farmer_name:farm.farmer_name,open_only:'true',...(supervisor?{}:{assigned_only:'true'})})
  async function save(event:FormEvent<HTMLFormElement>) {
    event.preventDefault()
    const form=new FormData(event.currentTarget)
    setBusy(true);setError('')
    try {
      if(supervisor){
        await api.post(path+'/visit',{expected_version:assignment.version,notes:form.get('visit_notes')})
        saved('Field visit recorded.')
      }else{
        await api.put(path+'/assignment',{supervisor_id:target,expected_supervisor_id:farm.supervisor_id||null,
          expected_version:assignment.version,priority:form.get('priority'),next_visit_on:form.get('next_visit_on')||null,instructions:form.get('instructions')})
        saved('Farm assignment saved.')
      }
    }catch(err){setError(errorMessage(err))}finally{setBusy(false)}
  }
  const formId='field-assignment-form'
  const farmFacts=<Facts items={[
    ['Farmer',farm.farmer_name],['Location',[...new Set([farm.village,farm.mandal,farm.district].filter(Boolean))].join(', ')||'—'],
    ['Land Area',farm.land_area==null?'—':fmt(farm.land_area)+' '+t(farm.land_unit||'')],['Active sections',farm.section_count],
    ['Current supervisor',farm.supervisor_name||t('Unassigned')],['Responsible Manager',farm.manager_name],
    ['Open surveys',user.role!=='admin'&&farm.open_surveys>0?<Link to={openSurveys}>{farm.open_surveys}</Link>:farm.open_surveys],
    ['Last Survey Date',prettyDate(farm.last_survey_date)],
  ]}/>
  return <ModalDialog title={t('Farm assignment')+' · '+farm.name} className="record-dialog" onClose={()=>{if(!busy)close()}} footer={<>
    <button type="button" className="button secondary" disabled={busy} onClick={close}>{t('Close details')}</button>
    {(!supervisor||canComplete)&&<button className="button" type="submit" form={formId}
      disabled={busy||(!supervisor&&!target)}>{t(supervisor?'Record visit completed':'Save assignment')}</button>}
  </>}>
    {!supervisor&&farmFacts}
    <form id={formId} className="form" onSubmit={save}>
      {supervisor?<>
        <Facts items={[
          ['Priority',t(priorities.find(([key])=>key===assignment.priority)?.[1]||'Normal')],
          ['Next visit',prettyDate(assignment.next_visit_on)],['Visit status',<VisitBadge status={farm.visit_status}/>],
        ]}/>
        {assignment.instructions&&<><strong>{t('Field instructions')}</strong><p className="field-notes">{assignment.instructions}</p></>}
        {canComplete&&<label>{t('Visit notes')}<textarea name="visit_notes" rows={3} maxLength={1000}/></label>}
      </>:<>
        <div className="filter-grid">
          <label>{t('Priority')}<select name="priority" defaultValue={assignment.priority}>{priorities.map(([key,text])=><option value={key} key={key}>{t(text)}</option>)}</select></label>
          <label>{t('Next visit')}<input type="date" name="next_visit_on" defaultValue={assignment.next_visit_on||''}/></label>
        </div>
        <label>{t('Field instructions')}<textarea name="instructions" rows={3} defaultValue={assignment.instructions} maxLength={2000}/></label>
        {farm.open_surveys>0?<p className="callout">{t('Resolve open surveys for this farm before changing its supervisor.')}</p>:<details open={!farm.supervisor_id||undefined}>
          <summary>{t('Assign supervisor')}{person?' · '+person.name:''}</summary>
          <PersonPicker path={path+'/supervisors'} value={person} change={setPerson} workload/>
        </details>}
      </>}
      {assignment.visit_completed_at&&<Facts items={[
        ['Visit completed',prettyDate(assignment.visit_completed_at)],['Visit notes',assignment.visit_notes||'—'],
      ]}/>}
      {error&&<div className="alert" role="alert">{error} <button type="button" className="text-button" onClick={reload}>{t('Refresh assignment')}</button></div>}
    </form>
    <div className="actions">
      {user.role!=='admin'&&<Link className="button secondary" to={'/farms/'+farm._id}>{t('View farm')}</Link>}
      {supervisor&&farm.status==='active'&&<Link className="button secondary" to={'/farms/'+farm._id+'/new-survey'}>{t('Start survey')}</Link>}
    </div>
    {supervisor&&<details><summary>{t('Farm Details')}</summary>{farmFacts}</details>}
    {!!farm.history?.length&&<details><summary>{t('Assignment history')}</summary><ul className="timeline">
      {farm.history.map((entry,index)=><li key={entry.at+index}>
        <strong>{t(({assign_supervisor:'Supervisor assigned',schedule_visit:'Visit plan updated',complete_visit:'Visit completed'} as Record<string,string>)[entry.action]||entry.action)}</strong>
        {' · '}{prettyDate(entry.at)}{entry.actor_name&&' · '+entry.actor_name}
        {entry.action==='assign_supervisor'&&<p>{entry.previous_supervisor_name||t('Unassigned')} → {entry.supervisor_name||'—'}</p>}
        {entry.next_visit_on&&<p>{t('Next visit')} · {prettyDate(entry.next_visit_on)}</p>}
        {entry.notes&&<p className="field-notes">{entry.notes}</p>}
      </li>)}
    </ul></details>}
  </ModalDialog>
}
