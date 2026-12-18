import { useState } from 'react'
import { Link, useSearchParams } from 'react-router-dom'
import { api, errorMessage, type User } from './api'
import { t } from './language'
import { Badge, Empty, Header, label, Panel, Pending, prettyDate, useData } from './shared'
import { Facts, FilterBar, FilterInput, fmt, Pager, Table, useTable, type Page } from './farmers/tables'
import type { AnalysisReport, ReportKind, ReportStatus, SurveyDetail } from './types'

export const reportTitles:Record<ReportKind,string>={tree:'Tree Count Report',health:'Fruit Health Report',harvest:'Harvest Report'}
const statusLabels:[ReportStatus,string][]=[
  ['saved','Saved'],['submitted','Awaiting approval'],['approved','Approved'],['rejected','Rejected'],['recheck','Recheck'],
]
const kindOptions:[string,string][]=Object.entries(reportTitles)
const reportStatus=(status:ReportStatus)=>statusLabels.find(([key])=>key===status)?.[1]||status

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
    {user.role==='supervisor'&&user._id===survey.supervisor_id&&<Link className="button secondary" to={'/surveys/'+survey._id+'/review'}>
      {t('Review harvest report')}</Link>}
  </Panel>
}

export function AnalysisReportPanel({detail,kind,user,reload,summary=false}:{
  detail:SurveyDetail;kind:'tree'|'health';user:User;reload:()=>void;summary?:boolean
}) {
  const {survey,results}=detail
  const report=survey.reports?.[kind]
  const [notes,setNotes]=useState(report?.notes||'')
  const [feedback,setFeedback]=useState('')
  const [busy,setBusy]=useState(false)
  const [error,setError]=useState('')
  const manager=user.role==='manager'
  const assignedSupervisor=user.role==='supervisor'&&survey.supervisor_id===user._id&&
    (survey.author_role!=='farmer'||survey.state!=='draft')
  const farmerAuthor=user.role==='farmer'&&survey.created_by===user._id&&['draft','recheck'].includes(survey.state)
  const resultKind=kind==='tree'?'tree':'fruit'
  const canSave=(assignedSupervisor||farmerAuthor)&&!detail.job?.active&&
    (!report||report.status==='saved'||report.status==='recheck')&&results.some(row=>
      row.kind===resultKind&&row.analysis_status==='completed'&&row.source===(kind==='tree'?'provider':'gemini')&&!row.record?.is_mock
    )
  const canSubmit=assignedSupervisor&&!detail.job?.active&&report?.status==='saved'
  const canDecide=manager&&survey.manager_id===user._id&&report?.status==='submitted'
  if(!report&&!canSave&&summary)return null

  async function action(value:'save'|'submit'|'approve'|'reject'|'recheck') {
    setBusy(true);setError('')
    try{
      await api.post('/surveys/'+survey._id+'/reports/'+kind,{action:value,notes:manager?feedback:notes})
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
      {canSubmit&&<button className="button secondary" disabled={busy||notes.trim()!==(report?.notes||'').trim()}
        onClick={()=>void action('submit')}>{t('Send to Manager for Approval')}</button>}
      {summary&&assignedSupervisor&&kind==='health'&&detail.candidates.length>0&&
        <Link className="button secondary" to={'/surveys/'+survey._id+'/review'}>{t('Prepare harvest report')}</Link>}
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
  const evidence=(id:string)=>'/surveys/'+surveyId+'/results?'+new URLSearchParams({view,result:id})
  return <>
    <Facts items={[
      ['Saved by',report.saved_by],['Images analyzed',(report.images_count??0)+' / '+(report.images_uploaded??0)],
      ...(kind==='tree'?[['Total trees across images',fmt(report.total_count)] as [string,string]]:[]),
      ['Report notes',report.notes||'—'],
    ]}/>
    {kind==='tree'&&<p className="muted">{t('Counts cover the analyzed images. Overlapping views may count the same trees twice.')}</p>}
    <Table items={(report.items||[]).map(row=>({...row,_id:row.result_id}))} rowTo={row=>evidence(row.result_id)} columns={[
      {label:'Images',value:row=>row.images.join(', ')},
      ...(kind==='tree'?[{label:'Tree Count',numeric:true,value:(row:NonNullable<AnalysisReport['items']>[number])=>fmt(row.count)},
        {label:'Verified Oil Palm Count',numeric:true,value:(row:NonNullable<AnalysisReport['items']>[number])=>fmt(row.verified_oil_palm)},
      ]:[{label:'Fruit health',value:(row:NonNullable<AnalysisReport['items']>[number])=><ul>{row.findings?.map((item,i)=><li key={i}>
        {[item.condition,item.validated_maturity,item.harvest_disposition].filter(Boolean).map(label).join(' · ')||'—'}</li>)}</ul>}]),
      {label:'Actions',value:row=><Link to={evidence(row.result_id)}>{t('View Result')}</Link>},
    ]}/>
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
