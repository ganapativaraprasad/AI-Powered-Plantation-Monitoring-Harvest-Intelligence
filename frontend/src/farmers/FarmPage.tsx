import { lazy, Suspense, useState } from 'react'
import { Link, useLocation, useNavigate, useParams } from 'react-router-dom'
import { api, errorMessage, type User } from '../api'
import { t } from '../language'
import { Badge, EditDialog, EditHistory, Empty, Header, LinkButton, Panel, Pending, RecordDialog, prettyDate, Thumb, today, useData } from '../shared'
import type { Job, Notice, Result, Survey } from '../types'
import { Field, FormActions, useDirtyForm, useObjectPhoto } from './Directory'
import { Harvests } from './Harvests'
import { Bread, Facts, FilterBar, FilterInput, fmt, Indicators, Pager, Table, useTable, ValueHelp,
  type Farm, type FarmerDetail, type FarmSurvey, type ImageRow, type Page, type Section, type Selected } from './tables'

type FarmDetail={farm:Farm;summary:Farm}
const FarmLandMap=lazy(()=>import('../SurveyAreas').then(module=>({default:module.FarmLandMap})))

export function FarmPage({user}:{user:User}) {
  const {farmId,tab}=useParams()
  const path='/farms/'+farmId
  const location=useLocation()
  const {data,error,reload}=useData<FarmDetail>(path)
  if(!data||error)return <Pending error={error} retry={reload}/>
  const {farm,summary}=data
  const mine=user.role==='farmer'
  const tabs=[['Farm Details',''],['Sections','/sections'],['Surveys','/surveys'],['Images','/images'],['AI Analysis','/analysis'],['Harvests','/harvests']]
  return <>
    <Bread items={mine? [['My Farms','/my-farms'],[farm._id]] : [['Farmers','/farmers'],[farm.farmer_id,'/farmers/'+farm.farmer_id],['Farms','/farmers/'+farm.farmer_id+'/farms'],[farm._id]]}/>
    <div className="registry-object"><div><h1>{farm.name}</h1><p>{farm._id} · {farm.farmer_name} ({farm.farmer_id}) · {farm.village}, {farm.district} · {fmt(farm.land_area)} {t(farm.land_unit)}</p></div><Badge value={farm.status}/>
      {user.role==='supervisor'&&<Link className="button secondary" to={path+'/edit'}>{t('Edit Farm')}</Link>}</div>
    <Indicators items={ [['Latest Verified Oil Palm Count',fmt(summary.verified_count?.count)],['Last Survey Date',prettyDate(summary.last_survey_date)],['Last Actual Harvest Date',prettyDate(summary.last_actual_date)]] }/>
    <nav className="tabs workflow-tabs" aria-label={t('Farm profile')}>{tabs.map(([label,slug])=><Link key={label} className={location.pathname===path+slug?'active':''} aria-current={location.pathname===path+slug?'page':undefined} to={path+slug}>{t(label)}</Link>)}</nav>
    {tab==='surveys'?<FarmSurveys farm={farm} user={user}/>:tab==='sections'?<Sections farm={farm} canEdit={user.role==='supervisor'} onChanged={reload}/>:tab==='images'?<Images farm={farm}/>:
      tab==='analysis'?<Analysis farm={farm} user={user} onVerified={reload}/>:tab==='harvests'?<Harvests farmId={farm._id} farmerId={farm.farmer_id} user={user} onChanged={reload}/>:
      <>{mine&&<Suspense fallback={<Pending/>}><FarmLandMap farm={farm}/></Suspense>}
      <Panel title="Farm Details"><Facts items={ [['Farm ID',farm._id],['Farmer ID',farm.farmer_id],['Farm Name',farm.name],['State',farm.state],['District',farm.district],['Mandal',farm.mandal],['Village',farm.village],
        ['Land Area',fmt(farm.land_area)+' '+t(farm.land_unit)],['Crop Type',t(farm.crop_type)],['Plantation Type',t(farm.plantation_type==='oil_palm'?'Oil Palm':'Mixed Plantation')],
        ['Planting date or year',farm.planted||'—'],['Estimated Tree Count',fmt(farm.estimated_count)],['Latitude',farm.latitude],['Longitude',farm.longitude],['Farm Description',farm.description||'—']] }/></Panel>
      <EditHistory entries={farm.edit_history}/></>}
  </>
}

function Sections({farm,canEdit,onChanged}:{farm:Farm;canEdit:boolean;onChanged:()=>void}) {
  const controls=useTable('/farms/'+farm._id+'/sections')
  const {data,error,reload}=useData<Page<Section>>(controls.url)
  const [section,setSection]=useState<Section>()
  const [editing,setEditing]=useState<{section:Section;version:number}>()
  const edit=(row:Section)=>setEditing({section:row,version:farm.metadata_version??0})
  const area=(row:Section)=>row.area?fmt(row.area)+' '+t(farm.land_unit):'—'
  return <Panel title="Sections">{error||!data?<Pending error={error} retry={reload}/>:<>
    <Table items={data.items} onOpenRow={setSection} columns={ [{label:'Section ID',value:r=>r._id},
      {label:'Section Name',value:r=><button type="button" className="text-button" onClick={()=>setSection(r)}>{r.name}</button>},
      {label:'Section Area',numeric:true,value:area},{label:'Status',value:r=><Badge value={r.status}/>},
      ...(canEdit?[{label:'Actions',value:(row:Section)=><button type="button" className="button secondary" onClick={()=>edit(row)}>{t('Edit Section')}</button>}]:[]),
    ] }/>
    <Pager total={data.total} offset={controls.offset} limit={controls.limit} change={controls.turn}/>
  </>}{section&&<RecordDialog title={section.name} onClose={()=>setSection(undefined)}>
    <Facts items={ [['Section ID',section._id],['Farm',farm.name],['Section Area',area(section)],['Status',<Badge value={section.status}/>]] }/>
    {canEdit&&<button type="button" className="button secondary" onClick={()=>{edit(section);setSection(undefined)}}>{t('Edit Section')}</button>}
  </RecordDialog>}
  {editing&&<EditDialog key={editing.section._id} title={t('Edit Section')+' · '+editing.section.name} onClose={()=>setEditing(undefined)} onSave={async fields=>{
    const sectionArea=fields.get('area')
    await api.patch('/farms/'+farm._id+'/sections/'+editing.section._id,{name:fields.get('name'),area:sectionArea?Number(sectionArea):null,
      status:fields.get('status'),expected_version:editing.version})
    reload();onChanged()
  }}><div className="filter-grid">
    <Field label="Section Name" name="name" required maxLength={100} defaultValue={editing.section.name}/>
    <Field label="Section Area" name="area" type="number" min="0.001" step="any" defaultValue={editing.section.area==null?'':String(editing.section.area)}/>
    <Field label="Status" name="status" options={[['active','Active'],['inactive','Inactive']]} defaultValue={editing.section.status}/>
  </div></EditDialog>}</Panel>
}

const surveyStates:[string,string][]=[['draft','Draft'],['supervisor_review','Supervisor review'],['submitted','Submitted'],['recheck','Recheck'],['approved','Approved'],['rejected','Rejected']]

export function FarmSurveys({farm,user}:{farm?:Farm;user:User}) {
  const controls=useTable(farm?'/farms/'+farm._id+'/surveys':'/surveys',{},farm?'survey_date':'')
  const {data,error,reload}=useData<Page<FarmSurvey>>(controls.url)
  const path=farm?'/farms/'+farm._id:'/my-farms'
  const surveyPath=(row:FarmSurvey)=>'/surveys/'+row._id+(row.state==='supervisor_review'&&user.role==='supervisor'?'/review':'')
  return <>
    {!farm&&<Header title="My Surveys"/>}
    {user.role!=='manager'&&<div className="actions registry-toolbar"><LinkButton to={farm?path+'/new-survey':'/farm-surveys/new'}>{t('Create Survey')}</LinkButton></div>}
    <FilterBar controls={controls}>
      <FilterInput label="Survey ID" name={farm?'_id':'q'} values={controls.draft} change={controls.setDraft}/>
      <FilterInput label="Review Status" name="state" values={controls.draft} change={controls.setDraft} options={surveyStates}/>
      <FilterInput label="Survey date from" name="survey_from" type="date" values={controls.draft} change={controls.setDraft}/>
      <FilterInput label="Survey date to" name="survey_to" type="date" values={controls.draft} change={controls.setDraft}/>
      <FilterInput label="Analysis module" name="analysis_mode" values={controls.draft} change={controls.setDraft}
        options={[['tree','Tree counting'],['fruit','Fruit health'],['both','Tree counting and fruit health']]}/>
    </FilterBar>
    <Panel title="Surveys">{error||!data?<Pending error={error} retry={reload}/>:<>
      <Table items={data.items} onSort={farm?controls.order:undefined} sort={controls.sort} direction={controls.direction} rowTo={surveyPath} columns={ [
        {label:'Survey ID',key:'_id',value:r=><Link className="table-link" to={'/surveys/'+r._id}>{r._id}</Link>},
        {label:'Farm',value:r=>r.area_name},{label:'Section',value:r=>r.section||'—'},{label:'Survey Date',key:'survey_date',value:r=>prettyDate(r.survey_date)},
        {label:'Created By',value:r=>r.created_by_name||r.supervisor_name},{label:'Number of Images',numeric:true,value:r=>r.image_count??r.images.length},
        {label:'Analysis Status',value:r=>r.analysis_status?<Badge value={r.analysis_status}/>:'—'},
        {label:'Review Status',key:'state',value:r=><Badge value={r.state}/>},{label:'Actions',value:r=><div className="actions">
          <Link to={surveyPath(r)}>{t('View Survey')}</Link>
          {['draft','recheck'].includes(r.state)&&((user.role==='farmer'&&r.created_by===user._id)||(user.role==='supervisor'&&r.supervisor_id===user._id&&r.author_role!=='farmer'))&&
            <Link to={'/surveys/'+r._id+'/upload?edit=survey'}>{t('Edit Survey')}</Link>}
        </div>},
      ] }/><Pager total={data.total} offset={controls.offset} limit={controls.limit} change={controls.turn}/>
    </>}</Panel>
  </>
}

function Images({farm}:{farm:Farm}) {
  const controls=useTable('/farms/'+farm._id+'/images',{},'image.uploaded_at')
  const {data,error,reload}=useData<Page<ImageRow>>(controls.url)
  const [gallery,setGallery]=useState(false),[preview,setPreview]=useState<{row:ImageRow;annotated:boolean}>()
  const photo=useObjectPhoto(preview?(preview.annotated?preview.row.annotation?.replace(/^\/api\/v1/,'')||'':
    '/surveys/'+preview.row.survey_id+'/images/'+preview.row.image._id):'')
  const openImage=(row:ImageRow)=>setPreview({row,annotated:false})
  const openAnnotation=(row:ImageRow)=>setPreview({row,annotated:true})
  const {draft,setDraft}=controls
  const thumbnail=(row:ImageRow)=><Thumb survey={row.survey_id} image={row.image}/>
  return <>
    <FilterBar controls={controls}>
      <FilterInput label="Image Type" name="view" values={draft} change={setDraft} options={ [['top','Top view'],['close','Close view']] }/>
      <ValueHelp label="Survey" kind="survey" context={{farm_id:farm._id}} value={draft.survey_id?{_id:draft.survey_id,name:draft.survey_name}:null}
        onChange={row=>setDraft({...draft,survey_id:row?._id||'',survey_name:row?.name||''})}/>
      <FilterInput label="Capture date from" name="captured_from" type="date" values={draft} change={setDraft}/>
      <FilterInput label="Capture date to" name="captured_to" type="date" values={draft} change={setDraft}/>
      <FilterInput label="Analysis Status" name="analysis_status" values={draft} change={setDraft} options={ [['pending','Pending'],['completed','Completed'],['failed','Failed']] }/>
    </FilterBar>
    <Panel title="Images"><button type="button" className="button secondary" onClick={()=>setGallery(!gallery)}>{t(gallery?'Table view':'Gallery view')}</button>
      {error||!data?<Pending error={error} retry={reload}/>:<>
        {gallery&&data.items.length?<div className="registry-gallery">{data.items.map(row=><figure key={row._id}>{thumbnail(row)}<figcaption>{row.image.name}
          {row.annotation&&<button className="text-button" onClick={()=>openAnnotation(row)}>{t('Annotated image')}</button>}</figcaption></figure>)}</div>:
        <Table items={data.items} sort={controls.sort} direction={controls.direction} onSort={controls.order} onOpenRow={openImage} columns={ [
          {label:'Preview',value:thumbnail},{label:'Image',key:'image.name',value:r=><button type="button" className="text-button" onClick={()=>openImage(r)}>{r.image.name}</button>},
          {label:'Image Type',key:'image.view',value:r=>t(r.image.view==='top'?'Top view':'Close view')},
          {label:'Capture Date',key:'image.captured_on',value:r=>prettyDate(r.image.captured_on)},
          {label:'Upload Date',key:'image.uploaded_at',value:r=>prettyDate(r.image.uploaded_at)},{label:'Uploaded By',value:r=>r.image.uploader_name||'—'},
          {label:'Survey',key:'survey_id',value:r=><Link to={'/surveys/'+r.survey_id}>{r.survey_id}</Link>},
          {label:'Analysis Status',key:'analysis_status',value:r=><Badge value={r.analysis_status}/>},
          {label:'Actions',value:r=>r.annotation?<button className="text-button" onClick={()=>openAnnotation(r)}>{t('Annotated image')}</button>:'—'},
        ] }/>}<Pager total={data.total} offset={controls.offset} limit={controls.limit} change={controls.turn}/>
      </>}
    </Panel>
    {preview&&<RecordDialog title={preview.annotated?t('Annotated image'):preview.row.image.name} onClose={()=>setPreview(undefined)}>
      {photo?<img className="registry-annotation" src={photo} alt={preview.row.image.name}/>:<p>{t('Preview unavailable')}</p>}
      <Facts items={ [['Image Type',t(preview.row.image.view==='top'?'Top view':'Close view')],
        ['Capture Date',prettyDate(preview.row.image.captured_on)],
        ['Survey',<Link to={'/surveys/'+preview.row.survey_id}>{preview.row.survey_id}</Link>]] }/>
    </RecordDialog>}
  </>
}

function VerifyCount({result,reload}:{result:FarmResult;reload:()=>void}) {
  const [open,setOpen]=useState(false),[busy,setBusy]=useState(false),[error,setError]=useState('')
  if(!open)return <button type="button" className="text-button" onClick={()=>setOpen(true)}>{t('Verify count')}</button>
  return <form className="form count-form" onSubmit={e=>{
    e.preventDefault();const input=new FormData(e.currentTarget)
    setBusy(true);setError('')
    void api.put('/tree-count/results/'+result._id+'/verification',{count:Number(input.get('count')),notes:input.get('notes')})
      .then(()=>{setOpen(false);reload()}).catch(err=>setError(errorMessage(err))).finally(()=>setBusy(false))
  }}><Field label="Verified Oil Palm Count" name="count" type="number" min={0} required defaultValue={String(result.verification?.count??result.record?.tree_counts_by_type?.oil_palm??'')}/>
    <Field label="Field observations" name="notes" required maxLength={3000}/>
    <div className="actions"><button className="button secondary" disabled={busy}>{t('Save')}</button><button type="button" className="text-button" onClick={()=>setOpen(false)}>{t('Cancel')}</button></div>
    {error&&<p role="alert">{error}</p>}
  </form>
}

type FarmResult=Result & {survey_id:string;verification?:{count:number}}
type FarmJob=Job & {survey_id:string;created_at:string}
const resultPath=(row:FarmResult)=>'/surveys/'+row.survey_id+'/results?'+new URLSearchParams({view:row.kind,result:row._id})
function Analysis({farm,user,onVerified}:{farm:Farm;user:User;onVerified:()=>void}) {
  const [jobs,setJobs]=useState(false)
  const [selectedJob,setSelectedJob]=useState<FarmJob>()
  const controls=useTable('/farms/'+farm._id+(jobs?'/jobs':'/results'),{},'created_at')
  const result=useData<Page<FarmResult>>(jobs?'':controls.url,0,fetchPage<FarmResult>)
  const job=useData<Page<FarmJob>>(jobs?controls.url:'',0,fetchPage<FarmJob>)
  const view=jobs?job:result
  return <>
    <div className="actions registry-toolbar"><button className="button secondary" onClick={()=>{setJobs(!jobs);controls.clear()}}>{t(jobs?'Show Results':'Show Jobs')}</button>
      <Link className="button secondary" to={'/analysis-reports?'+new URLSearchParams({farm_id:farm._id})}>{t('Saved reports')}</Link></div>
    <FilterBar controls={controls}>
      <ValueHelp label="Survey" kind="survey" context={{farm_id:farm._id}} value={controls.draft.survey_id?{_id:controls.draft.survey_id,name:controls.draft.survey_name}:null}
        onChange={row=>controls.setDraft({...controls.draft,survey_id:row?._id||'',survey_name:row?.name||''})}/>
      <FilterInput label="Analysis Type" name="kind" values={controls.draft} change={controls.setDraft} options={ [['tree','Tree counting'],['fruit','Fruit and harvest']] }/>
    </FilterBar>
    <Panel title={jobs?'Analysis Jobs':'Analysis Results'}>{view.error||!view.data?<Pending error={view.error} retry={view.reload}/>:<>
      {jobs&&job.data?<Table items={job.data.items} onOpenRow={setSelectedJob} columns={ [
        {label:'Analysis ID',value:r=><button type="button" className="text-button" onClick={()=>setSelectedJob(r)}>{r._id}</button>},{label:'Survey',value:r=><Link to={'/surveys/'+r.survey_id}>{r.survey_id}</Link>},
        {label:'Analysis Type',value:r=>t(r.kind==='tree'?'Tree counting':'Fruit and harvest')},{label:'Analysis Date',value:r=>prettyDate(r.created_at)},{label:'Status',value:r=><Badge value={r.status}/>},
      ] }/>:result.data&&<Table items={result.data.items} sort={controls.sort} direction={controls.direction} onSort={controls.order} rowTo={resultPath} columns={ [
        {label:'Analysis ID',key:'_id',value:r=>r._id},{label:'Survey',value:r=>r.survey_id},{label:'Image',value:r=>r.image_ids.join(', ')||'—'},
        {label:'Analysis Type',key:'kind',value:r=>t(r.kind==='tree'?'Tree counting':'Fruit and harvest')},
        {label:'Analysis Engine',value:r=>r.source==='mock'||r.record?.is_mock?<Badge value="mock"/>:r.source==='provider'||r.source==='gemini'?'Gemini':t('Unavailable')},
        {label:'Model Version',value:r=>r.record?.model_version||r.record?.serving_model||r.record?.options?.model||'—'},
        {label:'Analysis Date',key:'created_at',value:r=>prettyDate(r.created_at)},
        {label:'Oil Palm Count',numeric:true,value:r=>fmt(r.source==='mock'||r.record?.is_mock?null:r.record?.tree_counts_by_type?.oil_palm)},
        {label:'Fruit Assessment',value:r=>r.record?.validated_maturity?t(r.record.validated_maturity):'—'},
        {label:'Verification Status',value:r=>r.verification?t('Verified'):t('Unverified')},
        {label:'Analysis Status',key:'analysis_status',value:r=><Badge value={r.analysis_status}/>},
        {label:'Actions',value:r=><><Link to={resultPath(r)}>{t('View Result')}</Link>
          {user.role==='supervisor'&&r.kind==='tree'&&r.source==='provider'&&r.analysis_status==='completed'&&<VerifyCount result={r} reload={()=>{result.reload();onVerified()}}/>}</>},
      ] }/>}
      <Pager total={view.data.total} offset={controls.offset} limit={controls.limit} change={controls.turn}/>
    </>}</Panel>
    {selectedJob&&<RecordDialog title="Analysis Details" onClose={()=>setSelectedJob(undefined)}>
      <Facts items={ [['Analysis ID',selectedJob._id],['Analysis Date',prettyDate(selectedJob.created_at)],
        ['Status',<Badge value={selectedJob.status}/>],['Analysis Type',t(selectedJob.kind==='tree'?'Tree counting':'Fruit and harvest')],
        ['Images',selectedJob.done+' / '+selectedJob.total],['Failed',selectedJob.failed],
        ['Survey',<Link to={'/surveys/'+selectedJob.survey_id}>{selectedJob.survey_id}</Link>]] }/>
    </RecordDialog>}
  </>
}
async function fetchPage<T>(path:string,signal:AbortSignal) {
  return path?(await api.get<Page<T>>(path,{signal})).data:{items:[],total:0}
}

export function FarmSurveyForm({user}:{user:User}) {
  const {farmId}=useParams()
  const detail=useData<FarmDetail>(farmId?'/farms/'+farmId:'',0,asyncNoFarm)
  const [owner,setOwner]=useState<Selected|null>(user.role==='farmer'?{_id:user._id,name:user.name}:null)
  const [choice,setFarm]=useState<Selected|null>(null)
  const [section,setSection]=useState<Selected|null>(null)
  const form=useDirtyForm()
  const navigate=useNavigate()
  const farm=detail.data?.farm
  const supervisor=user.role==='supervisor'
  const ownerId=farm?.farmer_id||owner?._id
  const selectedFarm=farm?{_id:farm._id,name:farm.name}:choice
  async function save(fields:FormData) {
    if(!selectedFarm||!ownerId)throw new Error(t('Select a farmer and farm to continue.'))
    const {data}=await api.post<Survey>('/surveys',{farmer_id:ownerId,farm_id:selectedFarm._id,
      section_id:section?._id,survey_date:fields.get('survey_date'),notes:fields.get('notes'),analysis_mode:fields.get('analysis_mode')})
    navigate('/surveys/'+data._id+'/upload')
  }
  if(farmId&&(!detail.data||detail.error))return <Pending error={detail.error} retry={detail.reload}/>
  return <>
    <Bread items={ [[user.role==='farmer'?'My Farms':'Farmers',user.role==='farmer'?'/my-farms':'/farmers'],...(farm?[[farm.name,'/farms/'+farm._id] as [string,string]]:[]),['Create Survey']] }/>
    <Header title={supervisor?'Upload Survey Images':'Create Survey'}
      intro={farm?[farm.farmer_name,farm.name].join(' · '):supervisor?'Choose a farmer, then choose one of their farms.':undefined}
      action={supervisor&&selectedFarm&&ownerId?<Link className="button secondary" to={'/uploads/drafts?'+new URLSearchParams({
        farmer_id:ownerId,farmer_name:farm?.farmer_name||owner?.name||ownerId,farm_id:selectedFarm._id,farm_name:selectedFarm.name||selectedFarm._id,
      })}>{t('Resume a survey')}</Link>:undefined}/>
    <form className="form registry-form" onChange={e=>{if(['survey_date','notes','analysis_mode'].includes(e.target.getAttribute('name')||''))form.changed()}} onSubmit={e=>void form.submit(e,save)}>
      <Panel title="Survey Details"><div className="filter-grid">
        <Field label="Analysis module" name="analysis_mode" required options={[
          ['', 'Choose an analysis module'],['tree','Tree counting'],['fruit','Fruit health'],['both','Tree counting and fruit health'],
        ]}/>
        {!farm&&user.role==='supervisor'&&<ValueHelp label="Farmer" kind="farmer" value={owner} required
          onChange={row=>{setOwner(row);setFarm(null);setSection(null)}} context={{status:'active'}}/>}
        {!farm&&<ValueHelp label="Farm" kind="farm" value={choice} disabled={!owner} required context={{farmer_id:owner?._id||'',status:'active',for_survey:'true'}}
          onChange={row=>{setFarm(row);setSection(null)}}/>}
        <ValueHelp label="Section" kind="section" value={section} disabled={!selectedFarm} context={{farm_id:selectedFarm?._id||'',status:'active'}}
          onChange={row=>{form.changed();setSection(row)}}/>
        <Field label="Survey Date" name="survey_date" type="date" required defaultValue={today()}/>
        <Field label="Field observations" name="notes" type="textarea" maxLength={3000}/>
      </div></Panel>
      <FormActions form={form} disabled={!ownerId||!selectedFarm} submitLabel={supervisor?'Continue to upload':'Save'} back={farm?'/farms/'+farm._id+'/surveys':user.role==='farmer'?'/my-farms':'/farmers'}/>
    </form>
  </>
}
async function asyncNoFarm(path:string,signal:AbortSignal) {
  return path?(await api.get<FarmDetail>(path,{signal})).data:undefined as unknown as FarmDetail
}

export function FarmerHome() {
  const {data,error,reload}=useData<FarmerDetail>('/farmers/me')
  const notices=useData<Notice[]>('/notifications')
  if(!data||error)return <Pending error={error} retry={reload}/>
  const summary=data.summary
  return <>
    <Header title="Overview" intro={data.farmer.name}/>
    <Indicators items={ [['Registered Farms',summary.farms],['Total Land Area',fmt(summary.land_acres)+' '+t('acres')],['Latest Verified Oil Palm Count',fmt(summary.verified_count?.count)],
      ['Active Surveys',summary.active_surveys],['Pending Supervisor Reviews',summary.pending_supervisor],['Upcoming Approved Harvests',summary.upcoming]] }/>
    <div className="actions registry-toolbar">
      <LinkButton to="/my-farms">{t('My Farms')}</LinkButton><LinkButton to="/farm-surveys/new">{t('Upload Plantation Images')}</LinkButton>
      <Link className="button secondary" to="/my-surveys">{t('View Analysis Results')}</Link>
      <Link className="button secondary" to="/my-profile/analysis">{t('AI Analysis History')}</Link>
      <Link className="button secondary" to="/my-harvests">{t('View Harvest History')}</Link>
    </div>
    <Panel title="Recent Analysis Results">{data.recent.length?<ul className="timeline">{data.recent.map(r=><li key={r._id}>
      <Link to={'/surveys/'+r.survey_id+'/results?view='+r.kind}>{t(r.kind==='tree'?'Tree counting':'Fruit and harvest')}</Link> · {prettyDate(r.created_at)} · <Badge value={r.source==='mock'||r.record?.is_mock?'mock':r.analysis_status}/></li>)}</ul>:<Empty>{t('No matching records.')}</Empty>}</Panel>
    <Panel title="Notifications and Required Actions">
      {notices.error||!notices.data?<Pending error={notices.error} retry={notices.reload}/>:notices.data.filter(n=>!n.read).length?
        <ul className="timeline">{notices.data.filter(n=>!n.read).slice(0,4).map(notice=><li key={notice._id}>
          <Link to={'/surveys/'+notice.survey_id}>{notice.subject||notice.message}</Link> · {t((notice.status||'').replaceAll('_',' ').replace(/^./,c=>c.toUpperCase()))}
        </li>)}</ul>:<Empty>{t('No notifications yet.')}</Empty>}
      <Link to="/notifications">{t('Notifications')}</Link></Panel>
  </>
}
