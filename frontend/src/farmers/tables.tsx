import { useEffect, useId, useRef, useState, type ReactNode } from 'react'
import { ArrowDown, ArrowDownUp, ArrowUp, ChevronLeft, ChevronRight, ListFilter, Search } from 'lucide-react'
import { Link, useNavigate, useSearchParams, type To } from 'react-router-dom'
import { t } from '../language'
import { api, readTimeout } from '../api'
import { Badge, Empty, Pending, RecordTableRow, useData } from '../shared'
import type { EditEvent, ImageRecord, Result, Survey } from '../types'
import { ModalDialog, ScreenPopover } from '../popups'

export type Page<T> = { items: T[]; total: number }
export type RecordRow = { _id: string }
export type Filters = Record<string, string>
export type Farmer = RecordRow & {name:string; mobile:string; email:string; language:string; state:string; district:string;
  mandal:string; village:string; address:string; postal_code:string; status:string; registered_name:string; registered_by:string;
  registered_date:string; updated_at:string; updated_by:string; account_active:boolean; username?:string; photo_id?:string;
  farm_count:number; land_acres:number; last_actual_date?:string; days_since?:number;
  can_edit_profile?:boolean;profile_version?:number;profile_history?:EditEvent[]}
export type Section = RecordRow & {name:string; area?:number; status:string}
export type Farm = RecordRow & {name:string; farmer_id:string; farmer_name:string; state:string; district:string; mandal:string;
  village:string; land_area:number; land_unit:string; crop_type:string; plantation_type:string; planted?:string;
  estimated_count?:number; latitude?:number; longitude?:number; description?:string; status:string; sections:Section[];
  boundary?:{type:'Polygon';coordinates:[number,number][][]}; boundary_source?:string; boundary_version?:number;
  last_survey_date?:string; last_actual_date?:string; days_since?:number; verified_count?:{count:number};
  metadata_version?:number;edit_history?:EditEvent[]}
export type Summary = {farms:number; active_farms:number; land_acres:number; completed_count:number; last_actual_date?:string;
  verified_count?:{count:number; survey_id:string}; surveys:number; active_surveys:number; pending_supervisor:number;
  active_plans:number; upcoming:number}
export type FarmerDetail = {farmer:Farmer; summary:Summary; recent:(Result & {survey_id:string})[]}
export type Harvest = RecordRow & {farm_id:string; farm_name:string; section?:string; section_id?:string; survey_id?:string;
  source:string; status:string; previous_actual_date?:string; proposed_date?:string; approved_date?:string; actual_date?:string;
  interval?:number; quantity?:number; unit?:string; notes?:string; event_reference?:string}
export type HistoryMetrics = {days_since?:number; average_interval?:number; median_interval?:number; previous_actual_date?:string}
export type HarvestPage = Page<Harvest> & {summary:{completed_count:number; quantity_kg:number; last_actual_date?:string; upcoming:number; due_for_inspection:number};
  farm_metrics:Record<string,HistoryMetrics>; section_metrics:Record<string,HistoryMetrics>}
export type FarmSurvey = Survey & {created_by_name?:string; analysis_status?:string; image_count?:number}
export type ImageRow = RecordRow & {image:ImageRecord & {uploaded_at?:string; uploader_name?:string}; survey_id:string; analysis_status:string; annotation?:string}

type Column<T> = {label:string; key?:string; numeric?:boolean; value:(row:T)=>ReactNode}
export const fmt = (value?:number|null) => value == null ? '—' : new Intl.NumberFormat('en-IN', {maximumFractionDigits:2}).format(value)

export function Bread({items}:{items:[string,string?][]}) {
  return <nav className="farmer-breadcrumb" aria-label={t('Breadcrumb')}>
    {items.map(([name,path],i)=><span key={i}>{i>0&&<span aria-hidden="true"> / </span>}{path?<Link to={path}>{t(name)}</Link>:<span aria-current="page">{t(name)}</span>}</span>)}
  </nav>
}

export function Facts({items}:{items:[string,ReactNode][]}) {
  return <dl className="facts registry-facts">{items.map(([key,value])=><div key={key}><dt>{t(key)}</dt><dd>{value??'—'}</dd></div>)}</dl>
}

export function Indicators({items}:{items:[string,ReactNode][]}) {
  return <div className="registry-indicators">{items.map(([key,value])=><div key={key}><span>{t(key)}</span><strong>{value??'—'}</strong></div>)}</div>
}

export function Table<T extends RecordRow>({columns,items,onSort,sort,direction,rowTo,rowState,onOpenRow}:{
  columns:Column<T>[];items:T[];onSort?:(key:string)=>void;sort?:string;direction?:string;
  rowTo?:(row:T)=>To;rowState?:unknown;onOpenRow?:(row:T)=>void
}) {
  const navigate=useNavigate()
  if(!items.length)return <Empty>{t('No matching records.')}</Empty>
  return <div className="table-wrap registry-table" role="region" aria-label={t('Results table')} tabIndex={0}><table><thead><tr>{columns.map(({label,key,numeric})=>{
    const active=Boolean(onSort && key && key===sort)
    const SortIcon=active?(direction==='-1'?ArrowDown:ArrowUp):ArrowDownUp
    return <th key={label} scope="col" className={numeric?'number':''} aria-sort={active?(direction==='-1'?'descending':'ascending'):undefined}>
      {key&&onSort?<button type="button" className="sort-button" onClick={()=>onSort(key)}>
        <span>{t(label)}</span><SortIcon className="sort-icon" aria-hidden="true"/>
      </button>:t(label)}
    </th>
  })}</tr></thead>
    <tbody>{items.map(row=><RecordTableRow key={row._id} onOpen={rowTo?()=>navigate(rowTo(row),{state:rowState}):onOpenRow?()=>onOpenRow(row):undefined}>
      {columns.map(({label,value,numeric})=><td key={label} className={numeric?'number':''}>{value(row)}</td>)}
    </RecordTableRow>)}</tbody></table></div>
}

export function Pager({total,offset,limit,change,sizes=true}:{total:number;offset:number;limit:number;change:(offset:number,limit:number)=>void;sizes?:boolean}) {
  return <div className="registry-pager"><span aria-live="polite">{total?Math.min(offset+1,total):0}–{Math.min(offset+limit,total)} / {total}</span>
    {sizes&&<label>{t('Rows per page')} <select value={limit} onChange={e=>change(0,+e.target.value)}>{[10,20,30,50,100].map(n=><option key={n}>{n}</option>)}</select></label>}
    <button type="button" className="icon-button" aria-label={t('Previous page')} disabled={offset===0} onClick={()=>change(Math.max(0,offset-limit),limit)}><ChevronLeft size={18}/></button>
    <button type="button" className="icon-button" aria-label={t('Next page')} disabled={offset+limit>=total} onClick={()=>change(offset+limit,limit)}><ChevronRight size={18}/></button>
  </div>
}

// Keep local lists paged without changing the selection or server-side totals.
export function useLocalPage<T>(items:T[], resetKey='', size=10) {
  const [state,setState]=useState({offset:0,limit:size,key:resetKey})
  const limit=state.key===resetKey?state.limit:size
  const offset=Math.min(state.key===resetKey?state.offset:0,Math.max(0,Math.ceil(items.length/limit)-1)*limit)
  const change=(next:number,newLimit:number)=>setState({offset:next,limit:newLimit,key:resetKey})
  return {items:items.slice(offset,offset+limit),pager:{total:items.length,offset,limit,change}}
}

export function useTable(path:string, extra:Filters={}, defaultSort='') {
  const [params,setParams]=useSearchParams()
  const applied=Object.fromEntries(params)
  const [draft,setDraft]=useState<Filters>(applied)
  const search=params.toString()
  useEffect(()=>setDraft(Object.fromEntries(new URLSearchParams(search))),[search])
  const limit=Number(applied.limit)||30, offset=Math.max(0,Number(applied.offset)||0)
  const sort=applied.sort||defaultSort, direction=applied.direction||(defaultSort.endsWith('date')||defaultSort.endsWith('_at')?'-1':'1')
  function replace(values:Filters) {setParams(Object.fromEntries(Object.entries(values).filter(([,value])=>Boolean(value))))}
  return {url:path+'?'+new URLSearchParams({...applied,...extra,sort,direction,limit:String(limit),offset:String(offset)}),
    draft,setDraft,sort,direction,offset,limit, active:Object.keys(applied).filter(key=>!['offset','limit','sort','direction'].includes(key)).length,
    go:()=>replace({...draft,offset:'0',limit:String(limit),sort,direction}),
    clear:()=>{setDraft({});replace({})},
    order:(key:string)=>replace({...applied,offset:'0',sort:key,direction:key===sort&&direction==='1'?'-1':'1'}),
    turn:(next:number,size:number)=>replace({...applied,offset:String(next),limit:String(size)})}
}

export function FilterBar({controls,openByDefault=false,children}:{controls:ReturnType<typeof useTable>;openByDefault?:boolean;children:ReactNode}) {
  const [open,setOpen]=useState(openByDefault||controls.active>0)
  const id=useId()
  return <section className="panel registry-filters">
    <button type="button" className="button secondary" aria-controls={id} aria-expanded={open} onClick={()=>setOpen(!open)}><ListFilter size={16}/>{t(open?'Hide Filters':'Show Filters')}{controls.active>0&&` (${controls.active})`}</button>
    {open&&<form id={id} onSubmit={e=>{e.preventDefault();controls.go()}}>
      <div className="filter-grid">{children}</div><div className="actions"><button className="button">{t('Go')}</button><button type="button" className="button secondary" onClick={controls.clear}>{t('Clear')}</button></div>
    </form>}
  </section>
}

export function FilterInput({label,name,values,change,type='search',options}:{label:string;name:string;values:Filters;change:(v:Filters)=>void;type?:string;options?:[string,string][]}) {
  const onChange=(value:string)=>change({...values,[name]:value})
  return <label>{t(label)}{options?<select value={values[name]||''} onChange={e=>onChange(e.target.value)}><option value="">{t('All')}</option>
    {options.map(([key,text])=><option key={key} value={key}>{t(text)}</option>)}</select>:
    <input type={type} value={values[name]||''} onChange={e=>onChange(e.target.value)}/>}</label>
}

export type ValueRow = RecordRow & {name?:string; mobile?:string; village?:string; district?:string; status?:string; land_area?:number; land_unit?:string; farmer_name?:string}
export type Selected = {_id:string; name?:string}
const emptyContext:Filters={}
const displayOption=(row:ValueRow)=>row.name&&row.name!==row._id?row._id+' — '+row.name:row._id

function DialogSearch({label,value,onChange,onPick,onSubmit,path,options,autoFocus=false}:{
  label:string;value:string;onChange:(value:string)=>void;onPick?:(row:ValueRow)=>void;onSubmit:()=>void;
  path?:string;options?:[string,string][];autoFocus?:boolean
}) {
  const id=useId()
  const input=useRef<HTMLInputElement>(null)
  const [open,setOpen]=useState(false)
  const [index,setIndex]=useState(-1)
  const [filter,setFilter]=useState('')
  const [query,setQuery]=useState(value.trim())
  useEffect(()=>{
    const timer=window.setTimeout(()=>setQuery(value.trim()),220)
    return ()=>clearTimeout(timer)
  },[value])
  const request=open&&path&&query===value.trim()?path+'&'+new URLSearchParams({q:query,limit:'10'}):''
  const remote=useData<Page<ValueRow>>(request,0,loadHelp)
  const hits:ValueRow[]=options
    ? options.filter(([key,name])=>[key,t(name)].some(text=>text.toLowerCase().includes(filter.trim().toLowerCase())))
        .map(([key,name])=>({_id:key,name:t(name)}))
    : (request&&remote.data?.items)||[]
  const active=open?hits[index]:undefined
  useEffect(()=>{
    if(active)document.getElementById(id+'-option-'+index)?.scrollIntoView({block:'nearest'})
  },[active?._id,id,index])
  function close() {setOpen(false);setIndex(-1);setFilter('')}
  function choose(row:ValueRow) {
    if(onPick)onPick(row)
    else onChange(row._id)
    close()
  }
  return <div className="value-help">
    <label htmlFor={id}>{t(label)}</label>
    <div className="value-input dialog-search">
      <input ref={input} id={id} autoFocus={autoFocus} autoComplete="off" role="combobox" aria-autocomplete="list"
        aria-expanded={open} aria-controls={open?id+'-options':undefined}
        aria-activedescendant={active?id+'-option-'+index:undefined}
        value={options?(open?filter:t(options.find(([key])=>key===value)?.[1]||'All')):value}
        onFocus={()=>{if(options)setOpen(true)}}
        onClick={()=>setOpen(true)}
        onBlur={close}
        onChange={e=>{
          if(options)setFilter(e.target.value)
          else onChange(e.target.value)
          setOpen(true);setIndex(-1)
        }}
        onKeyDown={e=>{
          if(e.key==='Escape'&&open){e.preventDefault();e.stopPropagation();close()}
          else if(e.key==='ArrowDown'||e.key==='ArrowUp'){
            e.preventDefault();setOpen(true)
            if(hits.length)setIndex(i=>e.key==='ArrowDown'?(i+1)%hits.length:i<=0?hits.length-1:i-1)
          }else if(e.key==='Enter'){
            e.preventDefault()
            if(active)choose(active)
            else {close();onSubmit()}
          }
        }}/>
      <button type="button" className="icon-button" aria-label={t('Search options')+' · '+t(label)}
        onMouseDown={e=>e.preventDefault()} onClick={()=>{
          input.current?.focus()
          setOpen(true)
        }}><Search size={16}/></button>
      {open&&<ScreenPopover className="dialog-options">
        <ul id={id+'-options'} role="listbox" aria-label={t(label)}>{hits.map((row,i)=><li id={id+'-option-'+i}
          role="option" aria-selected={index===i} key={row._id} onMouseDown={e=>e.preventDefault()} onClick={()=>choose(row)}>
          {options?row.name:displayOption(row)}
        </li>)}</ul>
        {!hits.length&&<p role="status">{request&&remote.error?t(remote.error):t(options||(request&&remote.data)?'No matching records.':'Loading…')}</p>}
      </ScreenPopover>}
    </div>
  </div>
}

export function ValueHelp({label,kind,value,onChange,context=emptyContext,disabled=false,free=false,required=false}:{
  label:string;kind:string;value:Selected|null;onChange:(value:Selected|null)=>void;context?:Filters;disabled?:boolean;free?:boolean;required?:boolean}) {
  const id=useId()
  const input=useRef<HTMLInputElement>(null)
  const [text,setText]=useState(value?.name||value?._id||'')
  const [focused,setFocused]=useState(false),[index,setIndex]=useState(-1),[query,setQuery]=useState('')
  const [modal,setModal]=useState(false),[search,setSearch]=useState(''),[applied,setApplied]=useState('')
  const [extra,setExtra]=useState<Filters>({}),[appliedExtra,setAppliedExtra]=useState<Filters>({})
  const [offset,setOffset]=useState(0),[pick,setPick]=useState<ValueRow>()
  useEffect(()=>{if(!focused)setText(value?.name||value?._id||'')},[value?._id,value?.name,focused])
  useEffect(()=>{const timer=window.setTimeout(()=>setQuery(text.trim()),250);return()=>clearTimeout(timer)},[text])
  const base='/value-help/'+kind+'?'
  function choose(item:ValueRow|null) {
    input.current?.setCustomValidity('');onChange(item);setText(item?.name||item?._id||'');setIndex(-1);setFocused(false)
  }
  function finish() {setModal(false);setFocused(false);window.requestAnimationFrame(()=>input.current?.focus())}
  function open() {
    if(disabled||modal)return
    setModal(true);setSearch(text);setApplied(text);setOffset(0);setPick(undefined);setExtra({});setAppliedExtra({})
  }
  function applySearch(term=search,selection?:ValueRow) {
    setApplied(term);setAppliedExtra(extra);setOffset(0);setPick(selection)
  }
  const show=focused&&!modal&&text.trim().length>=1&&query===text.trim()&&(free||text!==(value?.name||value?._id))
  const suggestion=useData<Page<ValueRow>>(show?base+new URLSearchParams({...context,q:query,limit:'6'}):'',0,loadHelp)
  const results=useData<Page<ValueRow>>(modal?base+new URLSearchParams({...appliedExtra,...context,q:applied,offset:String(offset),limit:'10'}):'',0,loadHelp)
  const hits=suggestion.data?.items||[]
  const entered=search.trim()
  const selection=pick??(free&&entered?{_id:entered,name:entered}:undefined)
  useEffect(()=>{
    if(show&&hits[index])document.getElementById(id+'-'+index)?.scrollIntoView({block:'nearest'})
  },[show,hits[index]?._id,index,id])
  const idLabel=kind==='farmer'?'Farmer ID':kind==='farm'?'Farm ID':'ID'
  const nameLabel=kind==='farmer'?'Farmer Name':kind==='farm'?'Farm Name':'Name'
  const columns:Column<ValueRow>[]=[{label:idLabel,value:r=><label className="check"><input type="radio" name={id} checked={pick?._id===r._id} onChange={()=>setPick(r)}/><span>{r._id}</span></label>},{label:nameLabel,value:r=>r.name}]
  if(kind==='farmer')columns.push({label:'Mobile Number',value:r=>r.mobile},{label:'Village',value:r=>r.village},{label:'District',value:r=>r.district})
  if(kind==='farm')columns.push({label:'Farmer Name',value:r=>r.farmer_name},{label:'Village',value:r=>r.village},{label:'Land Area',value:r=>fmt(r.land_area)+' '+t(r.land_unit||'')})
  if(['farmer','farm'].includes(kind))columns.push({label:'Status',value:r=>r.status&&<Badge value={r.status}/>})
  return <div className="value-help"><label htmlFor={id}>{t(label)}{required&&' *'}</label>
  <div className="value-input" onClick={event=>{if(event.target===event.currentTarget)open()}}>
    <input ref={input} id={id} value={text} disabled={disabled} required={required} autoComplete="off" role="combobox" aria-autocomplete="list"
      aria-haspopup={show&&hits.length?'listbox':'dialog'} aria-expanded={modal||show&&hits.length>0} aria-controls={show&&hits.length?id+'-options':undefined}
      aria-activedescendant={show&&hits[index]?id+'-'+index:undefined} onFocus={()=>setFocused(true)} onBlur={()=>setFocused(false)} onClick={open}
      onChange={e=>{setText(e.target.value);setFocused(true);setIndex(-1);onChange(free&&e.target.value?{_id:e.target.value,name:e.target.value}:null)}}
      onInvalid={e=>e.currentTarget.setCustomValidity(t('Select a value or fill in this field.'))}
      onInput={e=>e.currentTarget.setCustomValidity('')}
      onKeyDown={e=>{
        if(e.key==='Escape'&&modal){e.stopPropagation();return}
        if(e.key==='F4'||e.key==='Enter'&&!free&&!(show&&hits[index])){e.preventDefault();open()}
        else if(e.key==='Escape'){setFocused(false)}
        else if(show&&hits.length&&(e.key==='ArrowDown'||e.key==='ArrowUp')){e.preventDefault();setIndex(v=>e.key==='ArrowDown'?(v+1)%hits.length:v<=0?hits.length-1:v-1)}
        else if(e.key==='Enter'&&show&&hits[index]){e.preventDefault();choose(hits[index])}
      }}/>
    {text&&<button type="button" className="icon-button" aria-label={t('Clear')+' '+t(label)} onClick={()=>choose(null)}>×</button>}
    <button type="button" className="icon-button" disabled={disabled} aria-label={t('Value Help')+' · '+t(label)} onClick={open}><Search size={17}/></button>
    {show&&hits.length>0&&<ScreenPopover><ul id={id+'-options'} role="listbox">{hits.map((row,i)=><li id={id+'-'+i} role="option" aria-selected={i===index} key={row._id}
      onMouseDown={e=>e.preventDefault()} onClick={()=>choose(row)}>{displayOption(row)}</li>)}</ul></ScreenPopover>}
  </div>
  {modal&&<ModalDialog title={t('Value Help')+' · '+t(label)} onClose={finish} footer={<>
    <button type="button" className="button" disabled={!selection} onClick={()=>{if(selection)choose(selection);finish()}}>{t(free&&!pick?'Use entered value':'Select')}</button>
    <button type="button" className="button secondary" onClick={finish}>{t('Cancel')}</button>
  </>}>
    <div className="filter-grid">
      <DialogSearch label="Search" autoFocus value={search} onChange={term=>{setSearch(term);setPick(undefined)}} onSubmit={()=>applySearch()}
        path={base+new URLSearchParams({...extra,...context})} onPick={row=>{setSearch(row._id);applySearch(row._id,row)}}/>
      {['farmer','farm'].includes(kind)&&<>
        {(['district','village'] as const).map(field=><DialogSearch key={field}
          label={field==='district'?'District':'Village'} value={extra[field]||''}
          onChange={value=>setExtra({...extra,[field]:value})}
          path={base+new URLSearchParams({...extra,...context,options:field})} onSubmit={()=>applySearch()}/>)}
        {!context.status&&<DialogSearch label="Status" value={extra.status||''} onChange={status=>setExtra({...extra,status})}
          options={statusOptions} onSubmit={()=>applySearch()}/>}
      </>}
    </div>
    <div className="actions"><button type="button" className="button" onClick={()=>applySearch()}>{t('Go')}</button>
      <button type="button" className="button secondary" onClick={()=>{setSearch('');setApplied('');setExtra({});setAppliedExtra({});setPick(undefined);setOffset(0)}}>{t('Clear')}</button></div>
    {results.error||!results.data?<Pending error={results.error} retry={results.reload}/>:<><Table items={results.data.items} columns={columns} onOpenRow={setPick}/><Pager total={results.data.total} offset={offset} limit={10} change={setOffset} sizes={false}/></>}
  </ModalDialog>}
  </div>
}

async function loadHelp(path:string,signal:AbortSignal) {
  if(!path)return {items:[],total:0}
  return (await api.get<Page<ValueRow>>(path,{signal,timeout:readTimeout})).data
}
export const activeOptions:[string,string][]=[['active','Active'],['inactive','Inactive']]
const statusOptions:[string,string][]=[['','All'],...activeOptions]
export const locationFields=['state','district','mandal','village'] as const
export const locationLabels=['State','District','Mandal','Village']

export function Locations({values,change,free=false}:{values:Filters;change:(v:Filters)=>void;free?:boolean}) {
  return <>{locationFields.map((key,i)=><ValueHelp key={key} label={locationLabels[i]} kind={key} free={free} required={free}
    disabled={i>0&&!values[locationFields[i-1]]} context={Object.fromEntries(locationFields.slice(0,i).map(parent=>[parent,values[parent]||'']))}
    value={values[key]?{_id:values[key]}:null} onChange={row=>{const next={...values,[key]:row?._id||''};locationFields.slice(i+1).forEach(child=>next[child]='');change(next)}}/>)}</>
}
