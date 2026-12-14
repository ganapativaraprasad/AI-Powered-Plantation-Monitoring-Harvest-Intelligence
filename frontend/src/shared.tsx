import { useEffect, useState, type ReactNode } from 'react'
import { Link } from 'react-router-dom'
import { AlertTriangle, ArrowRight, Inbox, LoaderCircle, type LucideIcon } from 'lucide-react'
import { api, errorMessage } from './api'
import type { ImageRecord } from './types'

export const label = (x?: string | null) => x ? x.replaceAll('_', ' ').replace(/^./, c => c.toUpperCase()) : 'Unknown'
export const prettyDate = (x?: string | null) => x ? new Intl.DateTimeFormat('en-IN',{day:'numeric',month:'short',year:'numeric',timeZone:'UTC'}).format(new Date(x)) : '—'
export const today = () => new Date().toLocaleDateString('en-CA')
export const isEditable = (state: string) => ['draft','recheck'].includes(state)

export function useData<T>(path: string, interval = 0) {
  const [data, setData] = useState<T>()
  const [error, setError] = useState('')
  const [version, setVersion] = useState(0)
  useEffect(() => {
    let live = true
    const load = () => api.get<T>(path).then(({ data }) => { if (live) { setData(data); setError('') } })
      .catch(err => { if (live) setError(errorMessage(err)) })
    void load()
    const timer = interval ? window.setInterval(load, interval) : 0
    return () => { live = false; if (timer) clearInterval(timer) }
  }, [path, version, interval])
  return { data, error, reload: () => setVersion(v => v+1) }
}
export function Badge({value}: {value: string}) {
  const tone = ['approved','completed','ready','good','yes','healthy'].includes(value.toLowerCase()) ? 'positive'
    : ['submitted','recheck','requires_inspection','partial','running','mock','potentially_ready','average','ok','pending'].includes(value) ? 'attention'
    : ['failed','rejected','interrupted'].includes(value) ? 'danger' : 'neutral'
  return <span className={'badge '+tone}>{label(value)}</span>
}
export function Empty({children}: {children: ReactNode}) {
  return <div className="empty"><Inbox size={24}/><p>{children}</p></div>
}
export function Pending({error}: {error?: string}) {
  return error ? <div role="alert" className="alert"><AlertTriangle size={18}/>{error}</div>
    : <div className="empty" aria-live="polite"><LoaderCircle className="spin" size={23}/> Loading…</div>
}
export function Header({title, intro, action}: {title: string; intro?: string; action?: ReactNode}) {
  return <div className="page-heading"><div><h1>{title}</h1>{intro && <p>{intro}</p>}</div>{action}</div>
}
export function LinkButton({to, children}: {to: string; children: ReactNode}) {
  return <Link to={to} className="button">{children}<ArrowRight size={16}/></Link>
}
export function Panel({title, children, sub}: {title: string; children: ReactNode; sub?: string}) {
  return <section className="panel"><div className="panel-title"><h2>{title}</h2>{sub && <p>{sub}</p>}</div>{children}</section>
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
  return url ? <a href={url} target="_blank" rel="noreferrer" title="Open original image"><img className="thumb" src={url} alt={image.name}/></a>
    : <div className="thumb placeholder">{error ? 'Preview unavailable' : 'Loading preview'}</div>
}

export type Metric = {icon: LucideIcon; name: string; value: string | number; tone?: 'green' | 'amber'; hint?: string}

export function MetricCards({items}: {items: Metric[]}) {
  return <div className="stats metric-cards">{items.map(({icon:Icon,name,value,tone,hint})=>
    <article key={name} className="stat" title={hint}><span className={'stat-icon '+(tone||'')}><Icon size={23}/></span>
      <div><span>{name}</span><strong>{typeof value==='number'?value.toLocaleString('en-IN'):value}</strong></div></article>)}</div>
}
