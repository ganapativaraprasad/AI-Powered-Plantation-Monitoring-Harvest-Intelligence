import { createContext, useContext, useEffect, useId, useRef, useState, type FormEvent, type ReactNode } from 'react'
import { Link, useLocation, useNavigate, useParams } from 'react-router-dom'
import { Plus, RefreshCw, UserRound } from 'lucide-react'
import { api, errorMessage, type User } from '../api'
import { t } from '../language'
import { ModalDialog, useConfirm } from '../popups'
import { Badge, EditHistory, Header, LinkButton, Panel, Pending, prettyDate, useData } from '../shared'
import { activeOptions, Bread, Facts, FilterBar, FilterInput, fmt, Indicators, Locations, Pager, Table, useTable, ValueHelp,
  locationFields, type Farm, type Farmer, type FarmerDetail, type Filters, type Page, type Selected } from './tables'
import { Harvests } from './Harvests'
import { AnalysisHistory } from './AnalysisHistory'
import { PasswordEditor } from '../Profile'

export function Farmers({user}:{user:User}) {
  const location=useLocation()
  const controls=useTable('/farmers',{},'name')
  const {data,error,reload}=useData<Page<Farmer>&{summary:{farmers:number;active_farmers:number;farms:number;land_acres:number}}>(controls.url)
  const {draft,setDraft}=controls
  const fields=[['Search','q'],['Farmer ID','_id'],['Farmer Name','name'],['Mobile Number','mobile']]
  const profile=(row:Farmer,value:string)=> <Link className="table-link" state={{directory:location.pathname+location.search}} to={'/farmers/'+row._id}>{value}</Link>
  return <>
    <Bread items={[[t('Overview'),'/'],['Farmers']]}/>
    <Header title="Farmers" action={<div className="actions">{user.role==='supervisor'&&<LinkButton to="/farmers/new">{t('Create Farmer')}</LinkButton>}<Refresh onClick={reload}/></div>}/>
    {data&&<Indicators items={ [['Total Farmers',data.summary.farmers],['Active Farmers',data.summary.active_farmers],
      ['Registered Farms',data.summary.farms],['Total Land Area',fmt(data.summary.land_acres)+' '+t('acres')]] }/>}
    <FilterBar controls={controls} openByDefault>
      {fields.map(([label,name])=><FilterInput key={name} label={label} name={name} values={draft} change={setDraft}/>)}
      <Locations values={draft} change={setDraft}/>
      <FilterInput label="Farmer Status" name="status" values={draft} change={setDraft} options={activeOptions}/>
      <ValueHelp label="Registered By" kind="registered_by" value={draft.registered_by?{_id:draft.registered_by,name:draft.registered_name}:null}
        onChange={row=>setDraft({...draft,registered_by:row?._id||'',registered_name:row?.name||''})}/>
      <FilterInput label="Registration date from" name="registered_from" type="date" values={draft} change={setDraft}/>
      <FilterInput label="Registration date to" name="registered_to" type="date" values={draft} change={setDraft}/>
    </FilterBar>
    <Panel title="Farmers">{error||!data?<Pending error={error} retry={reload}/>:<>
      <Table items={data.items} onSort={controls.order} sort={controls.sort} direction={controls.direction}
        rowTo={row=>'/farmers/'+row._id} rowState={{directory:location.pathname+location.search}} columns={[
        {label:'Farmer ID',key:'_id',value:row=>profile(row,row._id)},{label:'Farmer Name',key:'name',value:row=>profile(row,row.name)},
        {label:'Mobile Number',key:'mobile',value:r=>r.mobile},{label:'Village',key:'village',value:r=>r.village},
        {label:'District',key:'district',value:r=>r.district},{label:'Farms',key:'farm_count',numeric:true,value:r=>r.farm_count},
        {label:'Land Area',key:'land_acres',numeric:true,value:r=>fmt(r.land_acres)+' '+t('acres')},
        {label:'Last Harvest',key:'last_actual_date',value:r=>prettyDate(r.last_actual_date)},
        {label:'Days Since Harvest',key:'days_since',numeric:true,value:r=>fmt(r.days_since)},
        {label:'Status',key:'status',value:r=><Badge value={r.status}/>},{label:'Registered By',key:'registered_name',value:r=>r.registered_name},
        {label:'Actions',value:r=><div className="actions">{profile(r,t('View Profile'))}
          {user.role==='supervisor'&&r.registered_by===user._id&&<Link to={'/farmers/'+r._id+'/edit'} state={{directory:location.pathname+location.search}}>{t('Edit Farmer')}</Link>}</div>},
      ]}/>
      <Pager total={data.total} offset={controls.offset} limit={controls.limit} change={controls.turn}/>
    </>}</Panel>
  </>
}

export function Refresh({onClick}:{onClick:()=>void}) {
  return <button type="button" className="button secondary" onClick={onClick}><RefreshCw size={15}/>{t('Refresh')}</button>
}

export function useObjectPhoto(path:string) {
  const [photo,setPhoto]=useState<{path:string;url:string}>()
  useEffect(()=>{
    if(!path)return
    const control=new AbortController()
    let url=''
    void api.get(path,{responseType:'blob',signal:control.signal}).then(({data})=>{
      if(control.signal.aborted)return
      url=URL.createObjectURL(data);setPhoto({path,url})
    }).catch(()=>{})
    return()=>{control.abort();if(url)URL.revokeObjectURL(url)}
  },[path])
  return photo?.path===path?photo.url:''
}

function ProfilePhoto({farmer}:{farmer:Farmer}) {
  const url=useObjectPhoto(farmer.photo_id?'/farmers/'+farmer._id+'/photo':'')
  return url?<img className="registry-avatar" src={url} alt={farmer.name}/>:<span className="registry-avatar" aria-hidden="true"><UserRound size={27}/></span>
}

function Invitation({farmer}:{farmer:Farmer}) {
  const [token,setToken]=useState(''),[message,setMessage]=useState(''),[pending,setPending]=useState(false)
  async function invite() {
    setPending(true);setMessage('')
    try {
      const {data}=await api.post<{token:string}>('/auth/farmer-invitations/'+farmer._id)
      setToken(window.location.origin+'/#/activate-farmer?token='+encodeURIComponent(data.token))
    }catch(err){setMessage(errorMessage(err))}finally{setPending(false)}
  }
  return <Panel title="Login account">
    <p>{t('Share the single-use activation link privately with the farmer. It expires in 24 hours.')}</p>
    <button className="button secondary" onClick={()=>void invite()} disabled={pending}>{t('Generate activation link')}</button>
    {token&&<div className="form registry-invite"><label>{t('Activation link')}<input readOnly value={token} onFocus={e=>e.target.select()}/></label>
      <button type="button" className="button secondary" onClick={()=>{void navigator.clipboard.writeText(token).then(()=>setMessage(t('Link copied.'))).catch(()=>setMessage(t('Select and copy the link.')))}}>{t('Copy link')}</button></div>}
    {message&&<p role="status">{message}</p>}
  </Panel>
}

function FarmerStatusAction({farmer, reload}:{farmer:Farmer;reload:()=>void}) {
  const confirm=useConfirm()
  const formId=useId()
  const [showReason,setShowReason]=useState(false)
  const [reason,setReason]=useState('')
  const [pending,setPending]=useState(false)
  const [error,setError]=useState('')
  const active=farmer.status==='active'
  async function changeStatus(next:'active'|'inactive') {
    setPending(true)
    setError('')
    try {
      const body=next==='inactive'?{status:next,reason:reason.trim()}:{status:next}
      await api.patch('/farmers/'+farmer._id+'/status',body)
      reload()
    } catch(err) {
      setError(errorMessage(err))
      setPending(false)
    }
  }
  async function openAction() {
    if(active) {
      setError('')
      setReason('')
      setShowReason(true)
    } else if(await confirm(t('Activate this farmer?'))) {
      await changeStatus('active')
    }
  }
  function closeReason() {
    if(!pending)setShowReason(false)
  }
  return <>
    <button type="button" className="button secondary" disabled={pending} onClick={()=>void openAction()}>
      {t(active?'Deactivate farmer':'Activate farmer')}
    </button>
    {!active&&error&&<span className="registry-field-error" role="alert">{error}</span>}
    {showReason&&<ModalDialog title="Deactivate farmer" className="confirmation-dialog" onClose={closeReason} footer={<>
      <button type="button" className="button secondary" disabled={pending} onClick={closeReason}>{t('Cancel')}</button>
      <button type="submit" form={formId} className="button" disabled={pending||!reason.trim()}>{t('Confirm')}</button>
    </>}>
      <form id={formId} className="form" onSubmit={event=>{
        event.preventDefault()
        if(!pending&&reason.trim())void changeStatus('inactive')
      }}>
        <p>{t('Deactivate this farmer and sign them out?')}</p>
        <label>{t('Deactivation reason')} *<textarea autoFocus required maxLength={1000} rows={3} disabled={pending}
          value={reason} onChange={event=>setReason(event.target.value)}/></label>
        {error&&<p className="alert" role="alert">{error}</p>}
      </form>
    </ModalDialog>}
  </>
}

export function FarmerProfile({user,signout}:{user:User;signout:()=>Promise<void>}) {
  const {farmerId,tab}=useParams()
  const [editingPassword,setEditingPassword]=useState(false)
  const owner=user.role==='farmer'
  const ident=owner?user._id:farmerId
  const path=owner?'/my-profile':'/farmers/'+ident
  const location=useLocation()
  const state=location.state as {directory?:string}|null
  const {data,error,reload}=useData<FarmerDetail>('/farmers/'+ident)
  if(!data||error)return <Pending error={error} retry={reload}/>
  const {farmer,summary}=data
  const canManage=user.role==='supervisor'&&farmer.registered_by===user._id
  const tabs=[['Profile Details',''],['Farms','/farms'],['Harvests','/harvests'],['AI Analysis History','/analysis']]
  return <>
    <Bread items={[[owner?'Overview':'Farmers',owner?'/':state?.directory||'/farmers'],[farmer._id]]}/>
    <div className="registry-object"><ProfilePhoto farmer={farmer}/><div><h1>{farmer.name}</h1><p>{farmer._id} · {farmer.mobile} · {farmer.village}, {farmer.district} · {prettyDate(farmer.registered_date)}</p></div><Badge value={farmer.status}/>
      {(farmer.can_edit_profile||owner)&&<div className="actions">
        {farmer.can_edit_profile&&<Link className="button secondary" to={path+'/edit'} state={state}>{t(owner?'Edit Profile':'Edit Farmer')}</Link>}
        {canManage&&<FarmerStatusAction key={farmer._id+farmer.status} farmer={farmer} reload={reload}/>}
        {owner&&<button type="button" className="button secondary" onClick={()=>setEditingPassword(true)}>{t('Edit Password')}</button>}
      </div>}</div>
    {owner&&editingPassword&&<PasswordEditor signout={signout} close={()=>setEditingPassword(false)}/>}
    <Indicators items={ [['Total Farms',summary.farms],['Total Land Area',fmt(summary.land_acres)+' '+t('acres')],
      ['Latest Verified Oil Palm Count',summary.verified_count?<Link to={'/surveys/'+summary.verified_count.survey_id+'/results?view=tree'}>{fmt(summary.verified_count.count)}</Link>:'—'],
      ['Total Completed Harvests',summary.completed_count],['Last Actual Harvest Date',prettyDate(summary.last_actual_date)],['Active Harvest Plans',summary.active_plans]] }/>
    <nav className="tabs workflow-tabs" aria-label={t('Farmer profile')}>{tabs.map(([label,slug])=><Link key={label} state={state} className={location.pathname===path+slug?'active':''} aria-current={location.pathname===path+slug?'page':undefined} to={path+slug}>{t(label)}</Link>)}</nav>
    {tab==='analysis'?<AnalysisHistory farmerId={farmer._id}/>:tab==='farms'?<FarmList farmerId={farmer._id} user={user}/>:tab==='harvests'?<Harvests farmerId={farmer._id} user={user}/>:<>
      <div className="dashboard-grid registry-details">
        <Panel title="Personal Information"><Facts items={ [['Farmer ID',farmer._id],['Full Name',farmer.name],['Mobile Number',farmer.mobile],
          ['Contact email',farmer.email||'—'],['Preferred Language',farmer.language==='te'?'తెలుగు':'English']] }/></Panel>
        <Panel title="Address Information"><Facts items={ [['State',farmer.state],['District',farmer.district],['Mandal',farmer.mandal],['Village',farmer.village],
          ['Residential Address',farmer.address||'—'],['Postal Code',farmer.postal_code||'—']] }/></Panel>
        <Panel title="Registration Information"><Facts items={ [['Registration Date',prettyDate(farmer.registered_date)],['Registered By',farmer.registered_name],
          ['Account Status',t(farmer.status==='inactive'?'Inactive':farmer.account_active?'Activated':'Not activated')],['Username',farmer.username||'—'],
          ...(owner?[[t('Sign-in email'),user.email] as [string,string]]:[]),
          ['Last Updated By',farmer.updated_by],['Last Updated Date',prettyDate(farmer.updated_at)]] }/></Panel>
        <Panel title="Plantation Summary"><Facts items={ [['Total Farms',summary.farms],['Active Farms',summary.active_farms],['Total Land Area',fmt(summary.land_acres)+' '+t('acres')],
          ['Latest Verified Oil Palm Count',fmt(summary.verified_count?.count)],['Total Surveys',summary.surveys],['Total Completed Harvests',summary.completed_count],['Upcoming Approved Harvests',summary.upcoming]] }/></Panel>
      </div>
      {user.role==='supervisor'&&farmer.registered_by===user._id&&farmer.status==='active'&&!farmer.account_active&&<Invitation farmer={farmer}/>}
      <EditHistory entries={farmer.profile_history}/>
    </>}
  </>
}

export function FarmList({farmerId,user}:{farmerId:string;user:User}) {
  const controls=useTable('/farmers/'+farmerId+'/farms',{},'name')
  const {data,error,reload}=useData<Page<Farm>>(controls.url)
  const {draft,setDraft}=controls
  const farmLink=(farm:Farm,word:string)=><Link className="table-link" to={'/farms/'+farm._id}>{word}</Link>
  return <>
    {user.role==='farmer'&&<Header title="My Farms"/>}
    <div className="actions registry-toolbar">{user.role==='supervisor'&&<LinkButton to={'/farmers/'+farmerId+'/new-farm'}>{t('Add Farm')}</LinkButton>}<Refresh onClick={reload}/></div>
    <FilterBar controls={controls}>
      <ValueHelp label="Farm ID" kind="farm" context={{farmer_id:farmerId}} value={draft._id?{_id:draft._id}:null} onChange={row=>setDraft({...draft,_id:row?._id||''})}/>
      <FilterInput label="Farm Name" name="name" values={draft} change={setDraft}/>
      <ValueHelp label="Village" kind="village" value={draft.village?{_id:draft.village}:null} onChange={row=>setDraft({...draft,village:row?._id||''})}/>
      <FilterInput label="Farm Status" name="status" values={draft} change={setDraft} options={activeOptions}/>
      <FilterInput label="Crop Type" name="crop_type" values={draft} change={setDraft}/>
      <FilterInput label="Minimum area (acres)" name="land_from" type="number" values={draft} change={setDraft}/>
      <FilterInput label="Maximum area (acres)" name="land_to" type="number" values={draft} change={setDraft}/>
    </FilterBar>
    <Panel title="Farms">{error||!data?<Pending error={error} retry={reload}/>:<>
      <Table items={data.items} onSort={controls.order} sort={controls.sort} direction={controls.direction}
        rowTo={farm=>'/farms/'+farm._id} columns={[
        {label:'Farm ID',key:'_id',value:r=>farmLink(r,r._id)},{label:'Farm Name',key:'name',value:r=>farmLink(r,r.name)},
        {label:'Location',key:'village',value:r=>r.village+', '+r.district},{label:'Land Area',key:'land_area',numeric:true,value:r=>fmt(r.land_area)+' '+t(r.land_unit)},
        {label:'Crop Type',key:'crop_type',value:r=>t(r.crop_type)},{label:'Sections',numeric:true,value:r=>r.sections.length},
        {label:'Verified Oil Palm Count',numeric:true,value:r=>fmt(r.verified_count?.count)},
        {label:'Last Survey Date',value:r=>prettyDate(r.last_survey_date)},{label:'Last Harvest Date',value:r=>prettyDate(r.last_actual_date)},
        {label:'Days Since Last Harvest',numeric:true,value:r=>fmt(r.days_since)},{label:'Status',key:'status',value:r=><Badge value={r.status}/>},
        {label:'Actions',value:r=><div className="actions">{farmLink(r,t('View Farm'))}
          {user.role==='supervisor'&&<Link to={'/farms/'+r._id+'/edit'}>{t('Edit Farm')}</Link>}</div>},
      ]}/><Pager total={data.total} offset={controls.offset} limit={controls.limit} change={controls.turn}/>
    </>}</Panel>
  </>
}

const FieldErrors=createContext<Filters>({})

export function Field({label,name,required=false,type='text',options,defaultValue,min,max,step,maxLength}:{
  label:string;name:string;required?:boolean;type?:string;options?:[string,string][];defaultValue?:string;min?:number|string;
  max?:number|string;step?:string;maxLength?:number}) {
  const error=useContext(FieldErrors)[name]
  return <label>{t(label)}{required&&' *'}{options?<select name={name} defaultValue={defaultValue} required={required} aria-invalid={!!error}>
    {options.map(([value,text])=><option key={value} value={value}>{t(text)}</option>)}</select>:type==='textarea'?
    <textarea name={name} aria-invalid={!!error} required={required} defaultValue={defaultValue} maxLength={maxLength}/>:<input name={name} type={type} aria-invalid={!!error} required={required}
      defaultValue={defaultValue} min={min} max={max} step={step} maxLength={maxLength}/>}{error&&<span className="registry-field-error" role="alert">{error}</span>}</label>
}

export function useDirtyForm() {
  const [dirty,setDirty]=useState(false)
  const [busy,setBusy]=useState(false)
  const [error,setError]=useState('')
  const [fieldErrors,setFieldErrors]=useState<Filters>({})
  const locked=useRef(false)
  const navigate=useNavigate()
  const confirm=useConfirm()
  useEffect(()=>{
    if(!dirty)return
    let confirmedClick=false
    function unload(e:BeforeUnloadEvent){e.preventDefault();e.returnValue=''}
    function click(e:MouseEvent){
      if(confirmedClick||e.defaultPrevented||e.button!==0||e.ctrlKey||e.metaKey||e.shiftKey||e.altKey)return
      const link=(e.target as HTMLElement).closest?.('a[href]') as HTMLAnchorElement|null
      if(!link||link.hasAttribute('target'))return
      e.preventDefault();e.stopPropagation()
      void confirm(t('Discard unsaved changes?')).then(approved=>{
        if(!approved||!link.isConnected)return
        confirmedClick=true
        try{link.click()}finally{confirmedClick=false}
      })
    }
    window.addEventListener('beforeunload',unload);document.addEventListener('click',click,true)
    return()=>{window.removeEventListener('beforeunload',unload);document.removeEventListener('click',click,true)}
  },[dirty,confirm])
  async function submit(e:FormEvent<HTMLFormElement>,save:(form:FormData,submitter:string)=>Promise<void>) {
    e.preventDefault()
    if(locked.current)return
    locked.current=true;setBusy(true);setError('');setFieldErrors({})
    try{await save(new FormData(e.currentTarget),((e.nativeEvent as SubmitEvent).submitter as HTMLButtonElement)?.value||'');setDirty(false)}
    catch(err){
      const data=(err as {response?:{data?:{detail?:unknown}}})?.response?.data?.detail
      if(Array.isArray(data)) {
        const messages=Object.fromEntries(data.filter(item=>Array.isArray(item.loc)&&item.loc.length===2&&typeof item.msg==='string')
          .map(item=>[item.loc[1],t(item.msg.replace(/^Value error, /,''))]))
        setFieldErrors(messages)
      }
      setError(errorMessage(err))
    }
    finally{locked.current=false;setBusy(false)}
  }
  return {busy,error,dirty,fieldErrors,changed:()=>setDirty(true),submit,cancel:async(to:string)=>{if(!dirty||await confirm(t('Discard unsaved changes?')))navigate(to)}}
}

export function FormActions({form,back,children,submitLabel="Save",disabled=false}:{form:ReturnType<typeof useDirtyForm>;back:string;children?:ReactNode;submitLabel?:string;disabled?:boolean}) {
  return <>{form.error&&<p className="alert" role="alert">{form.error}</p>}<div className="actions">
    <button className="button" disabled={form.busy||disabled}>{t(submitLabel)}</button>{children}
    <button type="button" className="button secondary" disabled={form.busy} onClick={()=>form.cancel(back)}>{t('Cancel')}</button>
  </div></>
}

function initialLocations(record:Farmer|Farm):Filters {
  return Object.fromEntries(locationFields.map(field=>[field,record[field]||'']))
}

function FarmerContactFields({farmer,children}:{farmer?:Farmer;children?:ReactNode}) {
  return <Panel title="Personal Details"><div className="filter-grid">
    <Field label="Full Name" name="name" required maxLength={150} defaultValue={farmer?.name}/>
    <Field label="Mobile Number" name="mobile" required type="tel" maxLength={24} defaultValue={farmer?.mobile}/>
    <Field label={farmer?'Contact email':'Email Address'} name="email" type="email" maxLength={254} defaultValue={farmer?.email}/>
    <Field label="Preferred Language" name="language" defaultValue={farmer?.language||'en'} options={[['en','English'],['te','తెలుగు']]}/>
    {children}
  </div></Panel>
}

function FarmerAddressFields({farmer,locations,change}:{farmer?:Farmer;locations:Filters;change:(value:Filters)=>void}) {
  return <Panel title="Address Information"><div className="filter-grid"><Locations values={locations} change={change} free/>
    <Field label="Residential Address" name="address" maxLength={1000} defaultValue={farmer?.address}/>
    <Field label="Postal Code" name="postal_code" maxLength={20} defaultValue={farmer?.postal_code}/>
  </div></Panel>
}

export function FarmerForm({user}:{user:User}) {
  const [locations,setLocations]=useState<Filters>({})
  const [uploadFailure,setUploadFailure]=useState('')
  const [created,setCreated]=useState('')
  const form=useDirtyForm()
  const navigate=useNavigate()
  async function save(input:FormData,action:string) {
    const photo=input.get('photo')
    if(photo instanceof File&&photo.size>5_000_000)throw new Error('Choose a valid profile photograph up to 5 MB.')
    input.delete('photo')
    const {data}=await api.post<Farmer>('/farmers',{...Object.fromEntries(input),...locations})
    const path='/farmers/'+data._id
    if(photo instanceof File&&photo.size) {
      const blob=new FormData();blob.append('photo',photo)
      try{await api.post(path+'/photo',blob)}
      catch(err){setUploadFailure(errorMessage(err));setCreated(path);return}
    }
    navigate(path+(action==='add'?'/new-farm':''))
  }
  return <>
    <Bread items={ [['Farmers','/farmers'],['Create Farmer']] }/><Header title="Create Farmer"/>
    {created?<Panel title="Farmer saved"><p role="alert">{uploadFailure}</p><LinkButton to={created}>{t('View Profile')}</LinkButton></Panel>:
    <FieldErrors.Provider value={form.fieldErrors}><form className="form registry-form" onChange={form.changed} onSubmit={e=>void form.submit(e,save)}>
      <FarmerContactFields>
        <label>{t('Profile Photograph')}<input type="file" name="photo" accept="image/jpeg,image/png,image/webp"/></label>
      </FarmerContactFields>
      <FarmerAddressFields locations={locations} change={next=>{form.changed();setLocations(next)}}/>
      <Panel title="Account Information"><div className="filter-grid"><Field label="Account Status" name="status" options={activeOptions}/><Facts items={[['Farmer ID',t('Assigned on save')],['Registered By',user.name],['Registration Date',t('Assigned on save')]]}/></div></Panel>
      <FormActions form={form} back="/farmers"><button className="button secondary" value="add" disabled={form.busy}>{t('Save and Add Farm')}</button></FormActions>
    </form></FieldErrors.Provider>}
  </>
}

export function FarmerEditPage({user,onUserChange}:{user:User;onUserChange:(user:User)=>void}) {
  const {farmerId}=useParams()
  const owner=user.role==='farmer'
  const ident=owner?user._id:farmerId
  const {data,error,reload}=useData<FarmerDetail>(ident?'/farmers/'+ident:'')
  if(!data||error)return <Pending error={error} retry={reload}/>
  if(!data.farmer.can_edit_profile)return <Pending error={t('Only the farmer or registering supervisor can edit this profile.')}/>
  return <FarmerEditForm key={data.farmer._id} farmer={data.farmer} user={user} onUserChange={onUserChange}/>
}

function FarmerEditForm({farmer,user,onUserChange}:{farmer:Farmer;user:User;onUserChange:(user:User)=>void}) {
  const [locations,setLocations]=useState(()=>initialLocations(farmer))
  const form=useDirtyForm()
  const navigate=useNavigate()
  const location=useLocation()
  const owner=user.role==='farmer'
  const path=owner?'/my-profile':'/farmers/'+farmer._id
  const title=owner?'Edit Profile':'Edit Farmer'
  const version=useRef(farmer.profile_version??0)
  async function save(input:FormData) {
    const photo=input.get('photo')
    input.delete('photo')
    if(photo instanceof File&&photo.size>5_000_000)throw new Error('Choose a valid profile photograph up to 5 MB.')
    const {data}=await api.patch<Farmer>('/farmers/'+farmer._id,{...Object.fromEntries(input),...locations,expected_version:version.current})
    version.current=data.profile_version??version.current
    if(photo instanceof File&&photo.size) {
      const body=new FormData();body.append('photo',photo)
      try{await api.put(path+'/photo',body)}
      catch(err){throw new Error(t('Farmer saved')+' ? '+errorMessage(err))}
    }
    if(owner)onUserChange({...user,name:data.name,language:data.language})
    navigate(path,{state:location.state,replace:true})
  }
  return <>
    <Bread items={[[owner?'My Profile':'Farmers',owner?path:'/farmers'],[farmer.name,path],[title]]}/>
    <Header title={title} intro={farmer.name}/>
    <FieldErrors.Provider value={form.fieldErrors}><form className="form registry-form" onChange={form.changed} onSubmit={e=>void form.submit(e,save)}>
      <FarmerContactFields farmer={farmer}>{!owner&&<label>{t('Profile Photograph')}<input type="file" name="photo" accept="image/jpeg,image/png,image/webp"/></label>}</FarmerContactFields>
      {owner&&<p className="muted">{t('Use your Farmer ID, username, or account email to sign in.')}</p>}
      <FarmerAddressFields farmer={farmer} locations={locations} change={next=>{form.changed();setLocations(next)}}/>
      <FormActions form={form} back={path} submitLabel="Save changes"/>
    </form></FieldErrors.Provider>
  </>
}

export function FarmForm() {
  const {farmerId}=useParams()
  const path='/farmers/'+farmerId
  const farmer=useData<FarmerDetail>(path)
  const [locations,setLocations]=useState<Filters>({})
  const [manager,setManager]=useState<Selected|null>(null)
  const [sections,setSections]=useState<number[]>([])
  const next=useRef(0)
  const form=useDirtyForm()
  const navigate=useNavigate()
  async function save(input:FormData) {
    const get=(key:string)=>String(input.get(key)||'')
    const body={...farmValues(input,locations),
      manager_id:manager?._id,sections:sections.map(id=>({name:get('section'+id),area:get('area'+id)?Number(get('area'+id)):null,status:get('status'+id)}))}
    const {data}=await api.post<Farm>(path+'/farms',body)
    navigate('/farms/'+data._id)
  }
  if(!farmer.data||farmer.error)return <Pending error={farmer.error} retry={farmer.reload}/>
  return <>
    <Bread items={ [['Farmers','/farmers'],[farmerId||'',path],['Add Farm']] }/><Header title="Add Farm" intro={farmer.data.farmer.name}/>
    <FieldErrors.Provider value={form.fieldErrors}><form className="form registry-form" onChange={form.changed} onSubmit={e=>void form.submit(e,save)}>
      <FarmEditorFields>
        <ValueHelp label="Responsible Manager" kind="manager" value={manager} onChange={row=>{form.changed();setManager(row)}}/>
      </FarmEditorFields>
      <Panel title="Location"><div className="filter-grid"><Locations values={locations} change={v=>{form.changed();setLocations(v)}} free/></div></Panel>
      <Panel title="Sections">
        {sections.map(id=><div className="filter-grid section-form" key={id}><Field label="Section Name" name={'section'+id} required maxLength={100}/>
          <Field label="Section Area" name={'area'+id} type="number" min="0.001" step="any"/><Field label="Status" name={'status'+id} options={activeOptions}/>
          <button type="button" className="button secondary" onClick={()=>{form.changed();setSections(list=>list.filter(value=>value!==id))}}>{t('Remove Section')}</button></div>)}
        <button type="button" className="button secondary" disabled={sections.length>=50} onClick={()=>{form.changed();setSections([...sections,next.current++])}}><Plus size={16}/>{t('Add Section')}</button>
      </Panel>
      <FormActions form={form} back={path+'/farms'}/>
    </form></FieldErrors.Provider>
  </>
}

function farmValues(input:FormData, locations:Filters) {
  const keys=['name','land_unit','crop_type','plantation_type','planted','description','status']
  const numbers=['land_area','estimated_count','latitude','longitude']
  return {...Object.fromEntries(keys.map(key=>[key,String(input.get(key)||'')])),...locations,
    ...Object.fromEntries(numbers.map(key=>{const value=input.get(key);return [key,value?Number(value):null]}))}
}

function FarmEditorFields({farm,children}:{farm?:Farm;children?:ReactNode}) {
  const crops:[string,string][]=[['Oil Palm','Oil Palm'],['Mixed Plantation','Mixed Plantation']]
  if(farm?.crop_type&&!crops.some(([value])=>value===farm.crop_type))crops.unshift([farm.crop_type,farm.crop_type])
  const number=(value?:number|null)=>value==null?'':String(value)
  return <Panel title="Farm Details"><div className="filter-grid">
    <Field label="Farm Name" name="name" required maxLength={150} defaultValue={farm?.name}/>
    <Field label="Land Area" name="land_area" type="number" min="0.001" step="any" required defaultValue={number(farm?.land_area)}/>
    <Field label="Land Area Unit" name="land_unit" defaultValue={farm?.land_unit||'acres'} options={ [['acres','acres'],['hectares','hectares']] }/>
    <Field label="Crop Type" name="crop_type" defaultValue={farm?.crop_type||'Oil Palm'} options={crops}/>
    <Field label="Plantation Type" name="plantation_type" defaultValue={farm?.plantation_type||'oil_palm'} options={ [['oil_palm','Oil Palm'],['mixed','Mixed Plantation']] }/>
    <Field label="Planting date or year" name="planted" maxLength={10} defaultValue={farm?.planted}/>
    <Field label="Estimated Tree Count" name="estimated_count" type="number" min={0} defaultValue={number(farm?.estimated_count)}/>
    <Field label="Latitude" name="latitude" type="number" step="any" min={-90} max={90} defaultValue={number(farm?.latitude)}/>
    <Field label="Longitude" name="longitude" type="number" step="any" min={-180} max={180} defaultValue={number(farm?.longitude)}/>
    <Field label="Farm Status" name="status" options={activeOptions} defaultValue={farm?.status||'active'}/>
    <Field label="Farm Description" name="description" type="textarea" maxLength={2000} defaultValue={farm?.description}/>
    {children}
  </div></Panel>
}

export function FarmEditPage() {
  const {farmId}=useParams()
  const {data,error,reload}=useData<{farm:Farm}>(farmId?'/farms/'+farmId:'')
  if(!data||error)return <Pending error={error} retry={reload}/>
  return <FarmEditForm key={data.farm._id} farm={data.farm}/>
}

function FarmEditForm({farm}:{farm:Farm}) {
  const [locations,setLocations]=useState(()=>initialLocations(farm))
  const path='/farms/'+farm._id
  const form=useDirtyForm()
  const navigate=useNavigate()
  async function save(input:FormData) {
    await api.patch(path,{...farmValues(input,locations),expected_version:farm.metadata_version??0})
    navigate(path,{replace:true})
  }
  return <>
    <Bread items={ [['Farmers','/farmers'],[farm.name,path],['Edit Farm']] }/><Header title="Edit Farm" intro={farm.name}/>
    <FieldErrors.Provider value={form.fieldErrors}><form className="form registry-form" onChange={form.changed} onSubmit={e=>void form.submit(e,save)}>
      <FarmEditorFields farm={farm}/>
      <Panel title="Location"><div className="filter-grid"><Locations values={locations} change={value=>{form.changed();setLocations(value)}} free/></div></Panel>
      <FormActions form={form} back={path} submitLabel="Save changes"/>
    </form></FieldErrors.Provider>
  </>
}
