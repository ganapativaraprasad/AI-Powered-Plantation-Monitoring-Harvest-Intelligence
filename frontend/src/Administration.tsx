import { useId, useState, type FormEvent } from 'react'
import { Link } from 'react-router-dom'
import { api, errorMessage, type User } from './api'
import { t } from './language'
import { Badge, Header, Panel, PasswordField, Pending, RecordDialog, useData } from './shared'
import { FilterBar, FilterInput, Pager, Table, useTable, type Page } from './farmers/tables'

export type Person = { _id: string; name: string; email: string; role: 'manager' | 'supervisor'; active: boolean; farm_count: number;
  staff_code?:string; job_title?:string; work_phone?:string; base_district?:string; language?:string; start_date?:string|null; open_surveys:number;profile_version?:number }
const staffFields = [
  ['staff_code','Staff code',30],['job_title','Job title',100],['work_phone','Work phone',24],['base_district','Base district',100],
] as const

function StaffFields({person}:{person?:Person}) {
  return <div className="filter-grid">
    <label>{t('Name')}<input name="name" defaultValue={person?.name} required maxLength={150} autoComplete="name"/></label>
    <label>{t('Email')}<input name="email" type="email" defaultValue={person?.email} required maxLength={254} autoComplete="email"/></label>
    {staffFields.map(([key,text,max])=><label key={key}>{t(text)}<input name={key} type={key==='work_phone'?'tel':'text'}
      defaultValue={person?.[key]} maxLength={max} pattern={key==='staff_code'?'[A-Za-z0-9][A-Za-z0-9_\\-]*':undefined}/></label>)}
    <label>{t('Start date')}<input name="start_date" type="date" defaultValue={person?.start_date||''}/></label>
    <label>{t('Preferred language')}<select name="language" defaultValue={person?.language||'en'}>
      <option value="en">{t('English')}</option><option value="te">{t('Telugu')}</option>
    </select></label>
  </div>
}

function staffPayload(fields:FormData) {
  return {...Object.fromEntries(['name','email','language',...staffFields.map(([key])=>key)].map(key=>[key,String(fields.get(key)||'').trim()])),
    start_date:fields.get('start_date')||null}
}

function usePage<T>(path: string) {
  const [offset, setOffset] = useState(0)
  const [limit, setLimit] = useState(10)
  const [query, setQuery] = useState('')
  const result = useData<Page<T>>(path + (path.includes('?') ? '&' : '?') + new URLSearchParams({ offset: String(offset), limit: String(limit), q: query }))
  return { ...result, query, search: (value: string) => { setQuery(value); setOffset(0) },
    pager: { total: result.data?.total || 0, offset, limit, change: (start: number, size: number) => { setOffset(start); setLimit(size) } } }
}

export function PersonPicker({ path, value, change, workload=false }: { path: string; value?: Person; change: (person: Person) => void; workload?:boolean }) {
  const page = usePage<Person>(path)
  const radioGroup=useId()
  return <div className="form">
    <label>{t('Search staff')}<input value={page.query} onChange={e => page.search(e.target.value)}/></label>
    {page.error || !page.data ? <Pending error={page.error} retry={page.reload}/> : <>
      <Table items={page.data.items} onOpenRow={change} columns={[
        {label:'Select', value:person=><input className="assignment-radio" type="radio" name={radioGroup} aria-label={person.name} checked={value?._id===person._id} onChange={()=>change(person)}/>},
        {label:'Name', value:person=><><strong>{person.name}</strong>{person.staff_code&&<small>{person.staff_code}</small>}</>},
        {label:'Email', value:person=><>{person.email}{person.base_district&&<small>{person.base_district}</small>}</>},
        ...(workload?[
          {label:'Assigned farms',numeric:true,value:(person:Person)=>person.farm_count},
          {label:'Open surveys',numeric:true,value:(person:Person)=>person.open_surveys},
        ]:[]),
      ]}/>
      <Pager {...page.pager}/>
    </>}
  </div>
}

export function StaffManagement({ user }: { user: User }) {
  const admin = user.role === 'admin'
  const controls = useTable('/administration/staff', {}, 'name')
  const page = useData<Page<Person>>(controls.url)
  const fields = {values:controls.draft, change:controls.setDraft}
  const [creating, setCreating] = useState(false)
  const [role, setRole] = useState<'manager' | 'supervisor'>(admin ? 'manager' : 'supervisor')
  const [manager, setManager] = useState<Person>()
  const [editing, setEditing] = useState<Person>()
  const [active, setActive] = useState(true)
  const [reason, setReason] = useState('')
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState('')
  const [notice, setNotice] = useState('')
  const needsReason = !admin && editing?.active && !active
  async function create(event: FormEvent<HTMLFormElement>) {
    event.preventDefault(); setError('')
    const fields = new FormData(event.currentTarget)
    if(fields.get('password')!==fields.get('confirm')){setError(t('The passwords must match.'));return}
    setBusy(true)
    try {
      await api.post('/administration/staff', { ...staffPayload(fields), password: fields.get('password'), role, manager_id: manager?._id })
      setCreating(false); setManager(undefined); setNotice(t('Staff account created.')); page.reload()
    } catch (err) { setError(errorMessage(err)) } finally { setBusy(false) }
  }
  async function change(event: FormEvent<HTMLFormElement>) {
    event.preventDefault(); if (!editing) return
    const fields = new FormData(event.currentTarget)
    if (needsReason && !reason.trim()) return
    setError('')
    if(fields.get('password')!==fields.get('confirm')){setError(t('The passwords must match.'));return}
    setBusy(true)
    try {
      await api.patch('/administration/staff/' + editing._id, { ...staffPayload(fields), active, reason: needsReason ? reason.trim() : undefined,
        password: fields.get('password') || undefined,expected_version:editing.profile_version??0 })
      setEditing(undefined); setNotice(t('Staff account updated.')); page.reload()
    } catch (err) { setError(errorMessage(err)) } finally { setBusy(false) }
  }
  return <>
    <Header title={admin ? 'Staff management' : 'Supervisor management'} intro="Create accounts, manage access and view assigned farms."
      action={<button className="button" onClick={() => { setCreating(true); setError(''); setNotice('') }}>{t(admin ? 'Create staff account' : 'Create supervisor')}</button>}/>
    {notice && <p role="status" className="badge positive">{notice}</p>}
    <FilterBar controls={controls} openByDefault>
      <FilterInput label="Search staff" name="q" {...fields}/><FilterInput label="Name" name="name" {...fields}/><FilterInput label="Email" name="email" {...fields}/>
      {admin&&<FilterInput label="Role" name="role" options={ [['manager','Manager'],['supervisor','Supervisor']] } {...fields}/>}
      <FilterInput label="Status" name="active" options={ [['true','Active'],['false','Inactive']] } {...fields}/>
      <FilterInput label="Staff code" name="staff_code" {...fields}/><FilterInput label="Base district" name="base_district" {...fields}/>
      <FilterInput label="Job title" name="job_title" {...fields}/>
      <FilterInput label="Farm coverage" name="farm_coverage" options={[['assigned','Has assigned farms'],['unassigned','No assigned farms']]} {...fields}/>
    </FilterBar>
    <Panel title={admin ? 'Staff accounts' : 'Supervisors'}>
      {page.error || !page.data ? <Pending error={page.error} retry={page.reload}/> : <>
        <Table items={page.data.items} onSort={controls.order} sort={controls.sort} direction={controls.direction} columns={[
          {label:'Name',key:'name',value:person=><><strong>{person.name}</strong>{person.staff_code&&<small>{person.staff_code}</small>}</>},
          {label:'Contact',key:'email',value:person=><>{person.email}{person.work_phone&&<small>{person.work_phone}</small>}</>},
          {label:'Role',key:'role',value:person=><>{t(person.role==='manager'?'Manager':'Supervisor')}{person.job_title&&<small>{person.job_title}</small>}</>},
          {label:'Base district',key:'base_district',value:person=>person.base_district||'—'},
          {label:'Status',key:'active',value:person=><Badge value={person.active?'active':'inactive'}/>},
          {label:'Assigned farms',numeric:true,value:person=><Link to={'/farm-assignments?'+new URLSearchParams({[person.role+'_id']:person._id})}>{person.farm_count}</Link>},
          {label:'Open surveys',numeric:true,value:person=>!admin&&person.open_surveys>0?<Link to={'/history?'+new URLSearchParams({supervisor:person._id,supervisor_name:person.name,open_only:'true',assigned_only:'true'})}>{person.open_surveys}</Link>:person.open_surveys},
          {label:'Actions',value:person=><button className="button secondary" onClick={()=>{setEditing(person);setActive(person.active);setReason('');setError('');setNotice('')}}>{t(person.role==='supervisor'?'Edit Supervisor':'Manage account')}</button>},
        ]}/>
        <Pager total={page.data.total} offset={controls.offset} limit={controls.limit} change={controls.turn}/>
      </>}
    </Panel>
    {creating && <RecordDialog title={t(admin?'Create staff account':'Create supervisor')} onClose={() => { if (!busy) setCreating(false) }}>
      <form className="form" onSubmit={create}>
        {admin && <label>{t('Role')}<select value={role} onChange={e => { setRole(e.target.value as typeof role); setManager(undefined) }}><option value="manager">{t('Manager')}</option><option value="supervisor">{t('Supervisor')}</option></select></label>}
        <StaffFields/>
        <div className="filter-grid"><PasswordField label="Password" name="password" required minLength={5} maxLength={256} autoComplete="new-password"/>
          <PasswordField label="Confirm Password" name="confirm" required minLength={5} maxLength={256} autoComplete="new-password"/></div>
        {admin && role === 'supervisor' && <><h3>{t('Responsible Manager')}</h3><PersonPicker path="/administration/staff?role=manager&active=true" value={manager} change={setManager}/></>}
        {error && <p role="alert" className="alert">{error}</p>}
        <button className="button" disabled={busy || (admin && role === 'supervisor' && !manager)}>{t('Create account')}</button>
      </form>
    </RecordDialog>}
    {editing && <RecordDialog title={editing.name} onClose={() => { if (!busy) setEditing(undefined) }}>
      <form className="form" onSubmit={change}>
        <StaffFields person={editing}/>
        <label>{t('Status')}<select value={active ? 'active' : 'inactive'} onChange={event=>setActive(event.target.value==='active')}><option value="active">{t('Active')}</option><option value="inactive">{t('Inactive')}</option></select></label>
        {needsReason && <label>{t('Deactivation reason')} *<textarea required maxLength={1000} rows={3} value={reason} onChange={event=>setReason(event.target.value)}/></label>}
        <details><summary>{t('Edit password')}</summary><div className="filter-grid">
          <PasswordField label="New password (optional)" name="password" minLength={5} maxLength={256} autoComplete="new-password"/>
          <PasswordField label="Confirm Password" name="confirm" minLength={5} maxLength={256} autoComplete="new-password"/>
        </div></details>
        {error && <p role="alert" className="alert">{error}</p>}
        <button className="button" disabled={busy || (needsReason && !reason.trim())}>{t('Save changes')}</button>
      </form>
    </RecordDialog>}
  </>
}
