import { useState, type FormEvent } from 'react'
import { Link } from 'react-router-dom'
import { api, errorMessage, type User } from './api'
import { t } from './language'
import { Badge, Header, Panel, Pending, RecordDialog, useData } from './shared'
import { FilterBar, FilterInput, Pager, Table, useTable, type Page } from './farmers/tables'
import { ModalDialog } from './popups'

type Person = { _id: string; name: string; email: string; role: 'manager' | 'supervisor'; active: boolean; farm_count: number; mobile?: string; job_title?: string }
type Farm = { _id: string; name: string; farmer_name: string; manager_name?: string; supervisor_name?: string; supervisor_id?: string; status: string }

function usePage<T>(path: string) {
  const [offset, setOffset] = useState(0)
  const [limit, setLimit] = useState(10)
  const [query, setQuery] = useState('')
  const result = useData<Page<T>>(path + (path.includes('?') ? '&' : '?') + new URLSearchParams({ offset: String(offset), limit: String(limit), q: query }))
  return { ...result, query, search: (value: string) => { setQuery(value); setOffset(0) },
    pager: { total: result.data?.total || 0, offset, limit, change: (start: number, size: number) => { setOffset(start); setLimit(size) } } }
}

function PersonPicker({ path, value, change }: { path: string; value?: Person; change: (person: Person) => void }) {
  const page = usePage<Person>(path)
  return <div className="form">
    <label>{t('Search staff')}<input value={page.query} onChange={e => page.search(e.target.value)}/></label>
    {page.error || !page.data ? <Pending error={page.error} retry={page.reload}/> : <>
      <Table items={page.data.items} onOpenRow={change} columns={[
        {label:'Select', value:person=><input className="assignment-radio" type="radio" aria-label={person.name} checked={value?._id===person._id} onChange={()=>change(person)}/>},
        {label:'Name', value:person=>person.name}, {label:'Email', value:person=>person.email},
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
    event.preventDefault(); setBusy(true); setError('')
    const fields = new FormData(event.currentTarget)
    try {
      await api.post('/administration/staff', { name: fields.get('name'), email: fields.get('email'), password: fields.get('password'), role, manager_id: manager?._id,
        mobile: fields.get('mobile'), job_title: fields.get('job_title') })
      setCreating(false); setManager(undefined); setNotice(t('Staff account created.')); page.reload()
    } catch (err) { setError(errorMessage(err)) } finally { setBusy(false) }
  }
  async function change(event: FormEvent<HTMLFormElement>) {
    event.preventDefault(); if (!editing) return
    const fields = new FormData(event.currentTarget)
    if (needsReason && !reason.trim()) return
    setBusy(true); setError('')
    try {
      await api.patch('/administration/staff/' + editing._id, {
        active: admin || active !== editing.active ? active : undefined,
        password: fields.get('password') || undefined,
        name: admin ? undefined : fields.get('name'),
        email: admin ? undefined : fields.get('email'),
        mobile: admin ? undefined : fields.get('mobile'),
        job_title: admin ? undefined : fields.get('job_title'),
        reason: needsReason ? reason.trim() : undefined,
      })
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
    </FilterBar>
    <Panel title={admin ? 'Staff accounts' : 'Supervisors'}>
      {page.error || !page.data ? <Pending error={page.error} retry={page.reload}/> : <>
        <Table items={page.data.items} onSort={controls.order} sort={controls.sort} direction={controls.direction} columns={[
          {label:'Name',key:'name',value:person=>person.name},{label:'Email',key:'email',value:person=>person.email},
          {label:'Role',key:'role',value:person=>t(person.role==='manager'?'Manager':'Supervisor')},
          {label:'Status',key:'active',value:person=><Badge value={person.active?'active':'inactive'}/>},
          {label:'Assigned farms',numeric:true,value:person=><Link to={'/farm-assignments?'+new URLSearchParams({[person.role+'_id']:person._id})}>{person.farm_count}</Link>},
          {label:'Actions',value:person=><button className="button secondary" onClick={()=>{setEditing(person);setActive(person.active);setReason('');setError('');setNotice('')}}>{t('Manage account')}</button>},
        ]}/>
        <Pager total={page.data.total} offset={controls.offset} limit={controls.limit} change={controls.turn}/>
      </>}
    </Panel>
    {creating && <RecordDialog title={t('Create staff account')} onClose={() => { if (!busy) setCreating(false) }}>
      <form className="form" onSubmit={create}>
        {admin && <label>{t('Role')}<select value={role} onChange={e => { setRole(e.target.value as typeof role); setManager(undefined) }}><option value="manager">{t('Manager')}</option><option value="supervisor">{t('Supervisor')}</option></select></label>}
        <label>{t('Name')}<input name="name" required maxLength={150}/></label>
        <label>{t('Email')}<input name="email" type="email" required maxLength={254}/></label>
        {role === 'supervisor' && <>
          <label>{t('Mobile Number')}<input name="mobile" type="tel" maxLength={24}/></label>
          <label>{t('Job title')}<input name="job_title" maxLength={100}/></label>
        </>}
        <label>{t('Password')}<input name="password" type="password" required minLength={5} maxLength={256} autoComplete="new-password"/></label>
        {admin && role === 'supervisor' && <><h3>{t('Responsible Manager')}</h3><PersonPicker path="/administration/staff?role=manager&active=true" value={manager} change={setManager}/></>}
        {error && <p role="alert" className="alert">{error}</p>}
        <button className="button" disabled={busy || (admin && role === 'supervisor' && !manager)}>{t('Create account')}</button>
      </form>
    </RecordDialog>}
    {editing && <RecordDialog title={editing.name} onClose={() => { if (!busy) setEditing(undefined) }}>
      <form className="form" onSubmit={change}>
        {!admin && <>
          <label>{t('Name')}<input name="name" required maxLength={150} defaultValue={editing.name}/></label>
          <label>{t('Email')}<input name="email" type="email" required maxLength={254} defaultValue={editing.email}/></label>
          <label>{t('Mobile Number')}<input name="mobile" type="tel" maxLength={24} defaultValue={editing.mobile}/></label>
          <label>{t('Job title')}<input name="job_title" maxLength={100} defaultValue={editing.job_title}/></label>
        </>}
        <label>{t('Status')}<select value={active ? 'active' : 'inactive'} onChange={event=>setActive(event.target.value === 'active')}><option value="active">{t('Active')}</option><option value="inactive">{t('Inactive')}</option></select></label>
        {needsReason && <label>{t('Deactivation reason')} *<textarea required maxLength={1000} rows={3} value={reason} onChange={event=>setReason(event.target.value)}/></label>}
        <label>{t('New password (optional)')}<input type="password" name="password" minLength={5} maxLength={256} autoComplete="new-password"/></label>
        {error && <p role="alert" className="alert">{error}</p>}
        <button className="button" disabled={busy || (needsReason && !reason.trim())}>{t('Save changes')}</button>
      </form>
    </RecordDialog>}
  </>
}

export function FarmAssignments() {
  const controls = useTable('/administration/farms', {}, 'name')
  const page = useData<Page<Farm>>(controls.url)
  const fields = {values:controls.draft, change:controls.setDraft}
  const [farm, setFarm] = useState<Farm>()
  const [person, setPerson] = useState<Person>()
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState('')
  const [notice, setNotice] = useState('')
  async function assign() {
    if (!farm || !person) return
    setBusy(true); setError('')
    try {
      await api.put('/administration/farms/' + farm._id + '/assignment', { supervisor_id: person._id, expected_supervisor_id: farm.supervisor_id || null })
      setFarm(undefined); setNotice(t('Farm assignment saved.')); page.reload()
    } catch (err) { setError(errorMessage(err)) } finally { setBusy(false) }
  }
  return <>
    <Header title="Farm assignments" intro="Assign registered farms to supervisors and see who is responsible."/>
    {notice && <p role="status" className="badge positive">{notice}</p>}
    <FilterBar controls={controls} openByDefault>
      <FilterInput label="Search farms" name="q" {...fields}/><FilterInput label="Farm ID" name="_id" {...fields}/><FilterInput label="Farm Name" name="name" {...fields}/>
      <FilterInput label="Farmer" name="farmer_name" {...fields}/><FilterInput label="Manager" name="manager_name" {...fields}/><FilterInput label="Supervisor" name="supervisor_name" {...fields}/>
      <FilterInput label="Status" name="status" options={ [['active','Active'],['inactive','Inactive']] } {...fields}/>
    </FilterBar>
    <Panel title="Registered farms">
      {page.error || !page.data ? <Pending error={page.error} retry={page.reload}/> : <>
        <Table items={page.data.items} onSort={controls.order} sort={controls.sort} direction={controls.direction} columns={[
          {label:'Farm ID',key:'_id',value:row=>row._id},{label:'Farm Name',key:'name',value:row=>row.name},
          {label:'Farmer',key:'farmer_name',value:row=>row.farmer_name},{label:'Manager',value:row=>row.manager_name||'—'},
          {label:'Supervisor',value:row=>row.supervisor_name||t('Unassigned')},{label:'Status',key:'status',value:row=><Badge value={row.status}/>},
          {label:'Actions',value:row=><button className="button secondary" onClick={()=>{setFarm(row);setPerson(undefined);setError('');setNotice('')}}>{t('Assign supervisor')}</button>},
        ]}/>
        <Pager total={page.data.total} offset={controls.offset} limit={controls.limit} change={controls.turn}/>
      </>}
    </Panel>
    {farm && <ModalDialog className="record-dialog" title={t('Assign supervisor') + ' · ' + farm.name} onClose={() => { if (!busy) setFarm(undefined) }} footer={<>
      <button type="button" className="button secondary" disabled={busy} onClick={()=>setFarm(undefined)}>{t('Cancel')}</button>
      <button className="button" disabled={busy || !person || person._id === farm.supervisor_id} onClick={() => void assign()}>{t('Save assignment')}</button>
    </>}>
      <p>{t('Current supervisor')}: {farm.supervisor_name || t('Unassigned')}</p>
      <PersonPicker path={'/administration/farms/' + farm._id + '/supervisors'} value={person} change={setPerson}/>
      {error && <p role="alert" className="alert">{error}</p>}
    </ModalDialog>}
  </>
}
