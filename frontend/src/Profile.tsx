import { useId, useState, type FormEvent } from 'react'
import { Link, useSearchParams } from 'react-router-dom'
import { api, errorMessage, type User } from './api'
import { t } from './language'
import { Badge, EditDialog, EditHistory, Header, Panel, PasswordField, Pending, RecordDialog, prettyDate, useData } from './shared'
import { Facts } from './farmers/tables'
import { ModalDialog } from './popups'

export function AccountProfile({user, signout, onUserChange}: {user: User; signout: () => Promise<void>;onUserChange:(user:User)=>void}) {
  const [params,setParams]=useSearchParams()
  const editingPassword=params.get('edit')==='password'
  const editingProfile=user.role!=='farmer'&&params.get('edit')==='profile'
  const profile=useData<User>(editingProfile?'/auth/me':'')
  function closeEditor(){setParams({}, {replace:true})}
  const role = {admin:'Administrator', manager:'Manager', supervisor:'Supervisor', farmer:'Farmer'}[user.role]
  return <>
    <Header title="My Profile" action={<div className="actions">
      {user.role==='farmer'?<Link className="button secondary" to="/my-profile/edit">{t('Edit Profile')}</Link>:
        <button type="button" className="button secondary" onClick={()=>setParams({edit:'profile'})}>{t('Edit Profile')}</button>}
      <button type="button" className="button secondary" onClick={()=>setParams({edit:'password'})}>{t('Edit Password')}</button>
    </div>}/>
    <Panel title="Account details"><Facts items={[
      ['Name', user.name], ['Sign-in email', user.email], ['Role', t(role)], ['Status', <Badge value="active"/>],
      ...(user.role==='farmer'?[]:[
        ['Staff code',user.staff_code||'—'],['Job title',user.job_title||'—'],['Work phone',user.work_phone||'—'],
        ['Base district',user.base_district||'—'],['Start date',prettyDate(user.start_date)],
      ] as [string,string][]),
    ]}/></Panel>
    <EditHistory entries={user.profile_history}/>
    {editingProfile&&(profile.error||!profile.data?<RecordDialog title={t('Edit Profile')} onClose={closeEditor}>
      <Pending error={profile.error} retry={profile.reload}/></RecordDialog>:<AccountEdit profile={profile.data} close={closeEditor} saved={onUserChange}/>)}
    {editingPassword&&<PasswordEditor signout={signout} close={closeEditor}/>}
  </>
}

export function PasswordEditor({signout,close}:{signout:()=>Promise<void>;close:()=>void}) {
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState('')
  const [changed, setChanged] = useState(false)
  const formId=useId()
  async function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault(); setError('')
    const fields = new FormData(event.currentTarget)
    if (fields.get('password') !== fields.get('confirm')) { setError(t('The passwords must match.')); return }
    setBusy(true)
    try {
      await api.post('/auth/me/password', {current_password: fields.get('current'), new_password: fields.get('password')})
      setChanged(true)
    } catch (err) { setError(errorMessage(err)) } finally { setBusy(false) }
  }
  function finish(){
    if(busy)return
    if(!changed){close();return}
    setBusy(true)
    void signout().catch(err=>setError(errorMessage(err))).finally(()=>setBusy(false))
  }
  return <ModalDialog title="Edit Password" className="record-dialog" onClose={finish} footer={changed?
    <button className="button" disabled={busy} type="button" onClick={finish}>{t('Sign out')}</button>:<>
      <button className="button secondary" disabled={busy} type="button" onClick={finish}>{t('Cancel')}</button>
      <button className="button" disabled={busy} type="submit" form={formId}>{t('Change password')}</button>
    </>}>
    {changed?<p role="status">{t('Password changed. Sign in again with your new password.')}</p>:
      <form className="form" id={formId} onSubmit={submit}>
        <PasswordField label="Current password" name="current" autoComplete="current-password" required autoFocus maxLength={256}/>
        <PasswordField label="New Password" name="password" autoComplete="new-password" required minLength={5} maxLength={256}/>
        <PasswordField label="Confirm Password" name="confirm" autoComplete="new-password" required minLength={5} maxLength={256}/>
      </form>}
    {error&&<p role="alert" className="alert">{error}</p>}
  </ModalDialog>
}

function AccountEdit({profile,close,saved}:{profile:User;close:()=>void;saved:(user:User)=>void}) {
  return <EditDialog title="Edit Profile" onClose={close} onSave={async fields=>{
    const {data}=await api.patch<User>('/auth/me/profile',{...Object.fromEntries(fields),expected_version:profile.profile_version??0})
    saved(data)
  }}><div className="filter-grid">
    <label>{t('Name')}<input name="name" defaultValue={profile.name} required maxLength={150} autoComplete="name"/></label>
    <label>{t('Work phone')}<input name="work_phone" type="tel" defaultValue={profile.work_phone||''} maxLength={24} autoComplete="tel"/></label>
    <label>{t('Base district')}<input name="base_district" defaultValue={profile.base_district||''} maxLength={100}/></label>
    <label>{t('Preferred Language')}<select name="language" defaultValue={profile.language||'en'}>
      <option value="en">English</option><option value="te">తెలుగు</option>
    </select></label>
  </div></EditDialog>
}
