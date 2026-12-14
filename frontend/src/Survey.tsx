import { useEffect, useState, type FormEvent } from 'react'
import { Link, NavLink, useNavigate, useParams } from 'react-router-dom'
import { Camera, CircleAlert, CloudUpload, Sprout, X } from 'lucide-react'
import { api, errorMessage, type User } from './api'
import { Badge, Empty, Header, Panel, Pending, Thumb, isEditable, label, prettyDate, useData } from './shared'
import type { Area, FruitRecord, ImageRecord, Result, SurveyDetail } from './types'
import { SectionMap } from './Dashboard'

type Config = {model: string; mode: string; customization: string; verify: boolean; verification_model?: string; crop_mode: string; roi?: number[]; isolate_roi?: boolean; harvest_context?: Record<string,unknown>}
const initialConfig: Config = {model:'',mode:'batch',customization:'Research-Enhanced Gemini',verify:true,crop_mode:'Off'}
const fileExports = (record: unknown, name: string) => {
  const href=URL.createObjectURL(new Blob([JSON.stringify(record,null,2)],{type:'application/json'}))
  const link=document.createElement('a');link.href=href;link.download=name;link.click();setTimeout(()=>URL.revokeObjectURL(href),1000)
}
export function FruitCards({record}: {record: FruitRecord}) {
  const a=record.assessment||{}, intel=record.fruit_intelligence||{}, h=intel.harvest_time||{}
  const horizon=h.status==='not_applicable'?'Not applicable':h.estimated_days_min!=null
    ? `${h.estimated_days_min}–${h.estimated_days_max??h.estimated_days_min} days${h.conditional_on_attachment?' (conditional on attachment)':''}`
    : h.broad_horizon? h.broad_horizon+(h.conditional_on_attachment?' (conditional on attachment)':''):'Insufficient evidence to estimate'
  const fruit = [['Identification',a.fruit_identification],['Condition',intel.fruit_condition],['Development',a.development_stage],
    ['Maturity',record.validated_maturity],['Visible health',a.visible_fruit_health],['Severity',a.severity],
    ['Disease symptoms',a.disease_symptoms],['Suspected disease',a.suspected_disease],['Pest damage',a.pest_damage],
    ['Physical damage',a.physical_damage],['Fruitlet detachment',record.validated_detachment],['Ripening',a.ripening_condition],['Seed health',record.validated_kernel_health]]
  const harvest = [['Harvest status',record.validated_harvest_status],['Readiness',record.harvest_disposition],['Time to harvest',horizon],
    ['Suggested date',prettyDate(h.suggested_harvest_date)],['Suggested window',h.harvest_window_start?`${prettyDate(h.harvest_window_start)} – ${prettyDate(h.harvest_window_end)}`:(h.status==='not_applicable'?'Not applicable':'—')],
    ['Reinspection',prettyDate(h.recommended_reinspection_date)],['Recommended action',a.recommended_harvest_action==='unknown'?a.recommendations?.[0]:a.recommended_harvest_action]]
  const facts=(fields: (string|undefined)[][])=><dl className="facts">{fields.map(([key,val])=><div key={key}><dt>{key}</dt><dd>{label(val)}</dd></div>)}</dl>
  return <>
    <div className="dashboard-grid results-grid">
      <Panel title="Fruit Details">{facts(fruit)}</Panel><Panel title="Harvest Details">{facts(harvest)}
      {h.harvest_estimation_limitations?.length?<p className="muted">{h.harvest_estimation_limitations[0]}</p>:null}</Panel>
    </div>
    {(intel.attention_required||record.requires_review)&&<p className="callout"><CircleAlert size={18}/> Expert review is required for this result.</p>}
    {record.validated_cavity_summary&&<p className="muted">{record.validated_cavity_summary}</p>}
    <details><summary>Observations, evidence and recommendations</summary><ul>{[...(a.detailed_observations||[]),...(a.recommendations||[]),...(record.flags||[])].map((line,i)=><li key={i}>{line}</li>)}</ul></details>
  </>
}
function Findings({results, images, id}: {results: Result[]; images: ImageRecord[]; id: string}) {
  if(!results.length) return <Empty>Analysis results will appear here after the survey runs.</Empty>
  const latestCounts = new Map<string,Result>()
  for(const result of results) if(result.kind==='tree'&&result.analysis_status==='completed'&&!latestCounts.has(result.image_ids[0]||result._id))
    latestCounts.set(result.image_ids[0]||result._id,result)
  const counts=[...latestCounts.values()]
  return <div className="stack">
    {counts.length>1&&<Panel title="Top-view survey summary"><p>{counts.length} image results · {counts.reduce((n,r)=>n+(r.record?.total_tree_count||0),0)} combined per-image detections{counts.some(r=>r.record?.is_mock)?' · includes mock counts':''}</p><p className="muted">Overlapping views can contain the same trees.</p></Panel>}
    {results.map(r=><section key={r._id} className="finding">
    <div className="row-between"><h2>{r.kind==='tree'?'Top-view result':r.record?.filename||'Close-view result'}</h2><Badge value={r.source==='mock'?'mock':r.source==='seeded'?'Demo record':r.analysis_status}/></div>
    {r.error?<p className="alert">{r.error}</p>:r.kind==='tree'?<div className="tree-result"><strong>{r.record?.total_tree_count??'—'}</strong><span>Palm trees{r.record?.is_mock?' · simulated result':''}</span><p>{r.record?.annotated_image_url?<a href={r.record.annotated_image_url}>Open annotated view</a>:'Annotated view becomes available through the counting provider.'}</p></div>
    :r.record?.individual_bunches?.length?r.record.individual_bunches.map((child,index)=><section key={index}><h3>Bunch {index+1}</h3><FruitCards record={child}/></section>):r.record?<FruitCards record={r.record}/>:null}
    <div className="image-rail">{images.filter(i=>r.image_ids.includes(i._id)).map(i=><Thumb key={i._id} image={i} survey={id}/>)}</div>
    <details><summary>{r.kind==='fruit'?'Gemini diagnostics and raw JSON':'Provider response'}</summary>
      {r.kind==='fruit'&&r.record&&<p>Requested {r.record.options?.model||'—'} · Serving {r.record.serving_model||'Unavailable'} · Prompt {r.record.prompt_version||'—'} · {r.record.customization_method||r.source} · {r.record.analysis_mode||'—'}</p>}
      <p className="muted">Result ID · {r._id}</p><button className="button secondary" onClick={()=>fileExports(r,r._id+'.json')}>Download JSON</button>
      <pre>{JSON.stringify(r.record||{},null,2)}</pre></details>
  </section>)}</div>
}
function UploadStage({detail,reload}: {detail: SurveyDetail;reload:()=>void}) {
  const s=detail.survey
  const {data: models,error:modelError}=useData<{default: string; models:{id:string;name:string}[]}>('/fruit/models')
  const [date,setDate]=useState(s.survey_date)
  const [config,setConfig]=useState<Config>(initialConfig)
  const [selected,setSelected]=useState<string[]>([])
  const [progress,setProgress]=useState(0)
  const [busy,setBusy]=useState(false)
  const [notice,setNotice]=useState('')
  const [confirmed,setConfirmed]=useState(false)
  const [showConfig,setShowConfig]=useState(false)
  const [availability,setAvailability]=useState("")
  const [drag,setDrag]=useState('')
  const nav=useNavigate()
  const locked=!isEditable(s.state)||!!detail.job?.active
  useEffect(()=>{if(models&&!config.model)setConfig(c=>({...c,model:models.default}))},[models,config.model])
  const attempted = new Map<string, Result>()
  for (const row of detail.results) for (const key of row.image_ids) if(!attempted.has(key)) attempted.set(key,row)
  async function upload(files: FileList|null, view:'top'|'close') {
    if(!files||locked||busy)return
    const names=[]
    const fileList=Array.from(files)
    setBusy(true);setProgress(0);setNotice('')
    for (const [index,file] of fileList.entries()) {
      try {
        const form=new FormData();form.append('image',file);form.append('view',view);if(date)form.append('captured_on',date)
        await api.post('/surveys/'+s._id+'/images',form,{onUploadProgress:e=>setProgress((index+(e.progress??0))/fileList.length)})
      }catch(err){names.push(file.name+' · '+errorMessage(err))}
      setProgress((index+1)/fileList.length)
    }
    setBusy(false);setNotice(names.length?names.join(' / '):'Images uploaded.');reload()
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
    if(view==='close'&&!retry&&config.mode==='multiview'&&(!confirmed||chosen.length<2)){
      setNotice('Select at least two photos of the same bunch and confirm the grouping.');return
    }
    const mode=retry?'single':config.mode
    setBusy(true);setNotice('')
    try {
      const path=view==='top'?'/tree-count/analyze':mode==='single'?'/fruit/analyze':mode==='multiview'?'/fruit/analyze-multiview':'/fruit/analyze-batch'
      await api.post(path,{...config,model:config.model||undefined,survey_id:s._id,image_ids:ids,mode})
      nav('/surveys/'+s._id+'/progress')
    } catch(err) { setNotice(errorMessage(err));reload() } finally{setBusy(false)}
  }
  return <>
    <div className="row-between"><label>Image capture date<input type="date" value={date} onChange={e=>setDate(e.target.value)}/></label>
      <button className="button secondary" onClick={()=>setShowConfig(v=>!v)}>{showConfig?'Hide':'Show'} Gemini settings</button></div>
    {showConfig&&<Panel title="Gemini settings"><div className="form two">
      {modelError&&<p className="alert">{modelError}</p>}
      <label>Model<select value={config.model} onChange={e=>setConfig(c=>({...c,model:e.target.value}))}>{models?.models.map(m=><option value={m.id} key={m.id}>{m.name}</option>)}</select></label>
      <button className="button secondary" onClick={async()=>{setAvailability("Checking…");try{const {data}=await api.get<{models:{available:boolean}[]}>("/fruit/models?check=true");setAvailability(data.models.filter(m=>m.available).length+" models listed for this account.")}catch(err){setAvailability(errorMessage(err))}}}>Check Gemini access</button>{availability&&<p className="muted" role="status">{availability}</p>}
      <label>Analysis mode<select value={config.mode} onChange={e=>{setConfirmed(false);setConfig(c=>({...c,mode:e.target.value}))}}>
        <option value="batch">Independent images</option><option value="single">Single image</option><option value="multiview">Same bunch, multiple views</option></select></label>
      <label>Customization<select value={config.customization} onChange={e=>setConfig(c=>({...c,customization:e.target.value}))}>{['Standard Gemini','Research-Enhanced Gemini','Few-Shot Gemini'].map(m=><option key={m}>{m}</option>)}</select></label>
      <label>Crop inspection<select value={config.crop_mode} onChange={e=>setConfig(c=>({...c,crop_mode:e.target.value,roi:[20,20,80,80],isolate_roi:false}))}>{['Off','Selected region','Overlapping regions'].map(m=><option key={m}>{m}</option>)}</select></label>
      {config.crop_mode==='Selected region'&&['Left %','Top %','Right %','Bottom %'].map((title,i)=><label key={title}>{title}<input type="number" min={0} max={100} value={config.roi?.[i]??0} onChange={e=>setConfig(c=>({...c,roi:(c.roi||[20,20,80,80]).map((val,n)=>n===i?Number(e.target.value):val)}))}/></label>)}
      {config.crop_mode==="Selected region"&&<label className="check"><input type="checkbox" checked={!!config.isolate_roi} onChange={e=>setConfig(c=>({...c,isolate_roi:e.target.checked}))}/> Analyze only this bunch region</label>}
      <label className="check"><input type="checkbox" checked={config.verify} onChange={e=>setConfig(c=>({...c,verify:e.target.checked}))}/> Independent verification</label>
      {config.verify&&<label>Verification model<select value={config.verification_model||''} onChange={e=>setConfig(c=>({...c,verification_model:e.target.value||undefined}))}><option value="">Use primary model</option>{models?.models.map(m=><option value={m.id} key={m.id}>{m.name}</option>)}</select></label>}
      {config.mode==='multiview'&&<label className="check"><input type="checkbox" checked={confirmed} onChange={e=>setConfirmed(e.target.checked)}/> Selected close views show the same bunch</label>}
    </div><details><summary>Verified field timing inputs</summary><div className="form two timing-form">
      <label>Duration anchor<select value={String(config.harvest_context?.duration_anchor||'')} onChange={e=>setConfig(c=>({...c,harvest_context:{...c.harvest_context,duration_anchor:e.target.value||null}}))}><option value="">No verified timing rule</option><option value="flowering">Flowering</option><option value="pollination">Pollination</option></select></label>
      {(['flowering_date','pollination_date','field_reinspection_date'] as const).map(key=><label key={key}>{label(key)}<input type="date" onChange={e=>setConfig(c=>({...c,harvest_context:{...c.harvest_context,[key]:e.target.value||null}}))}/></label>)}
      {(['duration_min_days','duration_max_days'] as const).map(key=><label key={key}>{label(key)}<input type="number" min={0} onChange={e=>setConfig(c=>({...c,harvest_context:{...c.harvest_context,[key]:e.target.value===''?null:Number(e.target.value)}}))}/></label>)}
      <label>Expert source<input onChange={e=>setConfig(c=>({...c,harvest_context:{...c.harvest_context,expert_source:e.target.value||null}}))}/></label>
      <label className="check"><input type="checkbox" onChange={e=>setConfig(c=>({...c,harvest_context:{...c.harvest_context,expert_confirmed:e.target.checked}}))}/> Expert confirmed the timing rule</label>
    </div></details></Panel>}
    {(busy||notice)&&<div className="callout" role="status">{notice||'Processing…'}{busy&&progress>0&&<progress max={1} value={progress}/>}</div>}
    <div className="dashboard-grid">{(['top','close'] as const).map(view=>{
      const photos=s.images.filter(i=>i.view===view)
      return <Panel key={view} title={view==='top'?'Top View Images':'Close View Images'} sub={view==='top'?'Overhead images for the tree-count provider.':'Oil palm fruit photos for Gemini assessment.'}>
        <label className={'drop '+(drag===view?'drag': '')} onDragOver={e=>{e.preventDefault();setDrag(view)}} onDragLeave={()=>setDrag('')} onDrop={e=>{e.preventDefault();setDrag('');void upload(e.dataTransfer.files,view)}}>
          <CloudUpload size={28}/><strong>Drop images here or browse</strong><span>JPEG, PNG or WebP · 20 MB each</span><input disabled={busy||locked} type="file" multiple accept="image/jpeg,image/png,image/webp" onChange={e=>{void upload(e.target.files,view);e.target.value=''}}/>
        </label>
        <div className="upload-list">{photos.map(item=><div className="upload-row" key={item._id}><Thumb survey={s._id} image={item}/><div><strong>{item.name}</strong><small>{prettyDate(item.captured_on)} · {Math.ceil(item.bytes/1024)} KB</small>
          <label className="check"><input type="checkbox" disabled={locked} checked={selected.includes(item._id)} onChange={e=>setSelected(v=>e.target.checked?[...v,item._id]:v.filter(x=>x!==item._id))}/> Include in selection</label>
          {attempted.get(item._id)?.analysis_status==='failed'&&<button className="text-button" disabled={busy||locked} onClick={()=>void start(view,item._id)}>Retry failed image</button>}</div>
          <button className="icon-button" aria-label={'Remove '+item.name} disabled={locked||busy||attempted.has(item._id)} onClick={()=>void remove(item)}><X size={17}/></button></div>)}</div>
        <button className="button" disabled={busy||locked||!photos.length} onClick={()=>void start(view)}>{view==='top'?'Run tree count':'Analyze fruit images'}</button>
      </Panel>
    })}</div>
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
  async function send(action:string) {
    if(['approve','reject','recheck','submit'].includes(action)&&!window.confirm('Confirm '+label(action).toLowerCase()+' for this survey?'))return
    setBusy(true);setMsg('')
    try {
      await api.post('/surveys/'+s._id+'/decision',{action,notes,candidate_ids:ids,proposed_date:date||null,approved_date:date||null,progress})
      setMsg('Survey updated.');reload()
    }catch(err){setMsg(errorMessage(err))}finally{setBusy(false)}
  }
  const locked=supervisor?!isEditable(s.state)||Boolean(detail.job?.active):s.state!=='submitted'
  const suggested=detail.results.flatMap(r=>((r.record?.individual_bunches?.length?r.record.individual_bunches:r.record?[r.record]:[])))
    .map(r=>r.fruit_intelligence?.harvest_time).filter(t=>t?.harvest_window_start&&t.harvest_window_end)
  return <>
    <div className="dashboard-grid">
      <Panel title={supervisor?'Review summary':'Supervisor findings'}>
        {!supervisor&&<SectionMap area={areas?.find(a=>a._id===s.area_id)} section={s.section}/>}
        {detail.candidates.length>0? detail.candidates.map(c=><div className="candidate" key={c.id}>
          <label className="check"><input type="checkbox" checked={ids.includes(c.id)} disabled={!supervisor||locked} onChange={e=>setIds(v=>e.target.checked?[...v,c.id]:v.filter(x=>x!==c.id))}/>
            <span><strong>{c.label}</strong><small>{label(c.maturity)} · {label(c.readiness)}{c.source==='seeded'?' · Demo':''}</small></span></label>
        </div>):<Empty>No fruit candidates with image analysis are available.</Empty>}
        {!supervisor&&<dl className="facts"><div><dt>Supervisor observations</dt><dd>{s.review.notes||'—'}</dd></div><div><dt>Proposed date</dt><dd>{prettyDate(s.review.proposed_date)}</dd></div>
        <div><dt>AI suggested windows</dt><dd>{suggested.length?suggested.map(t=>prettyDate(t?.harvest_window_start)+' – '+prettyDate(t?.harvest_window_end)).join(' · '):'Insufficient evidence to estimate'}</dd></div></dl>}
      </Panel>
      <Panel title={supervisor?'Supervisor review':s.state==='approved'?'Approved harvest plan':decision?'Decision panel':'Manager review'}>
        {s.state==='approved'&&!supervisor?<div className="form"><p>Approved date <strong>{prettyDate(s.plan?.approved_date)}</strong></p><label>Execution status<select value={progress} onChange={e=>setProgress(e.target.value)}><option value="not_started">Not started</option><option value="in_progress">In progress</option><option value="completed">Completed</option></select></label><button className="button" disabled={busy} onClick={()=>void send('progress')}>Save progress</button></div>:
        <div className="form">
          <label>{supervisor?'Field observations':'Manager comments'}<textarea value={notes} onChange={e=>setNotes(e.target.value)} rows={5} maxLength={3000} disabled={locked}/></label>
          {(supervisor||decision)&&<label>{supervisor?'Proposed harvest date':'Approved harvest date'}<input type="date" value={date} onChange={e=>setDate(e.target.value)} disabled={locked}/></label>}
          {supervisor?<div className="actions"><button className="button secondary" disabled={locked||busy} onClick={()=>void send('save_review')}>Save draft</button><button className="button" disabled={locked||busy} onClick={()=>void send('submit')}>Send to manager</button></div>
            :<div className="actions"><button className="button secondary" disabled={locked||busy} onClick={()=>void send('manager_note')}>Save note</button><button className="button secondary" disabled={locked||busy} onClick={()=>void send('recheck')}>Ask for recheck</button>
              {decision&&<><button className="button" disabled={locked||busy} onClick={()=>void send('approve')}>Approve harvest</button><button className="button danger-button" disabled={locked||busy} onClick={()=>void send('reject')}>Reject request</button></>}</div>}
        </div>}
        {msg&&<p className="callout" role="status">{msg}</p>}
      </Panel>
    </div>
    <Findings results={detail.results} images={s.images} id={s._id}/>
  </>
}
export function SurveyPage({user}: {user:User}) {
  const {id,step}=useParams()
  const path='/surveys/'+id
  const current=step||'results'
  const {data,error,reload}=useData<SurveyDetail>(path,current==='progress'?1400:0)
  if(!data||error||data.survey._id!==id)return <Pending error={error}/>
  const {survey:s,job}=data
  const supervisor=user.role==='supervisor'
  const tabs=supervisor?[['upload','Upload images'],['progress','Analysis progress'],['results','AI results'],['review','Review & send']]:[['results','Survey evidence'],['review','Survey review'],['decision','Harvest decision']]
  return <>
    <div className="breadcrumb"><Link to={supervisor?'/history':'/reviews'}>Surveys</Link><span>/</span>{s.area_name}<span>/</span>Section {s.section}</div>
    <Header title={s.area_name} intro={`Section ${s.section} · ${prettyDate(s.survey_date)} · ${s.supervisor_name}`} action={<Badge value={s.state}/>}/>
    {s.source==='seeded'&&<p className="callout">Demonstration survey</p>}
    {s.manager_notes&&supervisor&&<p className="callout">Manager note · {s.manager_notes}</p>}
    <nav className="tabs" aria-label="Survey workflow">{tabs.map(([stepKey,name])=><NavLink className={current===stepKey?'active':''} key={stepKey} to={path+'/'+stepKey}>{name}</NavLink>)}</nav>
    {current==='upload'&&supervisor?<UploadStage key={s._id} detail={data} reload={reload}/>:
    current==='progress'&&supervisor?<Panel title="AI analysis progress" sub="Progress is based on completed image groups.">
      {job?<div className="progress-card"><div className="progress-icon">{job.kind==='tree'?<Sprout size={29}/>:<Camera size={29}/>}</div>
      <Badge value={job.status}/><strong>{job.done} / {job.total}</strong><progress max={job.total} value={job.done}/><p>{job.failed} failed · {job.total-job.done} remaining</p>
      {!job.active&&<Link className="button" to={path+'/results'}>Open results</Link>}</div>:<Empty>No analysis has been started. <Link to={path+'/upload'}>Upload images</Link></Empty>}
    </Panel>:current==='review'||current==='decision'&&!supervisor?<ReviewStage key={s._id+current} detail={data} user={user} decision={current==='decision'} reload={reload}/>:
    <Findings results={data.results} images={s.images} id={s._id}/>}
    {s.history.length>0&&<Panel title="Survey history"><ul className="timeline">{s.history.map((h,i)=><li key={i}><strong>{label(h.action)}</strong> · {h.user} · {prettyDate(h.at)}{h.notes&&<p>{h.notes}</p>}</li>)}</ul></Panel>}
  </>
}
