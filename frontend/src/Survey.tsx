import { t, isTelugu } from './language'
import { useConfirm } from './popups'
import { Pager, useLocalPage, type Page, type Section } from './farmers/tables'
import { useCallback, useEffect, useRef, useState, type CSSProperties } from 'react'
import { isAxiosError } from 'axios'
import { Link, Navigate, NavLink, useNavigate, useParams, useSearchParams } from 'react-router-dom'
import { ArrowLeft, CalendarDays, Camera, Check, CircleAlert, ClipboardCheck, CloudUpload, MapPin, ShoppingBasket, Sprout, TriangleAlert, X } from 'lucide-react'
import { api, errorMessage, readTimeout, type User } from './api'
import { Badge, EditDialog, Empty, Header, MetricCards, Panel, Pending, RecordDialog, RecordTableRow, Thumb, isEditable, label, prettyDate, today, useData } from './shared'
import { treeProviderNames, type Area, type Candidate, type FruitRecord, type ImageRecord, type Job, type Result, type Survey, type SurveyDetail, type TreeProvider } from './types'
import { SectionMap } from './Dashboard'
import { AnalysisReportPanel, ReportSubmissionPanel, reportPath, reportTitles, SavedHarvestReport } from './AnalysisReports'

type ModelCatalog = {default: string | null; configured_default?: string; preferred_verification_model?:string|null; models: {id:string; name:string; available?: boolean | null}[]}
type Config = {profile?: string; thinking?: string; model: string; mode: string; customization: string; verify: boolean; verification_model?: string; crop_mode: string; roi?: number[]; isolate_roi?: boolean; harvest_context?: Record<string,unknown>}
const initialConfig: Config = {model:'',profile:'Standard',thinking:'low',mode:'batch',customization:'Research-Enhanced Gemini',verify:false,crop_mode:'Off'}
type TreeConfig = {model:string; scan_mode:'regional'|'overview'; palms_only:boolean; verify:boolean; verification_model:string}
const initialTreeConfig:TreeConfig={model:'',scan_mode:'overview',palms_only:false,verify:true,verification_model:''}
const fileExports = (record: unknown, name: string) => {
  const href=URL.createObjectURL(new Blob([JSON.stringify(record,null,2)],{type:'application/json'}))
  const link=document.createElement('a');link.href=href;link.download=name;link.click();setTimeout(()=>URL.revokeObjectURL(href),1000)
}

function fruitHealth(record:FruitRecord) {
  if(record.error)return 'Unknown'
  const condition=record.fruit_intelligence?.fruit_condition
  if(condition)return condition
  const visible=record.assessment?.visible_fruit_health
  if(visible==='apparently healthy')return 'Apparently healthy'
  if(visible==='abnormal'||visible==='unhealthy')return 'Needs Attention'
  return 'Unknown'
}

function FruitHealthOverview({record}:{record:FruitRecord}) {
  const bunches=record.individual_bunches?.length?record.individual_bunches:[record]
  const counts=new Map<string,number>()
  for(const bunch of bunches){
    const condition=fruitHealth(bunch)
    counts.set(condition,(counts.get(condition)||0)+1)
  }
  const flags=new Set(bunches.flatMap(bunch=>bunch.fruit_intelligence?.attention_category||[]))
  const signs=[
    ...(flags.has('Disease symptoms')?['Disease symptoms']:[]),
    ...(flags.has('Pest signs')?['Pest signs']:[]),
    ...(flags.has('Physical or visible abnormalities')?['Physical damage']:[]),
  ]
  const severity=bunches.length===1?record.assessment?.severity:undefined
  const highlights=[
    ...(severity&&['mild','moderate','severe'].includes(severity)?[t('Severity')+' · '+label(severity)]:[]),
    ...signs.slice(0,2).map(t),
  ]
  return <>
    <div className="actions fruit-health-summary">
      {Array.from(counts,([condition,count])=><span key={condition}>
        <Badge value={condition}/>{bunches.length>1&&<> {count} {t(count===1?'Bunch':'Bunches')}</>}
      </span>)}
      {highlights.length>0&&<span>{highlights.join(' · ')}</span>}
    </div>
    <details>
      <summary>{t('Full assessment')}</summary>
      {bunches.length===1?<FruitCards record={bunches[0]}/>:bunches.map((bunch,index)=>
        <details key={index} className="bunch-details">
          <summary>{t('Bunch')} {index+1} · {label(fruitHealth(bunch))}</summary>
          <FruitCards record={bunch}/>
        </details>
      )}
    </details>
  </>
}

export function FruitCards({record}: {record: FruitRecord}) {
  const a=record.assessment||{}, intel=record.fruit_intelligence||{}, h=intel.harvest_time||{}
  if(record.error)return <p className="alert">{record.error}</p>
  if (record.subject_status && ['no_identifiable_oil_palm_fruit', 'insufficient_evidence', 'insufficient_image_quality'].includes(record.subject_status)) {
    const unrelated = record.subject_status === 'no_identifiable_oil_palm_fruit'
    return <p className="notice">{isTelugu()
      ? (unrelated ? 'చిత్రంలో ఆయిల్ పామ్ పండ్లు గుర్తించలేకపోయాం.' : 'పండ్ల గెల స్పష్టంగా కనిపించే ఫోటో తీసి మళ్లీ ప్రయత్నించండి.')
      : (unrelated ? 'No identifiable oil palm fruit in this image.' : 'A clearer view of the fruit bunch is needed. Take another photo in even light.')}</p>
  }
  const detached=record.validated_harvest_status==='already_harvested'
  const uncertain=!detached&&record.validated_harvest_status!=='attached_to_tree'
  const noTiming=detached||h.status==='not_applicable'
  const horizon=noTiming?t('Not applicable'):h.estimated_days_min!=null
    ? `${h.estimated_days_min}–${h.estimated_days_max??h.estimated_days_min} ${isTelugu()?'రోజులు':'days'}${h.conditional_on_attachment?(isTelugu()?' (చెట్టుకు ఉంటే)':' (conditional on attachment)'):''}`
    : h.broad_horizon? h.broad_horizon+(h.conditional_on_attachment?(isTelugu()?' (చెట్టుకు ఉంటే)':' (conditional on attachment)'):''):t('Insufficient evidence to estimate')
  const stage=record.validated_maturity?.split(' ')[0]
  const conflict=a.maturity_stage&&record.verification?.maturity_stage&&
    !['unknown','not_applicable'].includes(a.maturity_stage)&&
    !['unknown','not_applicable',a.maturity_stage].includes(record.verification.maturity_stage)
  const check=conflict?t('The two assessments disagree on maturity. Inspect the same bunch in even light before grading.')
    :intel.fruit_condition==='Needs Attention'?t('Inspect the affected fruitlets for tissue loss or decay before grading.')
    :stage==='ripe'||stage==='overripe'?t('Look for fresh, naturally detached fruitlets from this bunch and compare with local harvest criteria before cutting.')
    :stage==='unripe'||stage==='underripe'?t('Compare the same fruitlets in even light at the next field round for changes in colour and natural shedding.')
    :t('Check fruitlet colour, fullness and loose fruitlets in even light before grading.')
  const observedAction=a.recommended_harvest_action==='unknown'?a.recommendations?.[0]:a.recommended_harvest_action
  const harvestAction=record.validated_harvest_status==='already_harvested'
    ?t('Inspect fruit condition before handling or storage.')
    :record.validated_harvest_status!=='attached_to_tree'
      ?t('Confirm the stalk junction or cut end first. If still attached, ')+check.charAt(0).toLowerCase()+check.slice(1)
      :record.harvest_disposition==='requires_inspection'
        ?check
        :observedAction
  const fruit = [['Identification',a.fruit_identification],...(intel.fruit_condition&&intel.fruit_condition!=='Unknown'?[['Condition',intel.fruit_condition]]:[]),
    ['Development',a.development_stage==='unknown'&&a.subject_type==='fruit_bunch'&&a.fruit_visibility==='adequate'?t('Fruit bunch visible'):a.development_stage],
    ...(a.fruit_colour&&a.fruit_colour!=='unknown'?[['Fruit colour',a.fruit_colour]]:[]),
    ...(a.fruit_surface_condition&&a.fruit_surface_condition!=='unknown'?[['Surface',a.fruit_surface_condition]]:[]),
    ['Maturity',conflict?t('Assessments disagree - field check needed'):record.validated_maturity],['Visible health',a.visible_fruit_health],['Severity',a.severity],
    ['Disease symptoms',a.disease_symptoms],...(a.suspected_disease&&a.suspected_disease!=='unknown'?[['Possible disease (unconfirmed)',a.suspected_disease]]:[]),['Pest damage',a.pest_damage],
    ['Physical damage',a.physical_damage],['Fruitlet detachment',record.validated_detachment],['Ripening pattern',a.ripening_condition==='unknown'?t('Pattern not established from available views'):a.ripening_condition],['Kernel health',record.validated_kernel_health&&record.validated_kernel_health!=='unknown'?record.validated_kernel_health:a.internal_seed_visibility==='exposed'?t('Exposed, but inconclusive'):t('Cannot assess without a clear view of the kernel')]]
  const harvest = [['Harvest status',uncertain?t('Attachment unconfirmed'):record.validated_harvest_status],
    ['Readiness',noTiming?t('Not applicable'):record.harvest_disposition],['Time to harvest',horizon],
    ...(!noTiming&&h.suggested_harvest_date?[['Suggested date',prettyDate(h.suggested_harvest_date)]]:[]),
    ...(!noTiming&&h.harvest_window_start&&h.harvest_window_end?[['Suggested window',prettyDate(h.harvest_window_start)+' to '+prettyDate(h.harvest_window_end)]]:[]),
    ...(!noTiming&&h.recommended_reinspection_date?[['Check again (not a harvest date)',prettyDate(h.recommended_reinspection_date)]]:[]),
    ]
  const limitation=a.maturity_assessment_limitations?.[0]||(record.flags?.some(f=>f.includes('Maturity needs evidence beyond colour'))?t('Colour suggests a stage, but the report lacks supporting evidence from fruit structure, texture or natural shedding.'):undefined)
  const reason=uncertain?t('The image does not confirm whether the bunch is still on the palm.'):a.harvest_readiness_limitations?.[0]||h.harvest_estimation_limitations?.[0]
  const facts=(fields: (string|undefined)[][])=><dl className="facts">{fields.map(([key,val])=><div key={key}><dt>{t(key||"")}</dt><dd>{label(val)}</dd></div>)}</dl>
  const review=intel.attention_required||record.requires_review||conflict
  const primary=['Maturity','Visible health','Disease symptoms','Pest damage','Physical damage','Severity']
  const action=detached?harvestAction:a.subject_type==='flower'||a.fruit_identification&&a.fruit_identification!=='oil palm'
    ?t('Use a clear photo of an oil palm fruit bunch.'):uncertain?harvestAction:check
  return <>
    <section className={'field-guide'+(review?' inspect':'')}>
      {review?<TriangleAlert size={23}/>:<ClipboardCheck size={23}/>}
      <div><h3>{t('What to do now')}</h3>
        {review&&<strong>{t("Expert review is required for this result.")}</strong>}
        <p>{action||t('Confirm local grading criteria during field inspection.')}</p>
      </div>
    </section>
    <div className="dashboard-grid results-grid">
      <Panel title={t('Fruit Details')}>{facts(fruit.filter(([key])=>primary.includes(key||'')))}
        <details><summary>{t('More fruit details')}</summary>{facts(fruit.filter(([key])=>!primary.includes(key||'')))}
          {a.detailed_observations?.[0]&&<p><strong>{t('Visible evidence')}</strong> {a.detailed_observations[0]}</p>}
        </details>
      </Panel>
      <Panel title={t('Harvest Details')}>{facts(harvest)}
        {!noTiming&&reason&&<p className="muted">{reason}</p>}
        {limitation&&<p className="muted">{limitation}</p>}
      </Panel>
    </div>
    {record.validated_cavity_summary&&<p className="muted">{record.validated_cavity_summary}</p>}
    <details><summary>{t("Observations, evidence and recommendations")}</summary><ul>{[...(a.detailed_observations||[]),...(observedAction&&observedAction!=='unknown'&&observedAction!==a.recommendations?.[0]?[observedAction]:[]),...(a.recommendations||[]),...(record.flags||[])].map((line,i)=><li key={i}>{line}</li>)}</ul></details>
  </>
}
const treeSpecies: Record<string, string> = {
  oil_palm:'Oil palm', coconut:'Coconut', other_palm:'Other palm', banana:'Banana',
  mango:'Mango', other:'Other tree', uncertain:'Uncertain species',
}

type TreeProviderOption = {name:TreeProvider; error:string|null}

function useTreeProvider(enabled:boolean) {
  const {data,error}=useData<{default:TreeProvider|null; providers:TreeProviderOption[]}>(enabled?'/tree-count/providers':'')
  const [choice,setChoice]=useState<TreeProvider>()
  const options=data?.providers??[]
  const selected=options.find(option=>option.name===choice)||
    options.find(option=>option.name===data?.default&&!option.error)||
    options.find(option=>!option.error)||options[0]
  return {options,selected,setChoice,error,loading:!data&&!error}
}

function TreeProviderSelect({selection,disabled}: {selection:ReturnType<typeof useTreeProvider>;disabled:boolean}) {
  const {options,selected,setChoice,error,loading}=selection
  if (loading) return <p className="muted" role="status">{t('Loading tree counting options…')}</p>
  if (error||!selected) return <p className="alert" role="status">{error||t('Tree counting is disabled on this server.')}</p>
  return <>
    <label className="tree-provider-select">{t('Tree counting provider')}
      <select disabled={disabled||options.length===1} value={selected.name} onChange={e=>setChoice(e.target.value as TreeProvider)}>
        {options.map(option=><option key={option.name} value={option.name}>
          {t(treeProviderNames[option.name])}{option.error?' · '+t('Unavailable'):''}
        </option>)}
      </select>
    </label>
    {selected.error?<p className="alert" role="status">{t(selected.error)}</p>:
      selected.name==='local'&&<p className="muted tree-provider-help">{t('Counts palm crowns and identifies oil palm and coconut where possible.')}</p>}
  </>
}

function AnnotatedPreview({path}: {path: string}) {
  const [url,setUrl]=useState('')
  const [failed,setFailed]=useState(false)
  useEffect(()=>{
    const controller=new AbortController()
    let object=''
    api.get(path,{responseType:'blob',signal:controller.signal,timeout:readTimeout}).then(({data})=>{
      if(!controller.signal.aborted){object=URL.createObjectURL(data);setUrl(object)}
    }).catch(()=>{if(!controller.signal.aborted)setFailed(true)})
    return ()=>{controller.abort();if(object)URL.revokeObjectURL(object)}
  },[path])
  if(!url)return <p role="status">{failed?t('Annotated image could not be loaded. Close and reopen to retry.'):t('Loading annotation…')}</p>
  return <a href={url} target="_blank" rel="noreferrer">
    <img className="thumb" src={url} alt={t("Annotated tree count")}/>{t("Open full-size annotation")}
  </a>
}

function TreeFinding({record,provider}: {record: Result['record'];provider?:TreeProvider}) {
  const [showAnnotation,setShowAnnotation]=useState(false)
  const annotation=record?.annotated_image_url
  const counts=Object.entries(record?.tree_counts_by_type||{}).sort((a,b)=>b[1]-a[1])
  const proposals=record?.review_proposals||[]
  const disagreements=provider==='local'?record?.trees?.filter(tree=>tree.review_reason==='species_disagreement')||[]:[]
  return <div className="tree-result species-summary">
    <strong>{record?.total_tree_count??'—'}</strong>
    <span>{t(record?.is_mock?'Palm trees · simulated result':provider==='local'?'Total palm crowns':'Total trees and banana plants')}</span>
    {counts.length>0&&<dl className="facts">{counts.map(([species,count])=>
      <div key={species}><dt>{t(treeSpecies[species]||label(species))}</dt><dd><meter min={0} max={Math.max(1,record?.total_tree_count||0,count)} value={count}/> {count}</dd></div>)}</dl>}
    {record?.partial_tree_count!=null&&<span>{t("Partially visible in total ·")} {record.partial_tree_count}</span>}
    {record?.uncertain_detection_count!=null&&<span>{t("Doubtful detections excluded from total ·")} {record.uncertain_detection_count}</span>}
    {annotation?.startsWith('/api/v1/')?
      <details onToggle={event=>setShowAnnotation(event.currentTarget.open)}>
        <summary>{t("Annotated view")}</summary>
        {provider==='local'&&showAnnotation&&<>
          <ul className="palm-annotation-legend" aria-label={t('Annotation colors')}>
            <li><span style={{background:'#f8523e'}}/>{t('Oil palm')}</li>
            <li><span style={{background:'#ffd731'}}/>{t('Coconut')}</li>
            <li><span style={{background:'#ded8de'}}/>{t('Uncertain species')}</li>
            {proposals.length>0&&<li><span style={{background:'#da9fec'}}/>{t('Needs review · excluded from count')}</li>}
          </ul>
          {proposals.length>0&&<p className="muted">{t('Check these possible crowns before counting them:')} {proposals.map(p=>p.marker_id).sort((a,b)=>a-b).join(', ')}.</p>}
          {disagreements.length>0&&<p className="muted">{t('Species checks disagreed at markers:')} {disagreements.map(p=>p.marker_id).sort((a,b)=>a-b).join(', ')}.</p>}
        </>}
        {showAnnotation&&<AnnotatedPreview path={annotation.slice('/api/v1'.length)}/>}
      </details>:annotation&&<p><a href={annotation}>{t("Open annotated view")}</a></p>}
  </div>
}

const demoResult=(result:Result)=>result.source==='mock'||result.record?.is_mock===true
const liveResult=(result:Result)=>!demoResult(result)&&result.source!=='seeded'
const resultGroup=(result:Result)=>result.image_ids.length?[...result.image_ids].sort().join(','):result._id

function currentResults(results:Result[]) {
  const groups=new Map<string,Result>()
  for(const result of results) {
    if(!liveResult(result))continue
    const key=resultGroup(result)
    if(!groups.has(key))groups.set(key,result)
  }
  return [...groups.values()]
}

function ResultCard({r,images,id}: {r:Result; images:ImageRecord[]; id:string}) {
  const [requestDetail,setRequestDetail]=useState<{name:string;request:NonNullable<FruitRecord['requests']>[number]}>()
  return <section className="finding">
    <div className="row-between"><h2>{r.kind==='tree'?t('Top View Result'):t('Fruit health summary')}</h2><Badge value={demoResult(r)?t('Demo result'):r.source==='seeded'?t('Demo record'):r.analysis_status}/></div>
    {r.kind==='tree'&&(r.tree_provider||r.record?.model_version)&&<p className="result-filename">
      {r.tree_provider&&t(treeProviderNames[r.tree_provider])}{r.tree_provider&&r.record?.model_version&&' · '}{r.record?.serving_models?.join(', ')||r.record?.model_version}
    </p>}
    {r.kind==='fruit'&&r.record?.filename&&<p className="result-filename">{r.record.filename}{r.record.serving_model&&<> · {r.record.serving_model}</>}</p>}
    {r.error&&<p className="alert">{r.analysis_status==='partial'&&<>{t('Provisional count. Species checks are incomplete.')} </>}{r.error}</p>}
    {r.kind==='tree'&&r.record?<TreeFinding record={r.record} provider={r.tree_provider}/>:
      !r.error&&r.record?<FruitHealthOverview record={r.record}/>:null}
    <div className="image-rail">{images.filter(i=>r.image_ids.includes(i._id)).map(i=><Thumb key={i._id} image={i} survey={id}/>)}</div>
    <details><summary>{r.kind==='fruit'?t('Gemini diagnostics and raw JSON'):t('Provider response')}</summary>
      {r.kind==='fruit'&&r.record&&<p>{r.record.seconds!=null&&<strong>{t("Analysis time including bunches")} {r.record.seconds.toFixed(1)} s. </strong>}{t("Requested")} {r.record.options?.model||'—'} · Serving {r.record.serving_model||'Unavailable'} · Prompt {r.record.prompt_version||'—'} · {r.record.customization_method||r.source} · {r.record.analysis_mode||'—'}</p>}
      {r.kind==='fruit'&&Boolean(r.record?.requests?.length)&&<div className="table-wrap"><table><thead><tr><th>{t("Request")}</th><th>{t("Response time")}</th><th>{t("Input tokens")}</th><th>{t("Output tokens")}</th><th>{t("Total tokens")}</th></tr></thead><tbody>
        {[r.record,...(r.record?.individual_bunches||[])].flatMap((entry,n)=>(entry?.requests||[]).map(q=>({...q,scope:n?t('Bunch ')+n:t('Original')}))).map((request,index)=>{
          const name=request.scope+' / '+(request.stage||index+1)
          const open=()=>setRequestDetail({name,request})
          return <RecordTableRow key={index} onOpen={open}><td><button type="button" className="text-button" onClick={open}>{name}{request.error?' ('+t('Failed')+')':''}</button></td>
            <td>{request.seconds==null?'—':request.seconds.toFixed(2)+' s'}</td><td>{request.input_tokens??'—'}</td><td>{request.output_tokens??'—'}</td><td>{request.total_tokens??'—'}</td></RecordTableRow>
        })}
      </tbody></table></div>}
      <p className="muted">{t("Result ID ·")} {r._id}</p><button className="button secondary" onClick={()=>fileExports(r,r._id+'.json')}>{t("Download JSON")}</button>
      <pre>{JSON.stringify(r.record||{},null,2)}</pre></details>
    {requestDetail&&<RecordDialog title={requestDetail.name} onClose={()=>setRequestDetail(undefined)}>
      <dl className="facts">
        <div><dt>{t('Status')}</dt><dd><Badge value={requestDetail.request.error?'failed':'completed'}/></dd></div>
        <div><dt>{t('Response time')}</dt><dd>{requestDetail.request.seconds==null?'—':requestDetail.request.seconds.toFixed(2)+' s'}</dd></div>
        <div><dt>{t('Input tokens')}</dt><dd>{requestDetail.request.input_tokens??'—'}</dd></div>
        <div><dt>{t('Output tokens')}</dt><dd>{requestDetail.request.output_tokens??'—'}</dd></div>
        <div><dt>{t('Total tokens')}</dt><dd>{requestDetail.request.total_tokens??'—'}</dd></div>
      </dl>
      {requestDetail.request.error&&<p className="alert">{requestDetail.request.error}</p>}
    </RecordDialog>}
  </section>
}

function AnalysisSection({kind, results, selected, archived, initialArchiveId, images, surveyId, editable, onSelect}: {
  kind: 'tree'|'fruit'; results: Result[]; selected?: Result; archived: Result[]; images: ImageRecord[];
  initialArchiveId?: string; surveyId: string; editable: boolean; onSelect: (id: string) => void;
}) {
  const tree=kind==='tree'
  const [archiveId,setArchiveId]=useState(initialArchiveId||'')
  const archive=archived.find(result=>result._id===archiveId)
  const uploadPath='/surveys/'+surveyId+'/upload'
  function displayName(result: Result) {
    const names=result.image_ids.map(id=>images.find(image=>image._id===id)?.name).filter(Boolean)
    const name=names.join(' + ')||result.record?.filename||t('Saved result')
    return result.tree_provider&&result.tree_provider!=='mock'?name+' · '+t(treeProviderNames[result.tree_provider]):name
  }
  return <section aria-label={tree?t('Tree count results'):t('Fruit and harvest results')} className="result-selection">
    {results.length>1&&<label>{tree?t('Choose a top-view image'):t('Choose a fruit result')}
      <select value={selected?._id||''} onChange={event=>onSelect(event.target.value)}>
        {results.map(result=><option key={result._id} value={result._id}>{displayName(result)} · {label(result.analysis_status)}</option>)}
      </select>
    </label>}
    {selected?<ResultCard key={selected._id} r={selected} images={images} id={surveyId}/>:<Panel title={tree?t('Tree count'):t('Fruit & Harvest')}>
      <Empty>{tree?t('No live tree scans yet.'):images.some(image=>image.view==='close')?t('No fruit analysis has run for these images.'):t('Upload a close-view fruit image to start analysis.')}</Empty>
      {editable&&<Link className="button secondary" to={uploadPath}>{t("Open image uploads")}</Link>}
    </Panel>}
    {editable&&selected&&['failed','partial'].includes(selected.analysis_status)&&<p className="result-action"><Link className="button secondary" to={uploadPath}>{tree?t('Retry from uploads'):t('Review Gemini settings and retry')}</Link></p>}
    {archived.length>0&&<details className="panel result-archive" open={initialArchiveId?true:undefined}
      onToggle={event=>{if(!event.currentTarget.open)setArchiveId('')}}>
      <summary>{tree?t('Previous attempts and demo results'):t('Previous fruit analysis attempts')} ({archived.length})</summary>
      <label>{tree?t('Saved tree result'):t('Saved fruit result')}
        <select value={archiveId} onChange={event=>setArchiveId(event.target.value)}><option value="">{t("Choose a saved result")}</option>
          {archived.map(result=><option key={result._id} value={result._id}>{displayName(result)} · {demoResult(result)?t('Demo'):result.source==='seeded'?t('Example'):label(result.analysis_status)} · {prettyDate(result.created_at)}</option>)}
        </select>
      </label>
      {archive&&<ResultCard key={archive._id} r={archive} images={images} id={surveyId}/>}
    </details>}
  </section>
}

function Findings({detail, canRun=false, reportControls}: {
  detail:SurveyDetail;canRun?:boolean;reportControls?:(view:'tree'|'fruit')=>React.ReactNode
}) {
  const {survey,results,job}=detail
  const treeEnabled=survey.analysis_mode!=='fruit', fruitEnabled=survey.analysis_mode!=='tree'
  const editable=canRun&&isEditable(survey.state)&&!job?.active
  const treeProvider=useTreeProvider(treeEnabled)
  const [params,setParams]=useSearchParams()
  const nav=useNavigate()
  const [busy,setBusy]=useState(false)
  const [error,setError]=useState('')
  const trees=results.filter(result=>result.kind==='tree')
  const fruit=results.filter(result=>result.kind==='fruit')
  const treeResults=currentResults(trees)
  const fruitResults=currentResults(fruit)
  const treeArchive=trees.filter(result=>!treeResults.includes(result))
  const fruitArchive=fruit.filter(result=>!fruitResults.includes(result))
  const topImages=survey.images.filter(image=>image.view==='top')
  const analyzedIds=new Set(treeResults.flatMap(result=>result.image_ids))
  const demoIds=new Set(treeArchive.filter(demoResult).flatMap(result=>result.image_ids))
  const demoImages=topImages.filter(image=>demoIds.has(image._id)&&!analyzedIds.has(image._id))
  const treeSelection=params.get('treeResult')||(params.get('view')==='tree'?params.get('result'):null)
  const fruitSelection=params.get('fruitResult')||(params.get('view')==='fruit'?params.get('result'):null)
  const treeView=survey.analysis_mode==='tree'||(survey.analysis_mode!=='fruit'&&
    (params.get('view')==='tree'||(params.get('view')!=='fruit'&&(topImages.length>0||trees.length>0))))
  const view=treeView?'tree':'fruit'
  const selectedTree=treeResults.find(result=>result._id===treeSelection)||treeResults[0]
  const selectedFruit=fruitResults.find(result=>result._id===fruitSelection)||fruitResults[0]
  const linkedTreeArchive=treeArchive.find(result=>result._id===treeSelection)?._id
  const linkedFruitArchive=fruitArchive.find(result=>result._id===fruitSelection)?._id
  const showTree=treeEnabled&&(topImages.length>0||trees.length>0)
  const showFruit=fruitEnabled&&(survey.images.some(image=>image.view==='close')||fruit.length>0)
  function select(kind: 'treeResult'|'fruitResult', id: string) {
    const updated=new URLSearchParams(params)
    updated.set(kind,id)
    updated.set('view',view)
    setParams(updated,{replace:true,preventScrollReset:true})
  }
  function changeView(next: 'tree'|'fruit') {
    const updated=new URLSearchParams(params)
    const previousSelection=updated.get('result')
    if (previousSelection&&updated.get('view')===view) {
      const key=treeView?'treeResult':'fruitResult'
      if (!updated.has(key)) updated.set(key,previousSelection)
    }
    updated.delete('result')
    updated.set('view',next)
    setParams(updated,{preventScrollReset:true})
  }
  async function runLive() {
    setBusy(true);setError('')
    try {
      await api.post('/tree-count/analyze',{survey_id:survey._id,image_ids:demoImages.slice(0,20).map(image=>image._id),
        provider:treeProvider.selected?.name})
      nav('/surveys/'+survey._id+'/progress')
    } catch(err) { setError(errorMessage(err)) }
    finally { setBusy(false) }
  }
  if(!showTree&&!showFruit)return <Panel title={t("Analysis Results")}>
    <Empty>{t(!treeEnabled?'Upload a close-view fruit image to start analysis.':!fruitEnabled?'Overhead images for tree counting.':'Upload a close-view fruit image or a top-view survey image to start analysis.')}</Empty>
    {editable&&<Link className="button secondary" to={'/surveys/'+survey._id+'/upload'}>{t("Open image uploads")}</Link>}
  </Panel>

  const liveTreeScans=treeResults.filter(result=>result.analysis_status==='completed').length
  return <div className="result-workspace">
    {treeEnabled&&fruitEnabled&&<div className="result-switch" role="group" aria-label={t("Analysis type")}>
      <button type="button" className="button secondary" aria-pressed={treeView} onClick={()=>changeView('tree')}><Sprout size={17}/>{t("Tree count")}</button>
      <button type="button" className="button secondary" aria-pressed={!treeView} onClick={()=>changeView('fruit')}><ShoppingBasket size={17}/>{t("Fruit health")}</button>
    </div>}
    {treeView&&<MetricCards items={[
      {icon:Camera,name:'Top-view images',value:topImages.length},
      {icon:ClipboardCheck,name:'Completed live scans',value:liveTreeScans,tone:'green'},
      {icon:TriangleAlert,name:'Failed scans',value:treeResults.filter(result=>result.analysis_status==='failed').length,tone:'amber'},
    ]}/>}
    {treeView&&demoImages.length>0&&<div className="result-notice">
      <p>{demoImages.length===1?t('This image has a saved demo count.'):t('These images have saved demo counts.')}</p>
      {editable&&treeProvider.selected?.name!=='mock'&&<>
        <TreeProviderSelect selection={treeProvider} disabled={busy}/>
        <button className="button" disabled={busy||!treeProvider.selected||!!treeProvider.selected.error}
          onClick={()=>void runLive()}>{busy?t('Starting…'):demoImages.length>20?t('Count first 20 demo images'):t('Run live count')}</button>
      </>}
      {treeProvider.selected?.name==='mock'&&<small>{t("This backend is in demo mode. Set TREE_COUNT_PROVIDER=gemini and restart it.")}</small>}
    </div>}
    {error&&<p className="alert" role="alert">{error}</p>}
    {treeView?<AnalysisSection key={'tree-analysis-'+(linkedTreeArchive||'')} kind="tree" results={treeResults} selected={selectedTree} archived={treeArchive} initialArchiveId={linkedTreeArchive}
      images={survey.images} surveyId={survey._id} editable={editable} onSelect={id=>select('treeResult',id)}/>:
      <AnalysisSection key={'fruit-analysis-'+(linkedFruitArchive||'')} kind="fruit" results={fruitResults} selected={selectedFruit} archived={fruitArchive} initialArchiveId={linkedFruitArchive}
        images={survey.images} surveyId={survey._id} editable={editable} onSelect={id=>select('fruitResult',id)}/>}
    <div key={survey._id+'-report-'+view} className="result-report-actions">{reportControls?.(view)}</div>
  </div>
}
function SurveyDetailsEditor({survey,close,saved}:{survey:Survey;close:()=>void;saved:(date:string)=>void}) {
  const [original]=useState(survey)
  const setupEditable=!original.images.length
  const sections=useData<Page<Section>>(setupEditable&&original.farm_id?'/farms/'+original.farm_id+'/sections?limit=100':'')
  const choices=sections.data?.items.filter(section=>section.status==='active')||[]
  return <EditDialog title="Edit Survey" onClose={close} onSave={async fields=>{
    const {data}=await api.patch<Survey>('/surveys/'+original._id,{
      expected_revision:original.revision,survey_date:fields.get('survey_date'),notes:fields.get('notes'),
      ...(fields.has('section_id')?{section_id:fields.get('section_id')||null}:{}),
      ...(fields.has('analysis_mode')?{analysis_mode:fields.get('analysis_mode')||null}:{}),
    })
    saved(data.survey_date)
  }}>
    <div className="filter-grid">
      <label>{t('Survey Date')}<input type="date" name="survey_date" required defaultValue={original.survey_date}/></label>
      {setupEditable&&<label>{t('Analysis module')}<select name="analysis_mode" defaultValue={original.analysis_mode||''}>
        <option value="">{t('All supported modules')}</option><option value="tree">{t('Tree counting')}</option>
        <option value="fruit">{t('Fruit health')}</option><option value="both">{t('Tree counting and fruit health')}</option>
      </select></label>}
      {setupEditable&&sections.data&&<label>{t('Section')}<select name="section_id" defaultValue={original.section_id||''}>
        <option value="">{t('Entire farm')}</option>
        {original.section_id&&!choices.some(section=>section._id===original.section_id)&&<option value={original.section_id}>{original.section}</option>}
        {choices.map(section=><option value={section._id} key={section._id}>{section.name}</option>)}
      </select></label>}
    </div>
    {setupEditable&&sections.error&&<Pending error={sections.error} retry={sections.reload}/>}
    <label>{t('Field observations')}<textarea name="notes" maxLength={3000} defaultValue={original.notes||''}/></label>
  </EditDialog>
}

function UploadStage({detail,reload,farmer=false}: {detail: SurveyDetail;reload:()=>void;farmer?:boolean}) {
  const s=detail.survey
  const confirm=useConfirm()
  const treeEnabled=s.analysis_mode!=='fruit', fruitEnabled=s.analysis_mode!=='tree'
  const {data: models,error:modelError}=useData<ModelCatalog>(fruitEnabled?'/fruit/models':'')
  const treeProvider=useTreeProvider(treeEnabled)
  const treeUnavailable=!treeProvider.selected||Boolean(treeProvider.selected.error)
  const treeGemini=treeProvider.selected?.name==='gemini'
  const {data: treeModels,error:treeModelError}=useData<ModelCatalog>(treeGemini&&!farmer?'/tree-count/models':'')
  const [date,setDate]=useState(s.survey_date)
  const [config,setConfig]=useState<Config>(initialConfig)
  const [treeConfig,setTreeConfig]=useState<TreeConfig>(initialTreeConfig)
  const [verifiedTreeModels,setVerifiedTreeModels]=useState<ModelCatalog>()
  const [treeAvailability,setTreeAvailability]=useState('')
  const [checkingTree,setCheckingTree]=useState(false)
  const treeCatalog=verifiedTreeModels||treeModels
  const treeChoices=treeCatalog?.models||[]
  const preferredTreeVerifier=treeChoices.find(model=>model.id===treeCatalog?.preferred_verification_model&&model.available!==false)
  const topPage=useLocalPage(s.images.filter(i=>i.view==='top'),s._id)
  const closePage=useLocalPage(s.images.filter(i=>i.view==='close'),s._id)
  const [selected,setSelected]=useState<string[]>([])
  const [progress,setProgress]=useState(0)
  const [busy,setBusy]=useState(false)
  const [notice,setNotice]=useState('')
  const [problem,setProblem]=useState('')
  const [confirmed,setConfirmed]=useState(false)
  const [showConfig,setShowConfig]=useState(false)
  const [availability,setAvailability]=useState('')
  const [verifiedModels,setVerifiedModels]=useState<ModelCatalog>()
  const catalog=verifiedModels||models
  const choices=catalog?.models||[]
  const [drag,setDrag]=useState('')
  const [parameters,setParameters]=useSearchParams()
  const [editingImage,setEditingImage]=useState<{image:ImageRecord;revision:number}>()
  const uploadController=useRef<AbortController|null>(null)
  const [uploading,setUploading]=useState(false)
  useEffect(()=>()=>uploadController.current?.abort(),[])
  const nav=useNavigate()
  const locked=!isEditable(s.state)||!!detail.job?.active
  function closeSurveyEditor() {
    const next=new URLSearchParams(parameters)
    next.delete('edit');setParameters(next,{replace:true})
  }

  const attempted = new Map<string, Result>()
  for (const row of detail.results) for (const key of row.image_ids) if(!attempted.has(key)) attempted.set(key,row)
  async function upload(files: FileList|null, view:'top'|'close') {
    if(!files?.length||locked||busy||uploadController.current)return
    const controller=new AbortController()
    uploadController.current=controller
    setUploading(true)
    const names=[]
    const fileList=Array.from(files)
    setBusy(true);setProgress(0);setNotice('');setProblem('')
    for (const [index,file] of fileList.entries()) {
      if(controller.signal.aborted)break
      try {
        const form=new FormData();form.append('image',file);form.append('view',view);if(date)form.append('captured_on',date)
        await api.post('/surveys/'+s._id+'/images',form,{signal:controller.signal,onUploadProgress:e=>setProgress((index+(e.progress??0))/fileList.length)})
      }catch(err){if(controller.signal.aborted)break;names.push(file.name+' · '+errorMessage(err))}
      setProgress((index+1)/fileList.length)
    }
    uploadController.current=null
    setUploading(false);setBusy(false);setProgress(0)
    if(names.length)setProblem(names.join(' / '))
    setNotice(t(controller.signal.aborted?'Upload stopped. Saved images are still listed.':names.length?'':'Images uploaded.'))
    reload()
  }
  async function remove(item: ImageRecord) {
    if(!await confirm(t('Remove ')+item.name+t(' from this survey?')))return
    try{await api.delete('/surveys/'+s._id+'/images/'+item._id);setSelected(v=>v.filter(x=>x!==item._id));reload()}
    catch(err){setNotice(errorMessage(err))}
  }
  function runInput(view:'top'|'close',retry?:string) {
    const available=s.images.filter(x=>x.view===view).map(x=>x._id)
    const chosen=selected.filter(id=>available.includes(id))
    const ids=retry?[retry]:chosen.length?chosen:available
    if(!ids.length||ids.length>20)throw new Error(t('Select between 1 and 20 images for one run.'))
    if(view==='close'&&!retry&&config.mode==='single'&&ids.length!==1)throw new Error(t('Select exactly one close-view image for single-image analysis.'))
    if(view==='close'&&!retry&&config.mode==='multiview'&&(!confirmed||chosen.length<2)){
      throw new Error(t('Select at least two photos of the same bunch and confirm the grouping.'))
    }
    const mode=retry?'single':config.mode
    const path=view==='top'?'/tree-count/analyze':mode==='single'?'/fruit/analyze':mode==='multiview'?'/fruit/analyze-multiview':'/fruit/analyze-batch'
    const selection={survey_id:s._id,image_ids:ids}
    const provider=treeProvider.selected?.name
    const treeOptions=provider==='gemini'?{...treeConfig,model:treeConfig.model||verifiedTreeModels?.default||undefined,
      verification_model:treeConfig.verify?treeConfig.verification_model||undefined:undefined}:{}
    return {path,payload:view==='top'?{...treeOptions,...selection,provider:provider==='mock'?undefined:provider,
      retry_result_id:retry?attempted.get(retry)?._id:undefined}:{...config,model:config.model||undefined,...selection,mode}}
  }
  async function start(view:'top'|'close'|'both', retry?:string) {
    setBusy(true);setNotice('');setProblem('')
    try {
      if(view==='both'){
        await api.post('/analysis/both',{tree:runInput('top').payload,fruit:runInput('close').payload})
      }else{
        const {path,payload}=runInput(view,retry)
        await api.post(path,payload)
      }
      nav('/surveys/'+s._id+'/progress')
    } catch(err) { setProblem(errorMessage(err));reload() } finally{setBusy(false)}
  }
  return <>
    <ol className="stepper" aria-label={t("Upload progress")}>
      <li className="complete"><span><Check size={14}/></span>{t("Farm selected")}</li>
      <li aria-current="step"><span>2</span>{t("Upload Images")}</li>
      <li><span>3</span>{t("Review & Submit")}</li>
    </ol>
    <div className="survey-upload">
    {locked&&<p className="callout">{detail.job?.active?t('Analysis is in progress.'):t('The survey is read-only in its current state.')} {detail.job?.active&&<Link to={'/surveys/'+s._id+'/progress'}>{t("View progress")}</Link>}</p>}
    {problem&&<p className="alert" role="alert">{problem}</p>}
    {(busy||notice)&&<div className="callout" role="status">{notice||t('Processing…')}{uploading&&<> <strong>{Math.round(progress*100)}%</strong><progress aria-label={t("Upload progress")} max={1} value={progress}/></>}</div>}
    {uploading&&<button type="button" className="button secondary" onClick={()=>uploadController.current?.abort()}>{t('Cancel upload')}</button>}
    <div className={treeEnabled&&fruitEnabled?'dashboard-grid':undefined}>{(['top','close'] as const).filter(view=>view==='top'?treeEnabled:fruitEnabled).map(view=>{
      const photos=s.images.filter(i=>i.view===view)
      const photoPage=view==='top'?topPage:closePage
      return <Panel key={view} title={view==='top'?t('Top View Images'):t('Close View Images')} sub={view==='top'?t('Overhead images for tree counting.'):t('Oil palm fruit photos for Gemini assessment.')}>
        <p className="photo-tip"><Camera size={18}/>{t(view==="top"?"Take a clear photo from above. Avoid overlapping areas.":"Show the whole bunch and its stalk in daylight.")}</p>
        {view==='top'&&<TreeProviderSelect selection={treeProvider} disabled={busy||locked}/>}
        <label className={'drop '+(drag===view?'drag': '')} onDragOver={e=>{e.preventDefault();setDrag(view)}} onDragLeave={()=>setDrag('')} onDrop={e=>{e.preventDefault();setDrag('');void upload(e.dataTransfer.files,view)}}>
          <CloudUpload size={28}/><strong>{t("Drop images here or browse")}</strong><span>{t("JPEG, PNG or WebP · 20 MB each")}</span><input aria-label={view==='top'?t('Upload top-view images'):t('Upload close-view images')} disabled={busy||locked} type="file" multiple accept="image/jpeg,image/png,image/webp" onChange={e=>{void upload(e.target.files,view);e.target.value=''}}/>
        </label>
        <div className="upload-list">{photoPage.items.map(item=><div className="upload-row" key={item._id}><Thumb survey={s._id} image={item}/><div><strong>{item.name}</strong><small>{prettyDate(item.captured_on)} · {Math.ceil(item.bytes/1024)} KB</small>
          <label className="check"><input type="checkbox" disabled={locked} checked={selected.includes(item._id)} onChange={e=>setSelected(v=>e.target.checked?[...v,item._id]:v.filter(x=>x!==item._id))}/> {t("Include in selection")}</label>
          {['failed','partial'].includes(attempted.get(item._id)?.analysis_status||'')&&<button className="text-button" disabled={busy||locked||(view==='top'&&treeUnavailable)} onClick={()=>void start(view,item._id)}>{t("Retry analysis")}</button>}
          {!locked&&!attempted.has(item._id)&&<button type="button" className="text-button" disabled={busy}
            aria-label={t('Edit Image Details')+' · '+item.name} onClick={()=>setEditingImage({image:item,revision:s.revision})}>{t('Edit Image Details')}</button>}</div>
          <button className="icon-button" aria-label={t('Remove ')+item.name} disabled={locked||busy||attempted.has(item._id)} onClick={()=>void remove(item)}><X size={17}/></button></div>)}</div>
        {photoPage.pager.total>10&&<Pager {...photoPage.pager}/>}
        <button className="button" disabled={busy||locked||!photos.length||(view==='top'&&treeUnavailable)} onClick={()=>void start(view)}>{view==='top'?t('Run tree count'):t('Analyze fruit images')}</button>
      </Panel>
    })}</div>
    <Panel title={t("Survey Details")}><div className="survey-details">
      <div><small>{t("Area")}</small><strong>{s.area_name}</strong></div>
      <div><small>{t("Section")}</small><strong>{s.section}</strong></div>
      <label>{t("Image capture date")}<input type="date" value={date} onChange={e=>setDate(e.target.value)}/></label>
      <div><small>{t("Notes")}</small><span>{s.notes||'—'}</span></div>
    </div>{!locked&&<button type="button" className="button secondary" disabled={busy} onClick={()=>{
      const next=new URLSearchParams(parameters);next.set('edit','survey');setParameters(next,{replace:true})
    }}>{t('Edit Survey')}</button>}</Panel>
    {!locked&&parameters.get('edit')==='survey'&&<SurveyDetailsEditor survey={s} close={closeSurveyEditor} saved={savedDate=>{
      setDate(current=>current===s.survey_date?savedDate:current);reload()
    }}/>}
    {editingImage&&<EditDialog key={editingImage.image._id} title={t('Edit Image Details')+' · '+editingImage.image.name}
      onClose={()=>setEditingImage(undefined)} onSave={async fields=>{
        await api.patch('/surveys/'+s._id+'/images/'+editingImage.image._id,{expected_revision:editingImage.revision,
          view:fields.get('view'),captured_on:fields.get('captured_on')||null})
        reload()
      }}><div className="filter-grid">
        <label>{t('Image Type')}<select name="view" defaultValue={editingImage.image.view}>
          {treeEnabled&&<option value="top">{t('Top view')}</option>}{fruitEnabled&&<option value="close">{t('Close view')}</option>}
        </select></label>
        <label>{t('Image capture date')}<input type="date" name="captured_on" defaultValue={editingImage.image.captured_on||''}/></label>
      </div></EditDialog>}
    <div className="actions upload-actions">
      {treeEnabled&&fruitEnabled&&<button className="button" disabled={busy||locked||treeUnavailable||!s.images.some(row=>row.view==='top')||!s.images.some(row=>row.view==='close')}
        onClick={()=>void start('both')}>{t('Analyze both modules')}</button>}
      {!farmer&&(treeGemini||fruitEnabled)&&<button className="button secondary" aria-expanded={showConfig} onClick={()=>setShowConfig(v=>!v)}>{showConfig?t('Hide'):t('Show')} {t("Gemini settings")}</button>}
      {detail.results.length>0&&<Link className="button" to={'/surveys/'+s._id+'/results'}>{t("Continue to results")}</Link>}</div>
    {treeGemini&&showConfig&&<Panel title={fruitEnabled?t('Tree counting')+' · '+t('Gemini settings'):t('Gemini settings')}>
      {treeUnavailable?<p className="callout">{t(treeProvider.selected?.error||'Tree counting is disabled on this server.')}</p>:
      <div className="form two">
        {treeModelError&&<p className="alert gemini-access-status">{treeModelError}</p>}
        <label>{t("Model")}<select value={treeConfig.model} onChange={e=>setTreeConfig(c=>({...c,model:e.target.value}))}>
          <option value="">{t('Automatic')} {treeCatalog?.default?' · '+treeCatalog.default:''}</option>
          {treeChoices.map(m=><option value={m.id} key={m.id} disabled={m.available===false}>{m.name}{m.available===false?' (unavailable)':''}</option>)}
        </select></label>
        <button type="button" className="button secondary gemini-access-button" disabled={checkingTree} onClick={async()=>{
          setCheckingTree(true);setTreeAvailability(t('Checking…'))
          try {
            const {data}=await api.get<ModelCatalog>('/tree-count/models?check=true',{timeout:readTimeout})
            setVerifiedTreeModels(data)
            const allowed=new Set(data.models.filter(model=>model.available).map(model=>model.id))
            setTreeConfig(c=>({...c,model:allowed.has(c.model)?c.model:'',verification_model:c.verification_model==='primary'||allowed.has(c.verification_model)?c.verification_model:''}))
            setTreeAvailability(data.default?allowed.size+t(' models listed for this project. Default: ')+data.default+'.':t('This project lists no supported tree-counting models.'))
          }catch(err){setTreeAvailability(errorMessage(err))}finally{setCheckingTree(false)}
        }}>{t('Check Gemini access')}</button>
        {treeAvailability&&<p className="muted gemini-access-status" role="status">{treeAvailability}</p>}
        <label>{t('Tree analysis depth')}<select value={treeConfig.scan_mode} onChange={e=>setTreeConfig(c=>({...c,scan_mode:e.target.value as TreeConfig['scan_mode']}))}>
          <option value="regional">{t('Accuracy-focused - regional and dense foliage scan')}</option>
          <option value="overview">{t('Balanced - faster whole-image scan')}</option>
        </select></label>
        <label>{t('Tree types')}<select value={treeConfig.palms_only?'palms':'all'} onChange={e=>setTreeConfig(c=>({...c,palms_only:e.target.value==='palms'}))}>
          <option value="all">{t('All tree types')}</option><option value="palms">{t('Palm trees only')}</option>
        </select></label>
        <label className="check"><input type="checkbox" checked={treeConfig.verify} onChange={e=>setTreeConfig(c=>({...c,verify:e.target.checked}))}/> {t('Independent verification')} {t('Selected risks')}</label>
        {treeConfig.verify&&<label>{t('Verification model')}<select value={treeConfig.verification_model} onChange={e=>setTreeConfig(c=>({...c,verification_model:e.target.value}))}>
          <option value="">{t('Automatic')}{preferredTreeVerifier?` · ${preferredTreeVerifier.name}`:''}</option>
          <option value="primary">{t('Use primary model')}</option>{treeChoices.map(m=><option key={m.id} value={m.id} disabled={m.available===false}>{m.name}</option>)}
        </select></label>}
      </div>}
    </Panel>}
    {fruitEnabled&&showConfig&&<Panel title={treeGemini?t('Fruit health')+' · '+t('Gemini settings'):t('Gemini settings')}><div className="form two">
      {modelError&&<p className="alert">{modelError}</p>}
      <label>{t("Model")}<select value={config.model} onChange={e=>setConfig(c=>({...c,model:e.target.value}))}>
        <option value="">{t('Automatic')} {catalog?.default?' · '+catalog.default:''}</option>
        {choices.map(m=><option value={m.id} key={m.id} disabled={m.available===false}>{m.name}{m.available===false?' (unavailable)':''}</option>)}
      </select></label>
      <button className="button secondary gemini-access-button" disabled={availability===t('Checking…')} onClick={async()=>{
        setAvailability(t('Checking…'))
        try {
          const {data}=await api.get<ModelCatalog>('/fruit/models?check=true',{timeout:readTimeout})
          setVerifiedModels(data)
          const allowed=new Set(data.models.filter(model=>model.available).map(model=>model.id))
          setConfig(config=>({...config,model:allowed.has(config.model)?config.model:'',verification_model:config.verification_model&&allowed.has(config.verification_model)?config.verification_model:undefined}))
          setAvailability(data.default?allowed.size+t(' models listed for this project. Default: ')+data.default+'.':t('This project lists no supported fruit-analysis models.'))
        } catch(err) { setAvailability(errorMessage(err)) }
      }}>{t("Check Gemini access")}</button>{availability&&<p className="muted gemini-access-status" role="status">{availability}</p>}
      <label>{t("Fruit analysis depth")}<select value={config.profile||'Standard'} onChange={e=>setConfig(c=>({...c,profile:e.target.value,thinking:e.target.value==='Standard'?'low':'high',verify:e.target.value!=='Standard'}))}>
        <option value="Accuracy-focused">{t("Accuracy-focused - detailed assessment")}</option><option value="Standard">{t("Balanced - faster, targeted checks")}</option><option value="Deep Analysis">{t("Deep - more reasoning, slower")}</option></select></label>
      <label>{t("Analysis mode")}<select value={config.mode} onChange={e=>{setConfirmed(false);setConfig(c=>({...c,mode:e.target.value}))}}>
        <option value="batch">{t("Independent images")}</option><option value="single">{t("Single image")}</option><option value="multiview">{t("Same bunch, multiple views")}</option></select></label>
      <label>{t("Customization")}<select value={config.customization} onChange={e=>setConfig(c=>({...c,customization:e.target.value}))}>{['Standard Gemini','Research-Enhanced Gemini','Few-Shot Gemini'].map(m=><option key={m} value={m}>{t(m)}</option>)}</select></label>
      <label>{t("Crop inspection")}<select value={config.crop_mode} onChange={e=>setConfig(c=>({...c,crop_mode:e.target.value,roi:[20,20,80,80],isolate_roi:false}))}>{['Off','Selected region','Overlapping regions'].map(m=><option key={m} value={m}>{t(m)}</option>)}</select></label>
      {config.crop_mode==='Selected region'&&['Left %','Top %','Right %','Bottom %'].map((title,i)=><label key={title}>{t(title)}<input type="number" min={0} max={100} value={config.roi?.[i]??0} onChange={e=>setConfig(c=>({...c,roi:(c.roi||[20,20,80,80]).map((val,n)=>n===i?Number(e.target.value):val)}))}/></label>)}
      {config.crop_mode==="Selected region"&&<label className="check"><input type="checkbox" checked={!!config.isolate_roi} onChange={e=>setConfig(c=>({...c,isolate_roi:e.target.checked}))}/> {t("Analyze only this bunch region")}</label>}
      <label className="check"><input type="checkbox" checked={config.verify} onChange={e=>setConfig(c=>({...c,verify:e.target.checked}))}/> {t("Independent verification")} {config.profile==='Deep Analysis'||config.verification_model?t('Every assessment'):t('Selected risks')}</label>
      {config.verify&&<label>{t("Verification model")}<select value={config.verification_model||''} onChange={e=>setConfig(c=>({...c,verification_model:e.target.value||undefined}))}><option value="">{t("Use primary model")}</option>{choices.map(m=><option value={m.id} key={m.id} disabled={m.available===false}>{m.name}</option>)}</select></label>}
      {config.mode==='multiview'&&<label className="check"><input type="checkbox" checked={confirmed} onChange={e=>setConfirmed(e.target.checked)}/> {t("Selected close views show the same bunch")}</label>}
    </div><details><summary>{t("Verified field timing inputs")}</summary><div className="form two timing-form">
      <label>{t("Duration anchor")}<select value={String(config.harvest_context?.duration_anchor||'')} onChange={e=>setConfig(c=>({...c,harvest_context:{...c.harvest_context,duration_anchor:e.target.value||null}}))}><option value="">{t("No verified timing rule")}</option><option value="flowering">{t("Flowering")}</option><option value="pollination">{t("Pollination")}</option></select></label>
      {(['flowering_date','pollination_date','field_reinspection_date'] as const).map(key=><label key={key}>{label(key)}<input type="date" onChange={e=>setConfig(c=>({...c,harvest_context:{...c.harvest_context,[key]:e.target.value||null}}))}/></label>)}
      {(['duration_min_days','duration_max_days'] as const).map(key=><label key={key}>{label(key)}<input type="number" min={0} onChange={e=>setConfig(c=>({...c,harvest_context:{...c.harvest_context,[key]:e.target.value===''?null:Number(e.target.value)}}))}/></label>)}
      <label>{t("Expert source")}<input onChange={e=>setConfig(c=>({...c,harvest_context:{...c.harvest_context,expert_source:e.target.value||null}}))}/></label>
      <label className="check"><input type="checkbox" onChange={e=>setConfig(c=>({...c,harvest_context:{...c.harvest_context,expert_confirmed:e.target.checked}}))}/> {t("Expert confirmed the timing rule")}</label>
    </div></details></Panel>}
    </div>
  </>
}
function ReviewStage({detail,user,decision,reload}: {detail:SurveyDetail;user:User;decision:boolean;reload:()=>void}) {
  const s=detail.survey, supervisor=user.role==='supervisor'
  const managerAssigned=!s.manager_id||s.manager_id===user._id
  const [actual,setActual]=useState(s.plan?.actual_date||'')
  const [quantity,setQuantity]=useState(s.plan?.quantity?.toString()||'')
  const [unit,setUnit]=useState(s.plan?.unit||'kg')
  const {data: areas}=useData<Area[]>('/areas')
  const [notes,setNotes]=useState(supervisor?s.review.notes||'':s.manager_notes||'')
  const [ids,setIds]=useState(s.review.candidate_ids||[])
  const [candidate,setCandidate]=useState<Candidate>()
  const candidatePage=useLocalPage(detail.candidates,s._id)
  const candidateResult=candidate&&detail.results.find(result=>result._id===candidate.result_id)
  const candidateRecord=candidate&&candidateResult?.record&&(candidateResult.record.individual_bunches?.length
    ?candidateResult.record.individual_bunches[Number(candidate.id.split(':').at(-1))]
    :candidateResult.record)
  const [date,setDate]=useState(s.plan?.approved_date||s.review.proposed_date||'')
  const [progress,setProgress]=useState(s.plan?.progress||'not_started')
  const [reschedule,setReschedule]=useState<{revision:number;date:string}>()
  const [busy,setBusy]=useState(false)
  const [msg,setMsg]=useState('')
  const [formError,setFormError]=useState('')
  const savedHarvest=s.reports?.harvest
  const harvestSaved=savedHarvest?.status==='saved'&&savedHarvest.proposed_date===date&&savedHarvest.notes===notes.trim()&&
    savedHarvest.candidate_ids?.length===ids.length&&savedHarvest.candidate_ids.every((id,i)=>id===ids[i])
  const confirm=useConfirm()
  async function send(action:string) {
    setFormError('');setMsg('')
    if(action==='submit'&&(!ids.length||!notes.trim()||!date)){
      setFormError(t('Select a verified bunch, add field observations and choose a proposed date.'));return
    }
    if(['manager_note','recheck','reject'].includes(action)&&!notes.trim()){
      setFormError(t('Add manager comments before continuing.'));return
    }
    if(action==='approve'&&!date){setFormError(t('Choose an approved harvest date.'));return}
    if(['approve','reject','recheck','submit'].includes(action)&&!await confirm(t('Confirm ')+label(action).toLowerCase()+t(' for this survey?')))return
    if(action==='progress'&&s.farm_id&&progress==='completed'&&(!actual||!Number.isFinite(+quantity)||+quantity<=0)){
      setFormError(t('Enter the actual harvest date, quantity and unit.'));return
    }
    setBusy(true);setMsg('')
    try {
      await api.post('/surveys/'+s._id+'/decision',{action,notes,candidate_ids:ids,proposed_date:date||null,approved_date:date||null,progress,completion:action==='progress'&&s.farm_id&&progress==='completed'?{actual_date:actual,quantity:+quantity,unit}:null})
      setMsg('Survey updated.');reload()
    }catch(err){setFormError(errorMessage(err))}finally{setBusy(false)}
  }
  const locked=supervisor
    ? Boolean(detail.job?.active)||s.supervisor_id!==user._id||!(s.state==='supervisor_review'||(isEditable(s.state)&&s.author_role!=='farmer'))
    : s.state!=='submitted'||!managerAssigned
  const suggested=detail.results.flatMap(r=>((r.record?.individual_bunches?.length?r.record.individual_bunches:r.record?[r.record]:[])))
    .map(r=>r.fruit_intelligence?.harvest_time).filter(t=>t?.harvest_window_start&&t.harvest_window_end)
  const notesPanel = <Panel title={supervisor?t('Supervisor Notes'):s.state==='approved'?t('Approved Harvest Plan'):decision?t('Decision Panel'):t('Manager Review')}>
        {s.state==='approved'&&!supervisor?<div className="form"><div className="actions"><p>{t("Approved date")} <strong>{prettyDate(s.plan?.approved_date)}</strong></p>
          {managerAssigned&&s.plan&&!s.plan.actual_date&&s.plan.progress!=='completed'&&<button type="button" className="button secondary" disabled={busy}
            onClick={()=>setReschedule({revision:s.revision,date:s.plan!.approved_date})}>{t('Reschedule Harvest')}</button>}</div>
          <label>{t("Execution status")}<select value={progress} disabled={!managerAssigned||!!s.plan?.actual_date} onChange={e=>setProgress(e.target.value)}><option value="not_started">{t("Not started")}</option><option value="in_progress">{t("In progress")}</option><option value="completed">{t("Completed")}</option></select></label>{s.farm_id&&progress==='completed'&&<div className="filter-grid">
          <label>{t('Actual Harvest Date')}<input type="date" value={actual} disabled={!!s.plan?.actual_date||!managerAssigned} onChange={e=>setActual(e.target.value)}/></label>
          <label>{t('Harvest Quantity')}<input type="number" min="0.001" step="any" value={quantity} disabled={!!s.plan?.actual_date||!managerAssigned} onChange={e=>setQuantity(e.target.value)}/></label>
          <label>{t('Unit')}<select value={unit} disabled={!!s.plan?.actual_date||!managerAssigned} onChange={e=>setUnit(e.target.value)}><option value="kg">{t('kg')}</option><option value="tonnes">{t('tonnes')}</option></select></label>
        </div>}<button className="button" disabled={busy||!managerAssigned||!!s.plan?.actual_date} onClick={()=>void send('progress')}>{t("Save progress")}</button></div>:
        <div className="form">
          <label>{supervisor?t('Field observations'):t('Manager comments')}<textarea value={notes} onChange={e=>setNotes(e.target.value)} rows={5} maxLength={3000} disabled={locked}/></label>
          {(supervisor||decision)&&<label>{supervisor?t('Proposed harvest date'):t('Approved harvest date')}<input type="date" value={date} onChange={e=>setDate(e.target.value)} disabled={locked}/></label>}
          {supervisor?<div className="actions"><button className="button secondary" disabled={locked||busy||(Boolean(s.analysis_mode)&&(!ids.length||!notes.trim()||!date))}
            onClick={()=>void send('save_review')}>{t(s.farm_id?'Save harvest report':'Save draft')}</button>
            <button className="button" disabled={locked||busy||(Boolean(s.analysis_mode)&&!harvestSaved)} onClick={()=>void send('submit')}>{t("Send to manager")}</button>
            {savedHarvest&&<Link to={reportPath(s._id,'harvest')}>{t('Open saved report')}</Link>}
            {s.state==='supervisor_review'&&<button type="button" className="button secondary" disabled={locked||busy} onClick={()=>void send('return_evidence')}>{t('Request New Evidence')}</button>}</div>
            :<div className={decision?'decision-actions':'actions'}>
              {decision&&<button className="button approve-button" disabled={locked||busy} onClick={()=>void send('approve')}>{t("Approve harvest")}</button>}
              <button className="button" disabled={locked||busy} onClick={()=>void send('recheck')}>{t("Ask for recheck")}</button>
              {decision&&<button className="button danger-button" disabled={locked||busy} onClick={()=>void send('reject')}>{t("Reject request")}</button>}
              <button className="button secondary" disabled={locked||busy} onClick={()=>void send('manager_note')}>{t("Save note")}</button></div>}
        </div>}
        {supervisor&&s.images.length>0&&<><h3>{t("Attached Photos (")}{s.images.length})</h3><div className="image-rail">{s.images.map(image=><Thumb key={image._id} image={image} survey={s._id}/>)}</div></>}
        {formError&&<p className="alert" role="alert">{formError}</p>}
        {msg&&<p className="callout" role="status">{msg}</p>}
      </Panel>
  return <>
    <div className={'dashboard-grid'+(!supervisor&&!decision?' plan-grid':'')}>
      {!supervisor&&!decision&&<Panel title={t("Area View")}><SectionMap area={areas?.find(a=>a._id===s.area_id)} section={s.section}/><small>{t("Schematic section layout")}</small></Panel>}
      <div><Panel title={supervisor?t('Review Summary'):decision?t('Request Details'):t('Supervisor Findings')}>
        {!supervisor&&decision&&<dl className="facts"><div><dt>{t("Request ID")}</dt><dd>{s._id}</dd></div><div><dt>{t("Area")}</dt><dd>{s.area_name} · {s.section}</dd></div><div><dt>{t("Requested by")}</dt><dd>{s.supervisor_name}</dd></div></dl>}
        {s.field_observations&&<p className="callout">{t('Farmer observations')} · {s.field_observations}</p>}
        {detail.candidates.length>0?<div className="table-wrap workflow-table"><table><thead><tr><th>{t("Fruit bunch")}</th><th>{t("Maturity")}</th><th>{t("Status")}</th></tr></thead><tbody>
          {candidatePage.items.map(c=><RecordTableRow key={c.id} onOpen={()=>setCandidate(c)}><td><div className="check">
            <input type="checkbox" aria-label={c.label} checked={ids.includes(c.id)} disabled={!supervisor||locked} onChange={e=>setIds(v=>e.target.checked?[...v,c.id]:v.filter(x=>x!==c.id))}/>
            <button type="button" className="text-button" onClick={()=>setCandidate(c)}>{c.label}{c.source==='seeded'&&<small>{t("Demo")}</small>}</button>
          </div></td><td>{label(c.maturity)}</td><td><Badge value={c.readiness}/></td></RecordTableRow>)}
        </tbody></table></div>:<Empty>{t("No fruit candidates with image analysis are available.")}</Empty>}
        {candidatePage.pager.total>10&&<Pager {...candidatePage.pager}/>}
        {!supervisor&&<dl className="facts"><div><dt>{t("Supervisor observations")}</dt><dd>{s.review.notes||'—'}</dd></div><div><dt>{t("Proposed date")}</dt><dd>{prettyDate(s.review.proposed_date)}</dd></div>
        <div><dt>{t("AI suggested windows")}</dt><dd>{suggested.length?suggested.map(t=>prettyDate(t?.harvest_window_start)+' – '+prettyDate(t?.harvest_window_end)).join(' · '):t('Insufficient evidence to estimate')}</dd></div></dl>}
      </Panel>{!supervisor&&!decision&&notesPanel}</div>
      {(supervisor||decision)&&notesPanel}
    </div>
    {detail.results.length>0&&<details className="panel review-evidence"><summary>{t("Survey images and analysis evidence")}</summary><Findings detail={detail}/></details>}
    {reschedule&&<EditDialog title="Reschedule Harvest" onClose={()=>setReschedule(undefined)} onSave={async fields=>{
      await api.patch('/surveys/'+s._id+'/harvest-plan',{approved_date:fields.get('approved_date'),reason:fields.get('reason'),expected_revision:reschedule.revision})
      setMsg('Harvest plan updated.');reload()
    }}>
      <label>{t('New harvest date')}<input type="date" name="approved_date" required min={today()} defaultValue={reschedule.date<today()?undefined:reschedule.date}/></label>
      <label>{t('Reason for rescheduling')}<textarea name="reason" required rows={4} maxLength={1000}/></label>
    </EditDialog>}
    {candidate&&<RecordDialog title={candidate.label} onClose={()=>setCandidate(undefined)}>
      {candidateRecord?<FruitCards record={candidateRecord}/>:<Badge value={candidate.readiness}/>}
      {candidateResult&&<div className="image-rail">{s.images.filter(image=>candidateResult.image_ids.includes(image._id))
        .map(image=><Thumb key={image._id} survey={s._id} image={image}/>)}</div>}
    </RecordDialog>}
  </>
}
function useSurveyDetail(path: string, step: string) {
  const cache = useRef<{key: string; detail: SurveyDetail} | null>(null)
  const watch = step==='progress'||step==='upload'||step==='results'
  const key = path+'/'+step
  const fetchDetail = useCallback(async (_key: string, signal: AbortSignal) => {
    const previous = cache.current?.key===key ? cache.current.detail : undefined
    const options = {signal,timeout:readTimeout}
    let detail: SurveyDetail | undefined
    if (step==='results' && previous && !previous.job?.active) return previous
    if (watch && previous?.job?.active) {
      try {
        const job = (await api.get<Job>('/jobs/'+previous.job._id,options)).data
        if (job.active && (step!=='results'||job.done===previous.job.done)) detail={...previous,job}
      } catch(err) {
        if (!isAxiosError(err)||err.response?.status!==404) throw err
      }
    }
    detail ??= (await api.get<SurveyDetail>(path,options)).data
    if (!signal.aborted) cache.current={key,detail}
    return detail
  },[key,path,watch,step])
  const state=useData(key,watch?1800:0,fetchDetail)
  return {...state,reload:()=>{cache.current=null;state.reload()}}
}

const treeStageLabels: Record<string,string> = {
  'local palm detection':'Running the local palm model',
  'image preprocessing':'Image preprocessing',
  'crown detection':'Crown detection',
  'species classification':'Species classification',
  'waiting for Gemini rate limit':'Waiting for Gemini before retrying',
  'ambiguous species verification':'Selective verification',
  'preparing results':'Preparing results',
}

const treeStageProgress: Record<string,number> = {
  'local palm detection':.20,
  'image preprocessing':.10,
  'image analysis':.20,
  'crown detection':.20,
  'species classification':.50,
  'ambiguous species verification':.80,
  'preparing results':.95,
}

function FarmerReview({detail,reload}:{detail:SurveyDetail;reload:()=>void}) {
  const s=detail.survey
  const [notes,setNotes]=useState(s.field_observations||s.notes||'')
  const [error,setError]=useState(''),[busy,setBusy]=useState(false)
  return <Panel title="Submit for Supervisor Verification">
    {s.supervisor_notes&&<p className="callout">{s.supervisor_notes}</p>}
    {s.manager_notes&&<p className="callout">{s.manager_notes}</p>}
    <form className="form" onSubmit={e=>{
      e.preventDefault();setBusy(true);setError('')
      void api.post('/surveys/'+s._id+'/decision',{action:'submit_evidence',notes}).then(reload)
        .catch(err=>setError(errorMessage(err))).finally(()=>setBusy(false))
    }}>
      <label>{t('Field observations')}<textarea value={notes} onChange={e=>setNotes(e.target.value)} maxLength={3000} required disabled={!isEditable(s.state)}/></label>
      <button className="button" disabled={!isEditable(s.state)||!s.images.length||Boolean(detail.job?.active)||busy}>{t('Submit for Supervisor Verification')}</button>
      {error&&<p className="alert" role="alert">{error}</p>}
    </form>{s.plan&&<p>{t('Approved Harvest Date')} · {prettyDate(s.plan.approved_date)} · <Badge value={s.plan.progress}/></p>}
  </Panel>
}

function ReturnFarmerEvidence({detail,user,reload}:{detail:SurveyDetail;user:User;reload:()=>void}) {
  const [notes,setNotes]=useState('')
  const [busy,setBusy]=useState(false)
  const [error,setError]=useState('')
  if(detail.survey.supervisor_id!==user._id)return null
  return <Panel title="Request New Evidence">
    {detail.survey.field_observations&&<p>{detail.survey.field_observations}</p>}
    <form className="form" onSubmit={e=>{
      e.preventDefault();setBusy(true);setError('')
      void api.post('/surveys/'+detail.survey._id+'/decision',{action:'return_evidence',notes})
        .then(reload).catch(err=>setError(errorMessage(err))).finally(()=>setBusy(false))
    }}>
      <label>{t('Field observations')}<textarea required maxLength={3000} value={notes} onChange={e=>setNotes(e.target.value)}/></label>
      <button className="button secondary" disabled={busy||!notes.trim()}>{t('Request New Evidence')}</button>
    </form>
    {error&&<p className="alert" role="alert">{error}</p>}
  </Panel>
}

function CancelAnalysis({job,user,reload}:{job:Job;user:User;reload:()=>void}) {
  const confirm=useConfirm()
  const [pending,setPending]=useState(false)
  const [sent,setSent]=useState(false)
  const [error,setError]=useState('')
  if(!job.active||(job.requested_by&&job.requested_by!==user._id))return null
  async function cancel() {
    if(!await confirm(t('Cancel this analysis? Completed results and uploaded images will be kept.')))return
    setPending(true);setError('')
    try {
      await api.post('/jobs/'+job._id+'/cancel')
      setSent(true);reload()
    } catch(err){setError(errorMessage(err))}finally{setPending(false)}
  }
  return <>
    {job.cancel_requested||sent?<p role="status">{t('Stopping analysis. A request already in progress may take a moment to finish.')}</p>:
      <button type="button" className="button secondary" disabled={pending} onClick={()=>void cancel()}>{t('Cancel analysis')}</button>}
    {error&&<p className="alert" role="alert">{error}</p>}
  </>
}

export function SurveyPage({user}: {user:User}) {
  const {id,step}=useParams()
  const [params]=useSearchParams()
  const path='/surveys/'+id
  const current=step||'results'
  const supervisor=user.role==='supervisor'
  const {data,error,reload}=useSurveyDetail(path,current)
  const farmer=user.role==='farmer'
  const historyPage=useLocalPage(data?.survey.history||[],id||'')
  const destination=farmer?'/my-surveys':supervisor?'/history':'/reviews'
  if(!data||data.survey._id!==id)return <>
    <Header title={t("Survey")}/>
    <Panel title={t("Survey record")}><Pending error={error==='Not Found'?t('This survey could not be found.'):error} retry={reload}/>
      <Link className="table-link" to={destination}><ArrowLeft size={16}/> {t("Back to surveys")}</Link></Panel>
  </>
  const {survey:s,job}=data
  const assignedAuthor=farmer?s.created_by===user._id:supervisor&&s.supervisor_id===user._id&&s.author_role!=='farmer'
  const capture=assignedAuthor&&Boolean(s.farmer_id&&s.farm_id)
  if(!(capture?['upload','progress','results','review','report']:farmer?['results','report']:supervisor?['results','review','report']:['results','review','decision','report']).includes(current))return <Navigate to={path+'/results'} replace/>
  const treeEnabled=s.analysis_mode!=='fruit', fruitEnabled=s.analysis_mode!=='tree'
  const supervisorReview=supervisor&&current==='review'&&Boolean(s.farm_id)
  const harvestReview=fruitEnabled&&params.get('task')==='harvest'
  const showReportSelection=supervisorReview&&!harvestReview
  if(!fruitEnabled&&(current==='decision'||current==='review'&&!farmer&&!supervisorReview))return <Navigate to={reportPath(s._id,'tree')} replace/>
  const requestedKind=params.get('kind')
  const reportKind=!fruitEnabled?'tree':requestedKind==='harvest'?'harvest':!treeEnabled||requestedKind==='health'?'health':'tree'
  const tabs=capture?[['upload','Upload images'],['progress','Analysis progress'],['results','AI results'],['review',farmer?'Submit for Supervisor Verification':'Review & send']]:
    farmer?[['results','AI results']]:supervisor?[['results','AI results'],['review','Survey review']]:[['results','Survey evidence'],['review','Survey review'],...(fruitEnabled?[['decision','Harvest decision']]:[])]
  const titles: Record<string,string>={upload:'Upload Survey Images',progress:job?.active?'AI Analysis in Progress':'Analysis progress',results:'AI Analysis Results',report:'Analysis Reports',
    review:farmer?t('Submit for Supervisor Verification'):supervisor?t('Review & Send to Manager'):t('Survey Review'),decision:s.state==='approved'?t('Approved Harvest Plan'):t('Harvest Decision')}
  const descriptions: Record<string,string>={upload:s.analysis_mode==='tree'?'Overhead images for tree counting.':
      s.analysis_mode==='fruit'?'Oil palm fruit photos for Gemini assessment.':'Upload top-view and close-view images for one survey.',
    progress:'Follow the image checks for this survey.',results:'Review the findings from your uploaded images.',
    review:showReportSelection?t('Choose which analyses to send for approval.'):supervisor?
      t('Check the findings, add notes, and send the harvest request for approval.'):t('Review the survey results sent by the supervisor.'),
    decision:'Review the harvest request and record the decision.'}
  const tree=data.results.find(result=>result.kind==='tree'&&liveResult(result)&&result.analysis_status==='completed')
  const treeEstimate=job?.kind==='tree'&&job.active
  const stageFraction=job?.tree_stage?treeStageProgress[job.tree_stage]:undefined
  const fraction=treeEstimate&&job.status!=='queued'?(job.tree_fraction||stageFraction||0):0
  const percent=job?.total?Math.min(job.active?99:100,Math.round(100*(job.done+fraction)/job.total)):0
  const showPercent=job?.kind!=='tree'||!['failed','interrupted'].includes(job.status)
  const review=(current==='review'&&!showReportSelection)||(current==='decision'&&!supervisor)
  return <>
    <Header title={titles[current]||titles.results} intro={descriptions[current]||descriptions.results} action={<Badge value={s.state}/>}/>
    <div className="survey-context"><Link className="table-link" to={destination}><ArrowLeft size={15}/> {t("Surveys")}</Link><span>{s.farmer_name&&s.farmer_name+' · '}{s.farm_id?<Link to={'/farms/'+s.farm_id}>{s.farm_name||s.area_name}</Link>:s.area_name}{s.section&&' · '+s.section} · {prettyDate(s.survey_date)}</span></div>
    {error&&<Pending error={error} retry={reload}/>}
    {current==='results'&&job?.active&&<p className="callout" role="status">{t("Analysis is in progress.")} {capture&&<Link to={path+'/progress'}>{t("View analysis progress")}</Link>}</p>}
    {assignedAuthor&&!capture&&<p className="callout">{t("This survey has no registered farm.")} <Link to="/uploads">{t("Select a farmer and farm to upload images")}</Link></p>}
    {s.source==='seeded'&&<p className="callout">{t("Demonstration survey")}</p>}
    {s.manager_notes&&supervisor&&<p className="callout">{t("Manager note ·")} {s.manager_notes}</p>}
    <nav className="tabs workflow-tabs" aria-label={t("Survey workflow")}>{tabs.map(([stepKey,name])=><NavLink className={current===stepKey?'active':''} key={stepKey} to={path+'/'+stepKey}>{t(name)}</NavLink>)}</nav>
    {supervisorReview&&fruitEnabled&&<nav className="tabs workflow-tabs" aria-label={t('Review type')}>
      <Link className={!harvestReview?'active':undefined} aria-current={!harvestReview?'page':undefined} to={path+'/review'}>{t('Analysis reports')}</Link>
      <Link className={harvestReview?'active':undefined} aria-current={harvestReview?'page':undefined} to={path+'/review?task=harvest'}>{t('Harvest request')}</Link>
    </nav>}
    {review&&<MetricCards items={[
      {icon:MapPin,name:'Area',value:s.area_name},
      {icon:CalendarDays,name:s.plan&&current==='decision'?t('Harvest Date'):current==='decision'?t('Proposed Date'):t('Survey Date'),value:prettyDate(current==='decision'?(s.plan?.approved_date||s.review.proposed_date):s.survey_date)},
      ...(treeEnabled?[{icon:Sprout,name:'Trees Counted in Latest Live Scan',value:tree?.record?.total_tree_count??'—',tone:'green' as const}]:[]),
      ...(fruitEnabled?[{icon:ShoppingBasket,name:'Selected Bunches',value:s.review.candidate_ids?.length??0,tone:'green' as const}]:[]),
    ]}/>}
    {current==='report'?<>
      <div className="actions">{(['tree','health','harvest'] as const).filter(kind=>
        kind==='tree'?treeEnabled:fruitEnabled
      ).map(kind=><Link className="button secondary" key={kind} to={reportPath(s._id,kind,user.role==='manager')}>{t(reportTitles[kind])}</Link>)}</div>
      {reportKind==='harvest'?<SavedHarvestReport detail={data} user={user}/>:
        <AnalysisReportPanel key={s._id+reportKind} detail={data} kind={reportKind} user={user} reload={reload}/>}
    </>:showReportSelection?<>
      <ReportSubmissionPanel key={s._id} detail={data} user={user} reload={reload}/>
      {s.state==='supervisor_review'&&<ReturnFarmerEvidence key={s._id} detail={data} user={user} reload={reload}/>}
    </>:current==='upload'&&capture?<UploadStage key={s._id} detail={data} reload={reload} farmer={farmer}/>:
    current==='progress'&&capture?<div className="dashboard-grid plan-grid"><Panel title={t("Image Checks")}>
      {job?<div className="progress-card"><div className="progress-icon">{job.kind==='tree'?<Sprout size={29}/>:<Camera size={29}/>}</div>
      {job.tree_provider&&<p>{t('Tree counting provider')} · {t(treeProviderNames[job.tree_provider])}</p>}
      {job.kind==='both'&&<p>{t(job.phase==='both'?'Analyze both modules':job.phase==='fruit'?'Fruit health':'Tree counting')}
        {job.tree_status&&<> · {t('Tree counting')}: {label(job.tree_status)}</>}{job.fruit_status&&<> · {t('Fruit health')}: {label(job.fruit_status)}</>}</p>}
      {showPercent&&<div className="progress-ring" role="progressbar" aria-label={t(treeEstimate?'Estimated analysis progress':'Analysis progress')} aria-valuenow={percent} style={{'--progress':percent+'%'} as CSSProperties}><span><strong>{percent}%</strong></span></div>}
      {treeEstimate&&<p className="muted">{t('Estimated analysis progress')}</p>}
      <Badge value={job.active&&job.cancel_requested?'cancelling':job.status}/><p>{job.done} of {job.total} {t("processed ·")} {job.failed} failed</p>
      {job.active&&!job.cancel_requested&&<div role="status" className="muted">
        {job.status==='queued'?<p>{t('Waiting for analysis worker')}</p>:<>
          {job.kind!=='fruit'&&job.tree_stage&&treeStageLabels[job.tree_stage]&&<p>{t(treeStageLabels[job.tree_stage])}</p>}
          {job.tree_retry&&<p>{t('Gemini retry')} {job.tree_retry.attempt}/{job.tree_retry.attempts} {job.tree_retry.delay>0&&<>· {t('Retry delay')} {Math.ceil(job.tree_retry.delay)}s</>}</p>}
          {job.kind!=='tree'&&<p>{t(job.fruit_stage||'Preparing fruit images')}</p>}
          {job.fruit_model&&<p>{job.fruit_model}</p>}
        </>}
      </div>}
      <div className="actions"><CancelAnalysis key={job._id} job={job} user={user} reload={reload}/>
        {(job.done>job.failed||(!job.active&&job.status!=='cancelled'))&&<Link className="button" to={path+'/results'+(job.kind==='both'?'':'?view='+job.kind)}>{t("Open results")}</Link>}
        {job.status==='cancelled'&&<Link className="button" to={path+'/upload'}>{t('Back to uploads')}</Link>}</div></div>:<Empty>{t("No analysis has been started.")} <Link to={path+'/upload'}>{t("Upload images")}</Link></Empty>}
    </Panel><Panel title={t("Survey Info")}><dl className="facts"><div><dt>{t("Area")}</dt><dd>{s.area_name}</dd></div><div><dt>{t("Section")}</dt><dd>{s.section}</dd></div>
        <div><dt>{t("Supervisor")}</dt><dd>{s.supervisor_name}</dd></div><div><dt>{t("Survey date")}</dt><dd>{prettyDate(s.survey_date)}</dd></div><div><dt>{t("Images")}</dt><dd>{s.images.length} files</dd></div>
      </dl></Panel></div>:review&&farmer?<FarmerReview key={s._id} detail={data} reload={reload}/>:review?<ReviewStage key={s._id+current} detail={data} user={user} decision={current==='decision'} reload={reload}/>:
    <Findings key={s._id} detail={data} canRun={supervisor&&capture} reportControls={view=>s.farm_id&&
      <AnalysisReportPanel key={'report-'+view} kind={view==='tree'?'tree':'health'} detail={data} user={user} reload={reload} summary/>}/>}
    {s.history.length>0&&<details className="panel"><summary>{t("Survey history")}</summary><ul className="timeline">{historyPage.items.map((h,i)=><li key={historyPage.pager.offset+i}><strong>{label(h.action)}</strong> · {h.user} · {prettyDate(h.at)}
      {h.previous_date&&h.new_date&&<p>{prettyDate(h.previous_date)} → {prettyDate(h.new_date)}</p>}{h.notes&&<p>{h.notes}</p>}</li>)}</ul>{historyPage.pager.total>10&&<Pager {...historyPage.pager}/>}</details>}
  </>
}
