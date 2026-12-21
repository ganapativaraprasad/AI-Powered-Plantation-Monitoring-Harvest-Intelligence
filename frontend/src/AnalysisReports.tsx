import { useState } from 'react'
import { Link, useSearchParams } from 'react-router-dom'
import { isAxiosError } from 'axios'
import { api, errorMessage, type User } from './api'
import { t } from './language'
import { Badge, Empty, Header, label, Panel, Pending, prettyDate, useData } from './shared'
import { Facts, FilterBar, FilterInput, fmt, Pager, Table, useLocalPage, useTable, type Page } from './farmers/tables'
import { treeProviderNames, type AnalysisReport, type ReportKind, type ReportStatus, type SurveyDetail } from './types'

export const reportTitles:Record<ReportKind,string>={tree:'Tree Count Report',health:'Fruit Health Report',harvest:'Harvest Report'}
const statusLabels:[ReportStatus,string][]=[
  ['saved','Saved'],['submitted','Awaiting approval'],['approved','Approved'],['rejected','Rejected'],['recheck','Recheck'],
]
const kindOptions:[string,string][]=Object.entries(reportTitles)
const reportStatus=(status:ReportStatus)=>statusLabels.find(([key])=>key===status)?.[1]||status
type AnalysisKind = 'tree'|'health'
type SubmissionDetails = {observed_on:string;notes:string}

function supervisorCanSend(detail:SurveyDetail,user:User) {
  const {survey}=detail
  return user.role==='supervisor'&&survey.supervisor_id===user._id&&
    (survey.author_role!=='farmer'||survey.state!=='draft')
}

function hasLiveResults(detail:SurveyDetail,kind:AnalysisKind) {
  return detail.results.some(row=>row.kind===(kind==='tree'?'tree':'fruit')&&row.analysis_status==='completed'&&
    row.source===(kind==='tree'?'provider':'gemini')&&!row.record?.is_mock)
}

export function ReportSubmissionPanel({detail,user,reload}:{detail:SurveyDetail;user:User;reload:()=>void}) {
  const {survey}=detail
  const [selected,setSelected]=useState<AnalysisKind[]>([])
  const [details,setDetails]=useState<Partial<Record<AnalysisKind,SubmissionDetails>>>({})
  const [pending,setPending]=useState<AnalysisKind|'send'|null>(null)
  const [error,setError]=useState('')
  const [sent,setSent]=useState('')
  const eligible=supervisorCanSend(detail,user)&&!detail.job?.active
  const kinds:AnalysisKind[]=survey.analysis_mode==='tree'?['tree']:survey.analysis_mode==='fruit'?['health']:['tree','health']
  const ready=selected.filter(kind=>kinds.includes(kind)&&survey.reports?.[kind]?.status==='saved')
  const path='/surveys/'+survey._id

  function fieldsFor(kind:AnalysisKind):SubmissionDetails {
    const report=survey.reports?.[kind]
    return details[kind]||{
      observed_on:report?.observed_on||survey.survey_date,
      notes:report?.notes||survey.field_observations||survey.notes||'',
    }
  }
  async function save(kind:AnalysisKind) {
    setPending(kind);setError('');setSent('')
    try {
      await api.post(path+'/reports/'+kind,{action:'save',notes:survey.reports?.[kind]?.notes||''})
      reload()
    } catch(err) {setError(errorMessage(err))}
    finally {setPending(null)}
  }
  async function submit() {
    if(!eligible||!ready.length||pending!==null)return
    setPending('send');setError('');setSent('')
    try {
      await api.post(path+'/report-submissions',{
        kinds:ready,details:Object.fromEntries(ready.map(kind=>[kind,fieldsFor(kind)])),
      })
      setSent(ready.length===2?'Both reports were sent for approval.':'Report sent for approval.')
      setSelected([])
      reload()
    } catch(err) {
      const missingRoute=isAxiosError(err)&&err.response?.status===404&&err.response.data?.detail==='Not Found'
      setError(missingRoute?t('This server has not loaded report submission yet. Restart FastAPI and try again.'):errorMessage(err))
      reload()
    }
    finally {setPending(null)}
  }

  return <Panel title="Select reports to send" sub="Select saved reports and add field details before sending them to the manager.">
    {!supervisorCanSend(detail,user)&&<p className="callout">{t('The assigned supervisor sends reports after the survey is ready for review.')}</p>}
    {detail.job?.active&&<p className="callout">{t('Wait for analysis to finish before saving or sending a report.')}</p>}
    <form className="form" onSubmit={event=>{event.preventDefault();void submit()}}>
    <div className="report-choices">
      {kinds.map(kind=>{
        const report=survey.reports?.[kind]
        const live=hasLiveResults(detail,kind)
        const canSave=eligible&&live&&(!report||report.status==='recheck')
        const choiceReady=report?.status==='saved'
        const view=kind==='tree'?'tree':'fruit'
        const fields=fieldsFor(kind)
        return <section className="report-choice" key={kind}>
          <div className="row-between">
            <label className="check">
              <input type="checkbox" checked={ready.includes(kind)} disabled={!eligible||!choiceReady||pending!==null}
                onChange={event=>setSelected(current=>event.target.checked?[...current,kind]:current.filter(value=>value!==kind))}/>
              <strong>{t(reportTitles[kind])}</strong>
            </label>
            <Badge value={report?reportStatus(report.status):live?'Ready to save':'Analysis required'}/>
          </div>
          <p>{t(kind==='tree'?'Tree totals and counts by image.':'Fruit condition and maturity findings.')}</p>
          {report&&<p>{t('Images analyzed')} {report.images_count??0} / {report.images_uploaded??0}
            {kind==='tree'&&<> · {t('Tree Count')} {fmt(report.total_count)}</>}
          </p>}
          {report?.manager_notes&&<p className="callout">{t('Manager note ·')} {report.manager_notes}</p>}
          {ready.includes(kind)&&<fieldset className="report-details" disabled={pending!==null||!eligible}>
            <legend>{t('Report details')}</legend>
            <label>{t('Observation date')}<input type="date" required value={fields.observed_on}
              onChange={event=>setDetails({...details,[kind]:{...fields,observed_on:event.target.value}})}/></label>
            <label>{t('Field observations')}<textarea rows={3} maxLength={3000} value={fields.notes}
              onChange={event=>setDetails({...details,[kind]:{...fields,notes:event.target.value}})}/></label>
          </fieldset>}
          <div className="actions">
            {canSave&&<button type="button" className="button secondary" disabled={pending!==null}
              onClick={()=>void save(kind)}>{t(report?'Update saved report':'Save analysis')}</button>}
            <Link className="table-link" to={report?reportPath(survey._id,kind):path+'/results?view='+view}>
              {t(report?'Open saved report':'View results')}</Link>
            {!live&&!report&&survey.author_role!=='farmer'&&eligible&&
              <Link className="table-link" to={path+'/upload'}>{t('Upload images')}</Link>}
          </div>
        </section>
      })}
    </div>
    <div className="actions">
      <button type="submit" className="button" disabled={!eligible||!ready.length||pending!==null}>
        {t(ready.length===2?'Send both reports':ready.length===1?'Send selected report':'Send to Manager for Approval')}</button>
    </div>
    </form>
    {error&&<p className="alert" role="alert">{error}</p>}
    {sent&&<p className="callout" role="status">{t(sent)}</p>}
  </Panel>
}

export function reportPath(surveyId:string,kind:ReportKind,manager=false) {
  return '/surveys/'+surveyId+(kind==='harvest'&&manager?'/decision':'/report?kind='+kind)
}

export function SavedHarvestReport({detail,user}:{detail:SurveyDetail;user:User}) {
  const {survey}=detail
  const report=survey.reports?.harvest
  return <Panel title={reportTitles.harvest}>
    {report?<Facts items={[
      ['Status',<Badge value={reportStatus(report.status)}/>],['Saved by',report.saved_by],['Saved',prettyDate(report.saved_at)],
      ['Selected Bunches',report.candidate_ids?.length??0],['Proposed harvest date',prettyDate(report.proposed_date)],
      ['Approved harvest date',prettyDate(survey.plan?.approved_date)],
      ['Report notes',report.notes],['Manager comments',report.manager_notes||'—'],
    ]}/>:<Empty>{t('No harvest report has been saved.')}</Empty>}
    {user.role==='supervisor'&&user._id===survey.supervisor_id&&<Link className="button secondary" to={'/surveys/'+survey._id+'/review?task=harvest'}>
      {t('Review harvest report')}</Link>}
  </Panel>
}

export function AnalysisReportPanel({detail,kind,user,reload,summary=false}:{
  detail:SurveyDetail;kind:'tree'|'health';user:User;reload:()=>void;summary?:boolean
}) {
  const {survey}=detail
  const report=survey.reports?.[kind]
  const [notes,setNotes]=useState(report?.notes||'')
  const [feedback,setFeedback]=useState('')
  const [busy,setBusy]=useState(false)
  const [error,setError]=useState('')
  const manager=user.role==='manager'
  const assignedSupervisor=supervisorCanSend(detail,user)
  const farmerAuthor=user.role==='farmer'&&survey.created_by===user._id&&['draft','recheck'].includes(survey.state)
  const canSave=(assignedSupervisor||farmerAuthor)&&!detail.job?.active&&
    (!report||report.status==='saved'||report.status==='recheck')&&hasLiveResults(detail,kind)
  const canSubmit=assignedSupervisor&&!detail.job?.active&&report?.status==='saved'
  const canDecide=manager&&survey.manager_id===user._id&&report?.status==='submitted'
  if(!report&&!canSave&&summary)return null

  async function action(value:'save'|'approve'|'reject'|'recheck') {
    setBusy(true);setError('')
    try{
      await api.post('/surveys/'+survey._id+'/reports/'+kind,{action:value,notes:manager?feedback:summary?report?.notes||'':notes})
      if(manager)setFeedback('')
      reload()
    }catch(err){setError(errorMessage(err))}
    finally{setBusy(false)}
  }
  return <Panel title={reportTitles[kind]}>
    {report&&<div className="actions">
      <Badge value={reportStatus(report.status)}/><span>{t('Saved')} {prettyDate(report.saved_at)}</span>
      {summary&&<Link className="table-link" to={reportPath(survey._id,kind)}>{t('Open saved report')}</Link>}
    </div>}
    {!summary&&report&&<ReportEvidence report={report} surveyId={survey._id} kind={kind}/>}
    {!report&&!canSave&&<Empty>{t('Complete a live analysis before saving this report.')}</Empty>}
    {report?.manager_notes&&<p className="callout">{t('Manager note ·')} {report.manager_notes}</p>}
    {canSave&&!summary&&<label>{t('Report notes')}<textarea value={notes} maxLength={3000} onChange={e=>setNotes(e.target.value)}/></label>}
    {canDecide&&<label>{t('Manager comments')}<textarea value={feedback} maxLength={3000} onChange={e=>setFeedback(e.target.value)}/></label>}
    <div className="actions">
      {canSave&&<button className="button" disabled={busy} onClick={()=>void action('save')}>{t(report?'Update saved report':'Save analysis')}</button>}
      {canSubmit&&<Link className="button secondary" to={'/surveys/'+survey._id+'/review'}>{t('Review & Send')}</Link>}
      {summary&&assignedSupervisor&&kind==='health'&&detail.candidates.length>0&&
        <Link className="button secondary" to={'/surveys/'+survey._id+'/review?task=harvest'}>{t('Prepare harvest report')}</Link>}
      {canDecide&&<>
        <button className="button" disabled={busy} onClick={()=>void action('approve')}>{t('Approve report')}</button>
        <button className="button secondary" disabled={busy||!feedback.trim()} onClick={()=>void action('recheck')}>{t('Request recheck')}</button>
        <button className="button secondary" disabled={busy||!feedback.trim()} onClick={()=>void action('reject')}>{t('Reject')}</button>
      </>}
    </div>
    {error&&<p className="alert" role="alert">{error}</p>}
  </Panel>
}

function ReportEvidence({report,surveyId,kind}:{report:AnalysisReport;surveyId:string;kind:'tree'|'health'}) {
  const view=kind==='tree'?'tree':'fruit'
  const page=useLocalPage((report.items||[]).map(row=>({...row,_id:row.result_id})),surveyId+kind)
  const evidence=(id:string)=>'/surveys/'+surveyId+'/results?'+new URLSearchParams({view,result:id})
  const hasLocalCounts=report.items?.some(item=>item.tree_provider==='local')
  return <>
    <Facts items={[
      ['Saved by',report.saved_by],['Images analyzed',(report.images_count??0)+' / '+(report.images_uploaded??0)],
      ['Observation date',prettyDate(report.observed_on)],
      ...(kind==='tree'?[[hasLocalCounts?'Total detections across images':'Total trees across images',fmt(report.total_count)] as [string,string]]:[]),
      ['Report notes',report.notes||'—'],
    ]}/>
    {kind==='tree'&&<p className="muted">{t('Counts cover the analyzed images. Overlapping views may count the same trees twice.')}</p>}
    {kind==='tree'&&hasLocalCounts&&<p className="muted">{t('The local model counts palm crowns. Gemini also counts other trees and banana plants.')}</p>}
    <Table items={page.items} rowTo={row=>evidence(row.result_id)} columns={[
      {label:'Images',value:row=>row.images.join(', ')},
      ...(kind==='tree'?[{label:'Tree Count',numeric:true,value:(row:NonNullable<AnalysisReport['items']>[number])=>fmt(row.count)},
        {label:'Tree counting provider',value:(row:NonNullable<AnalysisReport['items']>[number])=>row.tree_provider?t(treeProviderNames[row.tree_provider]):'—'},
        {label:'Verified Oil Palm Count',numeric:true,value:(row:NonNullable<AnalysisReport['items']>[number])=>fmt(row.verified_oil_palm)},
      ]:[{label:'Fruit health',value:(row:NonNullable<AnalysisReport['items']>[number])=><ul>{row.findings?.map((item,i)=><li key={i}>
        {[item.condition,item.validated_maturity,item.harvest_disposition].filter(Boolean).map(label).join(' · ')||'—'}</li>)}</ul>}]),
      {label:'Actions',value:row=><Link to={evidence(row.result_id)}>{t('View Result')}</Link>},
    ]}/>
    {page.pager.total>10&&<Pager {...page.pager}/>}
  </>
}

type ReportRow={_id:string;farm_id:string;farm_name:string;farmer_name:string;section?:string;survey_date:string;
  kind:ReportKind;status:ReportStatus;saved_at:string;total_count?:number}

export function AnalysisReports({user}:{user:User}) {
  const [params]=useSearchParams()
  const controls=useTable('/analysis-reports')
  const {draft,setDraft}=controls
  const {data,error,reload}=useData<Page<ReportRow>>(controls.url)
  const dest=(row:ReportRow)=>reportPath(row._id,row.kind,user.role==='manager')
  return <>
    <Header title="Analysis Reports"/>
    <FilterBar controls={controls} openByDefault>
      <FilterInput label="Farm, farmer or survey" name="q" values={draft} change={setDraft}/>
      {params.get('farm_id')&&<p>{t('Farm ID')} · {params.get('farm_id')}</p>}
      <FilterInput label="Report type" name="kind" values={draft} change={setDraft} options={kindOptions}/>
      <FilterInput label="Status" name="status" values={draft} change={setDraft} options={statusLabels.filter(([key])=>user.role!=='manager'||key!=='saved')}/>
    </FilterBar>
    <Panel title="Saved reports">
      {error||!data?<Pending error={error} retry={reload}/>:<>
        <Table items={data.items.map(row=>({...row,survey_id:row._id,_id:row._id+'-'+row.kind}))} rowTo={row=>dest({...row,_id:row.survey_id})} columns={[
          {label:'Farm',value:row=><Link to={'/farms/'+row.farm_id}>{row.farm_name||row.farm_id}</Link>},
          {label:'Farmer',value:row=>row.farmer_name},
          {label:'Survey Date',value:row=>prettyDate(row.survey_date)},
          {label:'Report type',value:row=>t(reportTitles[row.kind])},
          {label:'Tree Count',numeric:true,value:row=>fmt(row.total_count)},
          {label:'Status',value:row=><Badge value={reportStatus(row.status)}/>},
          {label:'Saved',value:row=>prettyDate(row.saved_at)},
          {label:'Actions',value:row=><Link to={dest({...row,_id:row.survey_id})}>{t('Open saved report')}</Link>},
        ]}/>
        <Pager total={data.total} offset={controls.offset} limit={controls.limit} change={controls.turn}/>
      </>}
    </Panel>
  </>
}
