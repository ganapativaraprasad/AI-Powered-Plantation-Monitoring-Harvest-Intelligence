import { t, isTelugu } from './language'
import { useEffect, useId, useState, type FormEvent, type InputHTMLAttributes, type ReactNode } from 'react'
import { Link } from 'react-router-dom'
import { AlertTriangle, ArrowRight, Eye, EyeOff, Inbox, LoaderCircle, type LucideIcon } from 'lucide-react'
import { api, errorMessage, readTimeout } from './api'
import type { EditEvent, ImageRecord } from './types'
import { ModalDialog } from './popups'

export const label = (x?: string | null) => x ? t(x.replaceAll('_', ' ').replace(/^./, c => c.toUpperCase())) : t('Unknown')
const teDate = new Intl.DateTimeFormat('te-IN',{day:'numeric',month:'short',year:'numeric',timeZone:'UTC'})
const dateFormatter = new Intl.DateTimeFormat('en-IN',{day:'numeric',month:'short',year:'numeric',timeZone:'UTC'})
export function prettyDate(value?: string | null) {
  const date = value ? new Date(value) : null
  return date && !Number.isNaN(date.valueOf()) ? (isTelugu()?teDate:dateFormatter).format(date) : '—'
}
export const today = () => new Date().toLocaleDateString('en-CA')
export const isEditable = (state: string) => ['draft','recheck'].includes(state)

export function PasswordField({label:title,id,...props}:Omit<InputHTMLAttributes<HTMLInputElement>,'type'> & {label:string}) {
  const [visible,setVisible]=useState(false)
  const generatedId=useId()
  const inputId=id||generatedId
  return <div className="password-field">
    <label htmlFor={inputId}>{t(title)}</label>
    <div className="password-control">
      <input {...props} id={inputId} type={visible?'text':'password'} spellCheck={false} autoCapitalize="none"/>
      <button className="icon-button" type="button" aria-controls={inputId} aria-label={t(visible?'Hide password':'Show password')}
        onClick={()=>setVisible(value=>!value)}>{visible?<EyeOff size={17}/>:<Eye size={17}/>}</button>
    </div>
  </div>
}

type RequestState<T> = {path: string; data?: T; error?: string}
type DataLoader<T> = (path: string, signal: AbortSignal) => Promise<T>

async function getData<T>(path: string, signal: AbortSignal) {
  return (await api.get<T>(path,{signal,timeout:readTimeout})).data
}

export function useData<T>(path: string, interval = 0, fetchData: DataLoader<T> = getData) {
  const [state, setState] = useState<RequestState<T>>()
  const [version, setVersion] = useState(0)
  useEffect(() => {
    if(!path)return
    const controller = new AbortController()
    let busy = false
    async function load() {
      if (busy) return
      busy = true
      try {
        const data = await fetchData(path, controller.signal)
        if (!controller.signal.aborted) setState({path, data})
      } catch (err) {
        if (!controller.signal.aborted) {
          setState(previous => ({path, data:previous?.path===path?previous.data:undefined,error:errorMessage(err)}))
        }
      } finally { busy = false }
    }
    void load()
    const timer = interval ? window.setInterval(load, interval) : 0
    return () => { controller.abort(); if (timer) clearInterval(timer) }
  }, [path, version, interval, fetchData])
  const current = state?.path === path ? state : undefined
  return {...current, reload: () => setVersion(v => v+1)}
}
export function Badge({value}: {value: string}) {
  const tone = ['active','approved','completed','ready','good','yes','healthy'].includes(value.toLowerCase()) ? 'positive'
    : ['supervisor_review','submitted','recheck','requires_inspection','partial','running','mock','potentially_ready','average','ok','pending'].includes(value) ? 'attention'
    : ['failed','rejected','interrupted'].includes(value) ? 'danger' : 'neutral'
  return <span className={'badge '+tone}>{label(value)}</span>
}
export function Empty({children}: {children: ReactNode}) {
  return <div className="empty"><Inbox size={24}/><p>{children}</p></div>
}
export function Pending({error, retry}: {error?: string; retry?: () => void}) {
  return error ? <div role="alert" className="alert request-error"><AlertTriangle size={18}/><span>{t(error)}</span>{retry&&<button className="button secondary" onClick={retry}>{t("Try again")}</button>}</div>
    : <div className="empty" aria-live="polite"><LoaderCircle className="spin" size={23}/> {t("Loading…")}</div>
}
export function Header({title, intro, action}: {title: string; intro?: string; action?: ReactNode}) {
  return <div className="page-heading"><div><h1>{t(title)}</h1>{intro && <p>{t(intro)}</p>}</div>{action}</div>
}
export function LinkButton({to, children}: {to: string; children: ReactNode}) {
  return <Link to={to} className="button">{children}<ArrowRight size={16}/></Link>
}
export function Panel({title, children, sub}: {title: string; children: ReactNode; sub?: string}) {
  return <section className="panel"><div className="panel-title"><h2>{t(title)}</h2>{sub && <p>{t(sub)}</p>}</div>{children}</section>
}
export function RecordTableRow({children,onOpen}:{children:ReactNode;onOpen?:()=>void}) {
  return <tr className={onOpen?'record-row':undefined} onClick={onOpen?event=>{
    const target=event.target
    if(event.defaultPrevented||!(target instanceof Element)||
      target.closest('a, button, input, select, textarea, label, summary, [role="button"], [contenteditable], form')||
      window.getSelection()?.toString())return
    onOpen()
  }:undefined}>{children}</tr>
}

export function RecordDialog({title,onClose,children}:{title:string;onClose:()=>void;children:ReactNode}) {
  return <ModalDialog title={title} className="record-dialog" onClose={onClose} footer={
    <button type="button" className="button secondary" onClick={onClose}>{t('Close details')}</button>
  }>{children}</ModalDialog>
}

export function EditDialog({title,onClose,onSave,children}:{title:string;onClose:()=>void;onSave:(fields:FormData)=>Promise<void>;children:ReactNode}) {
  const id=useId()
  const [busy,setBusy]=useState(false)
  const [error,setError]=useState('')
  async function submit(event:FormEvent<HTMLFormElement>) {
    event.preventDefault()
    if(busy)return
    const fields=new FormData(event.currentTarget)
    setBusy(true);setError('')
    try {await onSave(fields);onClose()}
    catch(err){setError(errorMessage(err))}
    finally{setBusy(false)}
  }
  const close=()=>{if(!busy)onClose()}
  return <ModalDialog title={title} className="record-dialog" onClose={close} footer={<>
    <button className="button secondary" type="button" disabled={busy} onClick={close}>{t('Cancel')}</button>
    <button className="button" type="submit" form={id} disabled={busy}>{t('Save changes')}</button>
  </>}><form className="form" id={id} onSubmit={submit}>
    {children}
    {error&&<p className="alert" role="alert">{error}</p>}
  </form></ModalDialog>
}

const editLabels:Record<string,string>={name:'Name',email:'Email Address',mobile:'Mobile Number',address:'Residential Address',
  language:'Preferred Language',postal_code:'Postal Code',planted:'Planting date or year',description:'Farm Description',
  staff_code:'Staff code',job_title:'Job title',work_phone:'Work phone',base_district:'Base district',start_date:'Start date',
  land_area:'Land Area',land_unit:'Land Area Unit',crop_type:'Crop Type',plantation_type:'Plantation Type',estimated_count:'Estimated Tree Count'}

export function EditHistory({entries}:{entries?:EditEvent[]}) {
  if(!entries?.length)return null
  return <details className="panel"><summary>{t('Recent edits')}</summary><ul className="timeline">{entries.map((event,index)=><li key={event.at+index}>
    <strong>{event.user_name}</strong> · {prettyDate(event.at)}<p>{event.fields.map(field=>editLabels[field]?t(editLabels[field]):label(field)).join(', ')}</p>
  </li>)}</ul></details>
}

export function Thumb({survey, image}: {survey: string; image: ImageRecord}) {
  const [url,setUrl] = useState('')
  const [error,setError] = useState(false)
  useEffect(() => {
    const controller = new AbortController()
    let object = ''
    api.get('/surveys/'+survey+'/images/'+image._id,{responseType:'blob',signal:controller.signal}).then(({data})=>{
      if(!controller.signal.aborted){object=URL.createObjectURL(data);setUrl(object);setError(false)}
    }).catch(()=>{if(!controller.signal.aborted)setError(true)})
    return ()=>{controller.abort();if(object)URL.revokeObjectURL(object)}
  },[survey,image._id])
  return url ? <a href={url} target="_blank" rel="noreferrer" title={t("Open original image")}><img className="thumb" src={url} alt={image.name}/></a>
    : <div className="thumb placeholder">{error ? t('Preview unavailable') : t('Loading preview')}</div>
}

export type Metric = {icon: LucideIcon; name: string; value: string | number; tone?: 'green' | 'amber'; hint?: string}

export function MetricCards({items}: {items: Metric[]}) {
  return <div className="stats metric-cards">{items.map(({icon:Icon,name,value,tone,hint})=>
    <article key={name} className="stat" title={hint&&t(hint)}><span className={'stat-icon '+(tone||'')}><Icon size={23}/></span>
      <div><span>{t(name)}</span><strong className={value==='Not evaluated'?'unevaluated':undefined}>{typeof value==='number'?value.toLocaleString('en-IN'):t(value)}</strong></div></article>)}</div>
}
