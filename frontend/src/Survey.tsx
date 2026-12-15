import { useCallback, useEffect, useRef, useState, type CSSProperties } from 'react'
import { isAxiosError } from 'axios'
import { Link, Navigate, NavLink, useNavigate, useParams, useSearchParams } from 'react-router-dom'
import { ArrowLeft, CalendarDays, Camera, Check, CircleAlert, ClipboardCheck, CloudUpload, MapPin, ShoppingBasket, Sprout, TriangleAlert, X } from 'lucide-react'
import { api, errorMessage, readTimeout, type User } from './api'
import { Badge, Empty, Header, MetricCards, Panel, Pending, Thumb, isEditable, label, prettyDate, useData } from './shared'
import type { Area, FruitRecord, ImageRecord, Job, Result, SurveyDetail } from './types'
import { SectionMap } from './Dashboard'

type ModelCatalog = {default: string | null; configured_default?: string; models: {id:string; name:string; available?: boolean | null}[]}
type Config = {profile?: string; thinking?: string; model: string; mode: string; customization: string; verify: boolean; verification_model?: string; crop_mode: string; roi?: number[]; isolate_roi?: boolean; harvest_context?: Record<string,unknown>}
const initialConfig: Config = {model:'',mode:'batch',customization:'Research-Enhanced Gemini',verify:true,crop_mode:'Off'}
const fileExports = (record: unknown, name: string) => {
  const href=URL.createObjectURL(new Blob([JSON.stringify(record,null,2)],{type:'application/json'}))
  const link=document.createElement('a');link.href=href;link.download=name;link.click();setTimeout(()=>URL.revokeObjectURL(href),1000)
}
export function FruitCards({record}: {record: FruitRecord}) {
  const a=record.assessment||{}, intel=record.fruit_intelligence||{}, h=intel.harvest_time||{}
  if(record.error)return <p className="alert">{record.error}</p>
  const detached=record.validated_harvest_status==='already_harvested'
  const uncertain=!detached&&record.validated_harvest_status!=='attached_to_tree'
  const noTiming=detached||h.status==='not_applicable'
  const horizon=noTiming?'Not applicable':h.estimated_days_min!=null
    ? `${h.estimated_days_min}–${h.estimated_days_max??h.estimated_days_min} days${h.conditional_on_attachment?' (conditional on attachment)':''}`
    : h.broad_horizon? h.broad_horizon+(h.conditional_on_attachment?' (conditional on attachment)':''):'Insufficient evidence to estimate'
  const stage=record.validated_maturity?.split(' ')[0]
  const conflict=a.maturity_stage&&record.verification?.maturity_stage&&
    !['unknown','not_applicable'].includes(a.maturity_stage)&&
    !['unknown','not_applicable',a.maturity_stage].includes(record.verification.maturity_stage)
  const check=conflict?'The two assessments disagree on maturity. Inspect the same bunch in even light before grading.'
    :intel.fruit_condition==='Needs Attention'?'Inspect the affected fruitlets for tissue loss or decay before grading.'
    :stage==='ripe'||stage==='overripe'?'Look for fresh, naturally detached fruitlets from this bunch and compare with local harvest criteria before cutting.'
    :stage==='unripe'||stage==='underripe'?'Compare the same fruitlets in even light at the next field round for changes in colour and natural shedding.'
    :'Check fruitlet colour, fullness and loose fruitlets in even light before grading.'
  const observedAction=a.recommended_harvest_action==='unknown'?a.recommendations?.[0]:a.recommended_harvest_action
  const harvestAction=record.validated_harvest_status==='already_harvested'
    ?'Inspect fruit condition before handling or storage.'
    :record.validated_harvest_status!=='attached_to_tree'
      ?'Confirm the stalk junction or cut end first. If still attached, '+check.charAt(0).toLowerCase()+check.slice(1)
      :record.harvest_disposition==='requires_inspection'
        ?check
        :observedAction
  const fruit = [['Identification',a.fruit_identification],...(intel.fruit_condition&&intel.fruit_condition!=='Unknown'?[['Condition',intel.fruit_condition]]:[]),
    ['Development',a.development_stage==='unknown'&&a.subject_type==='fruit_bunch'&&a.fruit_visibility==='adequate'?'Fruit bunch visible':a.development_stage],
    ...(a.fruit_colour&&a.fruit_colour!=='unknown'?[['Fruit colour',a.fruit_colour]]:[]),
    ...(a.fruit_surface_condition&&a.fruit_surface_condition!=='unknown'?[['Surface',a.fruit_surface_condition]]:[]),
    ['Maturity',conflict?'Assessments disagree - field check needed':record.validated_maturity],['Visible health',a.visible_fruit_health],['Severity',a.severity],
    ['Disease symptoms',a.disease_symptoms],...(a.suspected_disease&&a.suspected_disease!=='unknown'?[['Possible disease (unconfirmed)',a.suspected_disease]]:[]),['Pest damage',a.pest_damage],
    ['Physical damage',a.physical_damage],['Fruitlet detachment',record.validated_detachment],['Ripening pattern',a.ripening_condition==='unknown'?'Pattern not established from available views':a.ripening_condition],['Kernel health',record.validated_kernel_health&&record.validated_kernel_health!=='unknown'?record.validated_kernel_health:a.internal_seed_visibility==='exposed'?'Exposed, but inconclusive':'Cannot assess without a clear view of the kernel']]
  const harvest = [['Harvest status',uncertain?'Attachment unconfirmed':record.validated_harvest_status],
    ['Readiness',noTiming?'Not applicable':record.harvest_disposition],['Time to harvest',horizon],
    ...(!noTiming&&h.suggested_harvest_date?[['Suggested date',prettyDate(h.suggested_harvest_date)]]:[]),
    ...(!noTiming&&h.harvest_window_start&&h.harvest_window_end?[['Suggested window',prettyDate(h.harvest_window_start)+' to '+prettyDate(h.harvest_window_end)]]:[]),
    ...(!noTiming&&h.recommended_reinspection_date?[['Check again (not a harvest date)',prettyDate(h.recommended_reinspection_date)]]:[]),
    ['Next step',harvestAction||'Confirm local grading criteria during field inspection.']]
  const limitation=a.maturity_assessment_limitations?.[0]||(record.flags?.some(f=>f.includes('Maturity needs evidence beyond colour'))?'Colour suggests a stage, but the report lacks supporting evidence from fruit structure, texture or natural shedding.':undefined)
  const reason=uncertain?'The image does not confirm whether the bunch is still on the palm.':a.harvest_readiness_limitations?.[0]||h.harvest_estimation_limitations?.[0]
  const facts=(fields: (string|undefined)[][])=><dl className="facts">{fields.map(([key,val])=><div key={key}><dt>{key}</dt><dd>{label(val)}</dd></div>)}</dl>
  return <>
    <div className="dashboard-grid results-grid">
      <Panel title="Fruit Details">{facts(fruit)}
        {a.detailed_observations?.[0]&&<p><strong>Visible evidence</strong> {a.detailed_observations[0]}</p>}
        {limitation&&<p className="muted">{limitation}</p>}</Panel><Panel title="Harvest Details">{facts(harvest)}
      {!noTiming&&reason&&<p className="muted">{reason}</p>}</Panel>
    </div>
    {(intel.attention_required||record.requires_review)&&<p className="callout"><CircleAlert size={18}/> Expert review is required for this result.</p>}
    {record.validated_cavity_summary&&<p className="muted">{record.validated_cavity_summary}</p>}
    <details><summary>Observations, evidence and recommendations</summary><ul>{[...(a.detailed_observations||[]),...(a.recommendations||[]),...(record.flags||[])].map((line,i)=><li key={i}>{line}</li>)}</ul></details>
  </>
}
const treeSpecies: Record<string, string> = {
  oil_palm:'Oil palm', coconut:'Coconut', other_palm:'Other palm', banana:'Banana',
  mango:'Mango', other:'Other tree', uncertain:'Uncertain species',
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
  if(!url)return <p role="status">{failed?'Annotated image could not be loaded. Close and reopen to retry.':'Loading annotation…'}</p>
  return <a href={url} target="_blank" rel="noreferrer">
    <img className="thumb" src={url} alt="Annotated tree count with numbered boxes"/>Open full-size annotation
  </a>
}

function TreeFinding({record}: {record: Result['record']}) {
  const [showAnnotation,setShowAnnotation]=useState(false)
  const annotation=record?.annotated_image_url
  const counts=Object.entries(record?.tree_counts_by_type||{})
  return <div className="tree-result">
    <strong>{record?.total_tree_count??'—'}</strong>
    <span>{record?.is_mock?'Palm trees · simulated result':'Total trees and banana plants'}</span>
    {counts.length>0&&<dl className="facts">{counts.map(([species,count])=>
      <div key={species}><dt>{treeSpecies[species]||label(species)}</dt><dd>{count}</dd></div>)}</dl>}
    {record?.partial_tree_count!=null&&<span>Partially visible in total · {record.partial_tree_count}</span>}
    {record?.uncertain_detection_count!=null&&<span>Doubtful detections excluded from total · {record.uncertain_detection_count}</span>}
    {annotation?.startsWith('/api/v1/')?
      <details onToggle={event=>setShowAnnotation(event.currentTarget.open)}>
        <summary>Annotated view</summary>
        {showAnnotation&&<AnnotatedPreview path={annotation.slice('/api/v1'.length)}/>}
      </details>:annotation&&<p><a href={annotation}>Open annotated view</a></p>}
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
  return <section className="finding">
    <div className="row-between"><h2>{r.kind==='tree'?'Top View Result':'Close View Result'}</h2><Badge value={demoResult(r)?'Demo result':r.source==='seeded'?'Demo record':r.analysis_status}/></div>
    {r.kind==='tree'&&r.record?.model_version&&<p className="result-filename">Model · {r.record.model_version}</p>}
    {r.kind==='fruit'&&r.record?.filename&&<p className="result-filename">{r.record.filename}</p>}
    {r.error?<p className="alert">{r.error}</p>:r.kind==='tree'?<TreeFinding record={r.record}/>
    :r.record?.individual_bunches?.length?r.record.individual_bunches.map((child,index)=><details key={index} className="bunch-details" open={index===0}><summary>Bunch {index+1} · {label(child.validated_maturity)}</summary><FruitCards record={child}/></details>):r.record?<FruitCards record={r.record}/>:null}
    <div className="image-rail">{images.filter(i=>r.image_ids.includes(i._id)).map(i=><Thumb key={i._id} image={i} survey={id}/>)}</div>
    <details><summary>{r.kind==='fruit'?'Gemini diagnostics and raw JSON':'Provider response'}</summary>
      {r.kind==='fruit'&&r.record&&<p>{r.record.seconds!=null&&<strong>Analysis time including bunches {r.record.seconds.toFixed(1)} s. </strong>}Requested {r.record.options?.model||'—'} · Serving {r.record.serving_model||'Unavailable'} · Prompt {r.record.prompt_version||'—'} · {r.record.customization_method||r.source} · {r.record.analysis_mode||'—'}</p>}
      {r.kind==='fruit'&&Boolean(r.record?.requests?.length)&&<div className="table-wrap"><table><thead><tr><th>Request</th><th>Response time</th><th>Input tokens</th><th>Output tokens</th><th>Total tokens</th></tr></thead><tbody>
        {[r.record,...(r.record?.individual_bunches||[])].flatMap((entry,n)=>(entry?.requests||[]).map(q=>({...q,scope:n?'Bunch '+n:'Original'}))).map((request,index)=><tr key={index}><td>{request.scope} / {request.stage||index+1}{request.error?' (failed)':''}</td><td>{request.seconds==null?'—':request.seconds.toFixed(2)+' s'}</td><td>{request.input_tokens??'—'}</td><td>{request.output_tokens??'—'}</td><td>{request.total_tokens??'—'}</td></tr>)}
      </tbody></table></div>}
      <p className="muted">Result ID · {r._id}</p><button className="button secondary" onClick={()=>fileExports(r,r._id+'.json')}>Download JSON</button>
      <pre>{JSON.stringify(r.record||{},null,2)}</pre></details>
  </section>
}

function AnalysisSection({kind, results, selected, archived, images, surveyId, editable, onSelect}: {
  kind: 'tree'|'fruit'; results: Result[]; selected?: Result; archived: Result[]; images: ImageRecord[];
  surveyId: string; editable: boolean; onSelect: (id: string) => void;
}) {
  const tree=kind==='tree'
  const [archiveId,setArchiveId]=useState('')
  const archive=archived.find(result=>result._id===archiveId)
  const uploadPath='/surveys/'+surveyId+'/upload'
  function displayName(result: Result) {
    const names=result.image_ids.map(id=>images.find(image=>image._id===id)?.name).filter(Boolean)
    return names.join(' + ')||result.record?.filename||'Saved result'
  }
  return <section aria-label={tree?'Tree count results':'Fruit and harvest results'} className="result-selection">
    {results.length>1&&<label>{tree?'Choose a top-view image':'Choose a fruit result'}
      <select value={selected?._id||''} onChange={event=>onSelect(event.target.value)}>
        {results.map(result=><option key={result._id} value={result._id}>{displayName(result)} · {label(result.analysis_status)}</option>)}
      </select>
    </label>}
    {selected?<ResultCard key={selected._id} r={selected} images={images} id={surveyId}/>:<Panel title={tree?'Tree count':'Fruit & Harvest'}>
      <Empty>{tree?'No live tree scans yet.':images.some(image=>image.view==='close')?'No fruit analysis has run for these images.':'Upload a close-view fruit image to start analysis.'}</Empty>
      {editable&&<Link className="button secondary" to={uploadPath}>Open image uploads</Link>}
    </Panel>}
    {editable&&selected?.analysis_status==='failed'&&<p className="result-action"><Link className="button secondary" to={uploadPath}>{tree?'Retry from uploads':'Review Gemini settings and retry'}</Link></p>}
    {archived.length>0&&<details className="panel result-archive" onToggle={event=>{if(!event.currentTarget.open)setArchiveId('')}}>
      <summary>{tree?'Previous attempts and demo results':'Previous fruit analysis attempts'} ({archived.length})</summary>
      <label>{tree?'Saved tree result':'Saved fruit result'}
        <select value={archiveId} onChange={event=>setArchiveId(event.target.value)}><option value="">Choose a saved result</option>
          {archived.map(result=><option key={result._id} value={result._id}>{displayName(result)} · {demoResult(result)?'Demo':result.source==='seeded'?'Example':label(result.analysis_status)} · {prettyDate(result.created_at)}</option>)}
        </select>
      </label>
      {archive&&<ResultCard key={archive._id} r={archive} images={images} id={surveyId}/>}
    </details>}
  </section>
}

function Findings({detail, canRun=false}: {detail:SurveyDetail; canRun?:boolean}) {
  const {survey,results,job}=detail
  const editable=canRun&&isEditable(survey.state)&&!job?.active
  const {data:treeStatus}=useData<{provider:string; is_mock:boolean; error?:string}>('/tree-count/status')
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
  const treeView=params.get('view')==='tree'||(params.get('view')!=='fruit'&&(topImages.length>0||trees.length>0))
  const view=treeView?'tree':'fruit'
  const selectedTree=treeResults.find(result=>result._id===treeSelection)||treeResults[0]
  const selectedFruit=fruitResults.find(result=>result._id===fruitSelection)||fruitResults[0]
  const completeFruit=fruitResults.filter(result=>result.analysis_status==='completed')
  const bunches=completeFruit.flatMap(({record})=>record?.individual_bunches?.length?record.individual_bunches:record?[record]:[])
  const showTree=topImages.length>0||trees.length>0
  const showFruit=survey.images.some(image=>image.view==='close')||fruit.length>0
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
      await api.post('/tree-count/analyze',{survey_id:survey._id,image_ids:demoImages.slice(0,20).map(image=>image._id)})
      nav('/surveys/'+survey._id+'/progress')
    } catch(err) { setError(errorMessage(err)) }
    finally { setBusy(false) }
  }
  if(!showTree&&!showFruit)return <Panel title="Analysis Results">
    <Empty>Upload a close-view fruit image or a top-view survey image to start analysis.</Empty>
    {editable&&<Link className="button secondary" to={'/surveys/'+survey._id+'/upload'}>Open image uploads</Link>}
  </Panel>

  const liveTreeScans=treeResults.filter(result=>result.analysis_status==='completed').length
  return <div className="result-workspace">
    <div className="result-switch" role="group" aria-label="Analysis type">
      <button type="button" className="button secondary" aria-pressed={treeView} onClick={()=>changeView('tree')}><Sprout size={17}/>Tree count</button>
      <button type="button" className="button secondary" aria-pressed={!treeView} onClick={()=>changeView('fruit')}><ShoppingBasket size={17}/>Fruit &amp; harvest</button>
    </div>
    <MetricCards items={treeView?[
      {icon:Camera,name:'Top-view images',value:topImages.length},
      {icon:ClipboardCheck,name:'Completed live scans',value:liveTreeScans,tone:'green'},
      {icon:TriangleAlert,name:'Failed scans',value:treeResults.filter(result=>result.analysis_status==='failed').length,tone:'amber'},
    ]:[
      {icon:ClipboardCheck,name:'Close-view Results',value:completeFruit.length,tone:'green'},
      {icon:TriangleAlert,name:'Need Attention',value:bunches.length?bunches.filter(bunch=>bunch.requires_review||bunch.fruit_intelligence?.attention_required).length:'—',tone:'amber'},
      {icon:ShoppingBasket,name:'Ready for Harvest',value:bunches.length?bunches.filter(bunch=>bunch.harvest_disposition==='ready').length:'—',tone:'green'},
    ]}/>
    {treeView&&demoImages.length>0&&<div className="result-notice">
      <p>{demoImages.length===1?'This image has a saved demo count.':'These images have saved demo counts.'} Run Gemini on the original {demoImages.length===1?'image':'images'} for a live count.</p>
      {editable&&treeStatus?.provider==='gemini'&&!treeStatus.error&&<button className="button" disabled={busy} onClick={()=>void runLive()}>{busy?'Starting…':demoImages.length>20?'Run Gemini on first 20 demo images':'Run Gemini on demo images'}</button>}
      {treeStatus?.is_mock&&<small>This backend is in demo mode. Set TREE_COUNT_PROVIDER=gemini and restart it.</small>}
      {treeStatus?.error&&<small>{treeStatus.error}</small>}
    </div>}
    {error&&<p className="alert" role="alert">{error}</p>}
    {treeView?<AnalysisSection key="tree" kind="tree" results={treeResults} selected={selectedTree} archived={treeArchive}
      images={survey.images} surveyId={survey._id} editable={editable} onSelect={id=>select('treeResult',id)}/>:
      <AnalysisSection key="fruit" kind="fruit" results={fruitResults} selected={selectedFruit} archived={fruitArchive}
        images={survey.images} surveyId={survey._id} editable={editable} onSelect={id=>select('fruitResult',id)}/>}
  </div>
}
function UploadStage({detail,reload}: {detail: SurveyDetail;reload:()=>void}) {
  const s=detail.survey
  const {data: models,error:modelError}=useData<ModelCatalog>('/fruit/models')
  const {data: treeStatus}=useData<{provider: string; is_mock: boolean; error?: string}>('/tree-count/status')
  const treeUnavailable=treeStatus?.provider==='disabled'||Boolean(treeStatus?.error)
  const [date,setDate]=useState(s.survey_date)
  const [config,setConfig]=useState<Config>(initialConfig)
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
  const selectedModel=config.model||catalog?.default||''
  const [drag,setDrag]=useState('')
  const nav=useNavigate()
  const locked=!isEditable(s.state)||!!detail.job?.active

  const attempted = new Map<string, Result>()
  for (const row of detail.results) for (const key of row.image_ids) if(!attempted.has(key)) attempted.set(key,row)
  async function upload(files: FileList|null, view:'top'|'close') {
    if(!files||locked||busy)return
    const names=[]
    const fileList=Array.from(files)
    setBusy(true);setProgress(0);setNotice('');setProblem('')
    for (const [index,file] of fileList.entries()) {
      try {
        const form=new FormData();form.append('image',file);form.append('view',view);if(date)form.append('captured_on',date)
        await api.post('/surveys/'+s._id+'/images',form,{onUploadProgress:e=>setProgress((index+(e.progress??0))/fileList.length)})
      }catch(err){names.push(file.name+' · '+errorMessage(err))}
      setProgress((index+1)/fileList.length)
    }
    setBusy(false)
    if(names.length)setProblem(names.join(' / '))
    else setNotice('Images uploaded.')
    reload()
  }
  async function remove(item: ImageRecord) {
    if(!window.confirm('Remove '+item.name+' from this survey?'))return
    try{await api.delete('/surveys/'+s._id+'/images/'+item._id);setSelected(v=>v.filter(x=>x!==item._id));reload()}
    catch(err){setNotice(errorMessage(err))}
  }
  async function start(view:'top'|'close', retry?:string) {
    const available=s.images.filter(x=>x.view===view).map(x=>x._id)
    const chosen=selected.filter(id=>available.includes(id))
    const ids=retry?[retry]:chosen.length?chosen:available
    setProblem('');setNotice('')
    if(!ids.length||ids.length>20){setProblem('Select between 1 and 20 images for one run.');return}
    if(view==='close'&&!retry&&config.mode==='single'&&ids.length!==1){setProblem('Select exactly one close-view image for single-image analysis.');return}
    if(view==='close'&&!retry&&config.mode==='multiview'&&(!confirmed||chosen.length<2)){
      setProblem('Select at least two photos of the same bunch and confirm the grouping.');return
    }
    const mode=retry?'single':config.mode
    setBusy(true);setNotice('')
    try {
      const path=view==='top'?'/tree-count/analyze':mode==='single'?'/fruit/analyze':mode==='multiview'?'/fruit/analyze-multiview':'/fruit/analyze-batch'
      const selection={survey_id:s._id,image_ids:ids}
      await api.post(path,view==='top'?{...selection,retry_result_id:retry?attempted.get(retry)?._id:undefined}:{...config,model:selectedModel||undefined,...selection,mode})
      nav('/surveys/'+s._id+'/progress')
    } catch(err) { setProblem(errorMessage(err));reload() } finally{setBusy(false)}
  }
  return <>
    <ol className="stepper" aria-label="Upload progress">
      <li className="complete"><span><Check size={14}/></span>Area Selected</li>
      <li aria-current="step"><span>2</span>Upload Images</li>
      <li><span>3</span>Review & Submit</li>
    </ol>
    <div className="survey-upload">
    {locked&&<p className="callout">{detail.job?.active?'Analysis is in progress.':'The survey is read-only in its current state.'} {detail.job?.active&&<Link to={'/surveys/'+s._id+'/progress'}>View progress</Link>}</p>}
    {problem&&<p className="alert" role="alert">{problem}</p>}
    {(busy||notice)&&<div className="callout" role="status">{notice||'Processing…'}{busy&&progress>0&&<progress max={1} value={progress}/>}</div>}
    <div className="dashboard-grid">{(['top','close'] as const).map(view=>{
      const photos=s.images.filter(i=>i.view===view)
      const treeMessage=treeStatus?.error||(treeStatus?.provider==='disabled'?'Tree counting is disabled on this server.':undefined)
      return <Panel key={view} title={view==='top'?'Top View Images':'Close View Images'} sub={view==='top'?'Overhead images for tree counting.':'Oil palm fruit photos for Gemini assessment.'}>
        {view==='top'&&(treeMessage?<p className="alert" role="status">{treeMessage}</p>:treeStatus&&<p className="upload-mode">Tree counting · <strong>{treeStatus.is_mock?'Demo counts':'Gemini'}</strong></p>)}
        <label className={'drop '+(drag===view?'drag': '')} onDragOver={e=>{e.preventDefault();setDrag(view)}} onDragLeave={()=>setDrag('')} onDrop={e=>{e.preventDefault();setDrag('');void upload(e.dataTransfer.files,view)}}>
          <CloudUpload size={28}/><strong>Drop images here or browse</strong><span>JPEG, PNG or WebP · 20 MB each</span><input aria-label={view==='top'?'Upload top-view images':'Upload close-view images'} disabled={busy||locked} type="file" multiple accept="image/jpeg,image/png,image/webp" onChange={e=>{void upload(e.target.files,view);e.target.value=''}}/>
        </label>
        <div className="upload-list">{photos.map(item=><div className="upload-row" key={item._id}><Thumb survey={s._id} image={item}/><div><strong>{item.name}</strong><small>{prettyDate(item.captured_on)} · {Math.ceil(item.bytes/1024)} KB</small>
          <label className="check"><input type="checkbox" disabled={locked} checked={selected.includes(item._id)} onChange={e=>setSelected(v=>e.target.checked?[...v,item._id]:v.filter(x=>x!==item._id))}/> Include in selection</label>
          {attempted.get(item._id)?.analysis_status==='failed'&&<button className="text-button" disabled={busy||locked||(view==='top'&&treeUnavailable)} onClick={()=>void start(view,item._id)}>Retry failed image</button>}</div>
          <button className="icon-button" aria-label={'Remove '+item.name} disabled={locked||busy||attempted.has(item._id)} onClick={()=>void remove(item)}><X size={17}/></button></div>)}</div>
        <button className="button" disabled={busy||locked||!photos.length||(view==='top'&&treeUnavailable)} onClick={()=>void start(view)}>{view==='top'?'Run tree count':'Analyze fruit images'}</button>
      </Panel>
    })}</div>
    <Panel title="Survey Details"><div className="survey-details">
      <div><small>Area</small><strong>{s.area_name}</strong></div>
      <div><small>Section</small><strong>{s.section}</strong></div>
      <label>Image capture date<input type="date" value={date} onChange={e=>setDate(e.target.value)}/></label>
      <div><small>Notes</small><span>{s.notes||'—'}</span></div>
    </div></Panel>
    <div className="actions upload-actions"><button className="button secondary" aria-expanded={showConfig} onClick={()=>setShowConfig(v=>!v)}>{showConfig?'Hide':'Show'} Gemini settings</button>
      {detail.results.length>0&&<Link className="button" to={'/surveys/'+s._id+'/results'}>Continue to results</Link>}</div>
    {showConfig&&<Panel title="Gemini settings"><div className="form two">
      {modelError&&<p className="alert">{modelError}</p>}
      <label>Model<select value={selectedModel} onChange={e=>setConfig(c=>({...c,model:e.target.value}))}>
        {!selectedModel&&<option value="" disabled>{catalog?'Choose an available model':'Loading models…'}</option>}
        {choices.map(m=><option value={m.id} key={m.id} disabled={m.available===false}>{m.name}{m.available===false?' (unavailable)':''}</option>)}
      </select></label>
      <button className="button secondary" disabled={availability==='Checking…'} onClick={async()=>{
        setAvailability('Checking…')
        try {
          const {data}=await api.get<ModelCatalog>('/fruit/models?check=true',{timeout:readTimeout})
          setVerifiedModels(data)
          const allowed=new Set(data.models.filter(model=>model.available).map(model=>model.id))
          setConfig(config=>({...config,model:allowed.has(config.model)?config.model:'',verification_model:config.verification_model&&allowed.has(config.verification_model)?config.verification_model:undefined}))
          setAvailability(data.default?allowed.size+' models listed for this project. Default: '+data.default+'.':'This project lists no supported fruit-analysis models.')
        } catch(err) { setAvailability(errorMessage(err)) }
      }}>Check Gemini access</button>{availability&&<p className="muted" role="status">{availability}</p>}
      <label>Fruit analysis depth<select value={config.profile||'Accuracy-focused'} onChange={e=>setConfig(c=>({...c,profile:e.target.value,thinking:e.target.value==='Standard'?'low':'high'}))}>
        <option value="Accuracy-focused">Accuracy-focused - detailed assessment</option><option value="Standard">Balanced - faster, targeted checks</option><option value="Deep Analysis">Deep - more reasoning, slower</option></select></label>
      <label>Analysis mode<select value={config.mode} onChange={e=>{setConfirmed(false);setConfig(c=>({...c,mode:e.target.value}))}}>
        <option value="batch">Independent images</option><option value="single">Single image</option><option value="multiview">Same bunch, multiple views</option></select></label>
      <label>Customization<select value={config.customization} onChange={e=>setConfig(c=>({...c,customization:e.target.value}))}>{['Standard Gemini','Research-Enhanced Gemini','Few-Shot Gemini'].map(m=><option key={m}>{m}</option>)}</select></label>
      <label>Crop inspection<select value={config.crop_mode} onChange={e=>setConfig(c=>({...c,crop_mode:e.target.value,roi:[20,20,80,80],isolate_roi:false}))}>{['Off','Selected region','Overlapping regions'].map(m=><option key={m}>{m}</option>)}</select></label>
      {config.crop_mode==='Selected region'&&['Left %','Top %','Right %','Bottom %'].map((title,i)=><label key={title}>{title}<input type="number" min={0} max={100} value={config.roi?.[i]??0} onChange={e=>setConfig(c=>({...c,roi:(c.roi||[20,20,80,80]).map((val,n)=>n===i?Number(e.target.value):val)}))}/></label>)}
      {config.crop_mode==="Selected region"&&<label className="check"><input type="checkbox" checked={!!config.isolate_roi} onChange={e=>setConfig(c=>({...c,isolate_roi:e.target.checked}))}/> Analyze only this bunch region</label>}
      <label className="check"><input type="checkbox" checked={config.verify} onChange={e=>setConfig(c=>({...c,verify:e.target.checked}))}/> Independent verification {config.profile==='Deep Analysis'||config.verification_model?'(every assessment)':'(selected risks)'}</label>
      {config.verify&&<label>Verification model<select value={config.verification_model||''} onChange={e=>setConfig(c=>({...c,verification_model:e.target.value||undefined}))}><option value="">Use primary model</option>{choices.map(m=><option value={m.id} key={m.id} disabled={m.available===false}>{m.name}</option>)}</select></label>}
      {config.mode==='multiview'&&<label className="check"><input type="checkbox" checked={confirmed} onChange={e=>setConfirmed(e.target.checked)}/> Selected close views show the same bunch</label>}
    </div><details><summary>Verified field timing inputs</summary><div className="form two timing-form">
      <label>Duration anchor<select value={String(config.harvest_context?.duration_anchor||'')} onChange={e=>setConfig(c=>({...c,harvest_context:{...c.harvest_context,duration_anchor:e.target.value||null}}))}><option value="">No verified timing rule</option><option value="flowering">Flowering</option><option value="pollination">Pollination</option></select></label>
      {(['flowering_date','pollination_date','field_reinspection_date'] as const).map(key=><label key={key}>{label(key)}<input type="date" onChange={e=>setConfig(c=>({...c,harvest_context:{...c.harvest_context,[key]:e.target.value||null}}))}/></label>)}
      {(['duration_min_days','duration_max_days'] as const).map(key=><label key={key}>{label(key)}<input type="number" min={0} onChange={e=>setConfig(c=>({...c,harvest_context:{...c.harvest_context,[key]:e.target.value===''?null:Number(e.target.value)}}))}/></label>)}
      <label>Expert source<input onChange={e=>setConfig(c=>({...c,harvest_context:{...c.harvest_context,expert_source:e.target.value||null}}))}/></label>
      <label className="check"><input type="checkbox" onChange={e=>setConfig(c=>({...c,harvest_context:{...c.harvest_context,expert_confirmed:e.target.checked}}))}/> Expert confirmed the timing rule</label>
    </div></details></Panel>}
    </div>
  </>
}
function ReviewStage({detail,user,decision,reload}: {detail:SurveyDetail;user:User;decision:boolean;reload:()=>void}) {
  const s=detail.survey, supervisor=user.role==='supervisor'
  const {data: areas}=useData<Area[]>('/areas')
  const [notes,setNotes]=useState(supervisor?s.review.notes||'':s.manager_notes||'')
  const [ids,setIds]=useState(s.review.candidate_ids||[])
  const [date,setDate]=useState(s.plan?.approved_date||s.review.proposed_date||'')
  const [progress,setProgress]=useState(s.plan?.progress||'not_started')
  const [busy,setBusy]=useState(false)
  const [msg,setMsg]=useState('')
  const [formError,setFormError]=useState('')
  async function send(action:string) {
    setFormError('');setMsg('')
    if(action==='submit'&&(!ids.length||!notes.trim()||!date)){
      setFormError('Select a verified bunch, add field observations and choose a proposed date.');return
    }
    if(['manager_note','recheck','reject'].includes(action)&&!notes.trim()){
      setFormError('Add manager comments before continuing.');return
    }
    if(action==='approve'&&!date){setFormError('Choose an approved harvest date.');return}
    if(['approve','reject','recheck','submit'].includes(action)&&!window.confirm('Confirm '+label(action).toLowerCase()+' for this survey?'))return
    setBusy(true);setMsg('')
    try {
      await api.post('/surveys/'+s._id+'/decision',{action,notes,candidate_ids:ids,proposed_date:date||null,approved_date:date||null,progress})
      setMsg('Survey updated.');reload()
    }catch(err){setFormError(errorMessage(err))}finally{setBusy(false)}
  }
  const locked=supervisor?!isEditable(s.state)||Boolean(detail.job?.active):s.state!=='submitted'
  const suggested=detail.results.flatMap(r=>((r.record?.individual_bunches?.length?r.record.individual_bunches:r.record?[r.record]:[])))
    .map(r=>r.fruit_intelligence?.harvest_time).filter(t=>t?.harvest_window_start&&t.harvest_window_end)
  const notesPanel = <Panel title={supervisor?'Supervisor Notes':s.state==='approved'?'Approved Harvest Plan':decision?'Decision Panel':'Manager Review'}>
        {s.state==='approved'&&!supervisor?<div className="form"><p>Approved date <strong>{prettyDate(s.plan?.approved_date)}</strong></p><label>Execution status<select value={progress} onChange={e=>setProgress(e.target.value)}><option value="not_started">Not started</option><option value="in_progress">In progress</option><option value="completed">Completed</option></select></label><button className="button" disabled={busy} onClick={()=>void send('progress')}>Save progress</button></div>:
        <div className="form">
          <label>{supervisor?'Field observations':'Manager comments'}<textarea value={notes} onChange={e=>setNotes(e.target.value)} rows={5} maxLength={3000} disabled={locked}/></label>
          {(supervisor||decision)&&<label>{supervisor?'Proposed harvest date':'Approved harvest date'}<input type="date" value={date} onChange={e=>setDate(e.target.value)} disabled={locked}/></label>}
          {supervisor?<div className="actions"><button className="button secondary" disabled={locked||busy} onClick={()=>void send('save_review')}>Save draft</button><button className="button" disabled={locked||busy} onClick={()=>void send('submit')}>Send to manager</button></div>
            :<div className={decision?'decision-actions':'actions'}>
              {decision&&<button className="button approve-button" disabled={locked||busy} onClick={()=>void send('approve')}>Approve harvest</button>}
              <button className="button" disabled={locked||busy} onClick={()=>void send('recheck')}>Ask for recheck</button>
              {decision&&<button className="button danger-button" disabled={locked||busy} onClick={()=>void send('reject')}>Reject request</button>}
              <button className="button secondary" disabled={locked||busy} onClick={()=>void send('manager_note')}>Save note</button></div>}
        </div>}
        {supervisor&&s.images.length>0&&<><h3>Attached Photos ({s.images.length})</h3><div className="image-rail">{s.images.map(image=><Thumb key={image._id} image={image} survey={s._id}/>)}</div></>}
        {formError&&<p className="alert" role="alert">{formError}</p>}
        {msg&&<p className="callout" role="status">{msg}</p>}
      </Panel>
  return <>
    <div className={'dashboard-grid'+(!supervisor&&!decision?' plan-grid':'')}>
      {!supervisor&&!decision&&<Panel title="Area View"><SectionMap area={areas?.find(a=>a._id===s.area_id)} section={s.section}/><small>Schematic section layout</small></Panel>}
      <div><Panel title={supervisor?'Review Summary':decision?'Request Details':'Supervisor Findings'}>
        {!supervisor&&decision&&<dl className="facts"><div><dt>Request ID</dt><dd>{s._id}</dd></div><div><dt>Area</dt><dd>{s.area_name} · {s.section}</dd></div><div><dt>Requested by</dt><dd>{s.supervisor_name}</dd></div></dl>}
        {detail.candidates.length>0?<div className="table-wrap workflow-table"><table><thead><tr><th>Fruit bunch</th><th>Maturity</th><th>Status</th></tr></thead><tbody>
          {detail.candidates.map(c=><tr key={c.id}><td><label className="check"><input type="checkbox" checked={ids.includes(c.id)} disabled={!supervisor||locked} onChange={e=>setIds(v=>e.target.checked?[...v,c.id]:v.filter(x=>x!==c.id))}/>
            <span>{c.label}{c.source==='seeded'&&<small>Demo</small>}</span></label></td><td>{label(c.maturity)}</td><td><Badge value={c.readiness}/></td></tr>)}
        </tbody></table></div>:<Empty>No fruit candidates with image analysis are available.</Empty>}
        {!supervisor&&<dl className="facts"><div><dt>Supervisor observations</dt><dd>{s.review.notes||'—'}</dd></div><div><dt>Proposed date</dt><dd>{prettyDate(s.review.proposed_date)}</dd></div>
        <div><dt>AI suggested windows</dt><dd>{suggested.length?suggested.map(t=>prettyDate(t?.harvest_window_start)+' – '+prettyDate(t?.harvest_window_end)).join(' · '):'Insufficient evidence to estimate'}</dd></div></dl>}
      </Panel>{!supervisor&&!decision&&notesPanel}</div>
      {(supervisor||decision)&&notesPanel}
    </div>
    {detail.results.length>0&&<details className="panel review-evidence"><summary>Survey images and analysis evidence</summary><Findings detail={detail}/></details>}
  </>
}
function useSurveyDetail(path: string, step: string) {
  const cache = useRef<{key: string; detail: SurveyDetail} | null>(null)
  const watch = step==='progress'||step==='upload'
  const key = path+'/'+step
  const fetchDetail = useCallback(async (_key: string, signal: AbortSignal) => {
    const previous = cache.current?.key===key ? cache.current.detail : undefined
    const options = {signal,timeout:readTimeout}
    let detail: SurveyDetail | undefined
    if (watch && previous?.job?.active) {
      try {
        const job = (await api.get<Job>('/jobs/'+previous.job._id,options)).data
        if (job.active) detail={...previous,job}
      } catch(err) {
        if (!isAxiosError(err)||err.response?.status!==404) throw err
      }
    }
    detail ??= (await api.get<SurveyDetail>(path,options)).data
    if (!signal.aborted) cache.current={key,detail}
    return detail
  },[key,path,watch])
  const state=useData(key,watch?1800:0,fetchDetail)
  return {...state,reload:()=>{cache.current=null;state.reload()}}
}

const treeStageLabels: Record<string,string> = {
  'image preprocessing':'Image preprocessing',
  'crown detection':'Crown detection',
  'species classification':'Species classification',
  'ambiguous species verification':'Selective verification',
  'preparing results':'Preparing results',
}

export function SurveyPage({user}: {user:User}) {
  const {id,step}=useParams()
  const path='/surveys/'+id
  const current=step||'results'
  const supervisor=user.role==='supervisor'
  const {data,error,reload}=useSurveyDetail(path,current)
  const destination=supervisor?'/history':'/reviews'
  if(!data||data.survey._id!==id)return <>
    <Header title="Survey"/>
    <Panel title="Survey record"><Pending error={error==='Not Found'?'This survey could not be found.':error} retry={reload}/>
      <Link className="table-link" to={destination}><ArrowLeft size={16}/> Back to surveys</Link></Panel>
  </>
  if(!(supervisor?['upload','progress','results','review']:['results','review','decision']).includes(current))return <Navigate to={path+'/results'} replace/>
  const {survey:s,job}=data
  const tabs=supervisor?[['upload','Upload images'],['progress','Analysis progress'],['results','AI results'],['review','Review & send']]:[['results','Survey evidence'],['review','Survey review'],['decision','Harvest decision']]
  const titles: Record<string,string>={upload:'Upload Survey Images',progress:'AI Analysis in Progress',results:'AI Analysis Results',
    review:supervisor?'Review & Send to Manager':'Survey Review',decision:s.state==='approved'?'Approved Harvest Plan':'Harvest Decision'}
  const descriptions: Record<string,string>={upload:'Upload top-view and close-view images for one survey.',
    progress:'Follow the image checks for this survey.',results:'Review the findings from your uploaded images.',
    review:supervisor?'Check the findings, add notes, and send the harvest request for approval.':'Review the survey results sent by the supervisor.',
    decision:'Review the harvest request and record the decision.'}
  const tree=data.results.find(result=>result.kind==='tree'&&liveResult(result)&&result.analysis_status==='completed')
  const percent=job?.total?Math.round(100*job.done/job.total):0
  const review=current==='review'||current==='decision'&&!supervisor
  return <>
    <Header title={titles[current]||titles.results} intro={descriptions[current]||descriptions.results} action={<Badge value={s.state}/>}/>
    <div className="survey-context"><Link className="table-link" to={destination}><ArrowLeft size={15}/> Surveys</Link><span>{s.area_name} · {s.section} · {prettyDate(s.survey_date)}</span></div>
    {error&&<Pending error={error} retry={reload}/>}
    {current==='results'&&job?.active&&<p className="callout" role="status">Analysis is in progress. {supervisor&&<Link to={path+'/progress'}>View analysis progress</Link>}</p>}
    {s.source==='seeded'&&<p className="callout">Demonstration survey</p>}
    {s.manager_notes&&supervisor&&<p className="callout">Manager note · {s.manager_notes}</p>}
    <nav className="tabs workflow-tabs" aria-label="Survey workflow">{tabs.map(([stepKey,name])=><NavLink className={current===stepKey?'active':''} key={stepKey} to={path+'/'+stepKey}>{name}</NavLink>)}</nav>
    {review&&<MetricCards items={[
      {icon:MapPin,name:'Area',value:s.area_name},
      {icon:CalendarDays,name:s.plan&&current==='decision'?'Harvest Date':current==='decision'?'Proposed Date':'Survey Date',value:prettyDate(current==='decision'?(s.plan?.approved_date||s.review.proposed_date):s.survey_date)},
      {icon:Sprout,name:'Trees Counted in Latest Live Scan',value:tree?.record?.total_tree_count??'—',tone:'green'},
      {icon:ShoppingBasket,name:'Selected Bunches',value:s.review.candidate_ids?.length??0,tone:'green'},
    ]}/>}
    {current==='upload'&&supervisor?<UploadStage key={s._id} detail={data} reload={reload}/>:
    current==='progress'&&supervisor?<div className="dashboard-grid plan-grid"><Panel title="Image Checks">
      {job?<div className="progress-card"><div className="progress-icon">{job.kind==='tree'?<Sprout size={29}/>:<Camera size={29}/>}</div>
      {job.kind==='tree'?
        job.active&&job.tree_stage&&treeStageLabels[job.tree_stage]&&<p role="status">{treeStageLabels[job.tree_stage]}</p>:
        <div className="progress-ring" role="progressbar" aria-label="Analysis progress" aria-valuenow={percent} style={{'--progress':percent+'%'} as CSSProperties}><span><strong>{percent}%</strong></span></div>}
      <Badge value={job.status}/><p>{job.done} of {job.total} processed · {job.failed} failed</p>
      {!job.active&&<Link className="button" to={path+'/results?view='+job.kind}>Open results</Link>}</div>:<Empty>No analysis has been started. <Link to={path+'/upload'}>Upload images</Link></Empty>}
    </Panel><Panel title="Survey Info"><dl className="facts"><div><dt>Area</dt><dd>{s.area_name}</dd></div><div><dt>Section</dt><dd>{s.section}</dd></div>
        <div><dt>Supervisor</dt><dd>{s.supervisor_name}</dd></div><div><dt>Survey date</dt><dd>{prettyDate(s.survey_date)}</dd></div><div><dt>Images</dt><dd>{s.images.length} files</dd></div>
      </dl></Panel></div>:review?<ReviewStage key={s._id+current} detail={data} user={user} decision={current==='decision'} reload={reload}/>:
    <Findings key={s._id} detail={data} canRun={supervisor}/>}
    {s.history.length>0&&<details className="panel"><summary>Survey history</summary><ul className="timeline">{s.history.map((h,i)=><li key={i}><strong>{label(h.action)}</strong> · {h.user} · {prettyDate(h.at)}{h.notes&&<p>{h.notes}</p>}</li>)}</ul></details>}
  </>
}
