import { useEffect, useId, useRef, useState, type FormEvent } from 'react'
import { Camera, Copy, Eye, EyeOff, LogOut, ShieldCheck } from 'lucide-react'
import { Link, useSearchParams } from 'react-router-dom'
import { api, errorMessage, type User } from './api'
import { t } from './language'
import { Badge, EditDialog, EditHistory, RecordDialog, PasswordField, Header, Panel, Pending, prettyDate, useData } from './shared'
import { ModalDialog, useConfirm } from './popups'
import './Profile.css'

type Preferences = {theme: 'light' | 'dark'; notifications_enabled: boolean}
export type AccountDetails = {
  organization_id: string; created_at?: string; work_phone?: string; job_title?: string;
  photo_updated_at?: string; preferences: Preferences;
  managers?: {_id: string; name: string; email: string}[];
  assigned_farms?: number; assigned_areas?: number;
}

export function AccountProfile({user, signout, telugu, chooseLanguage, account, onUserChange}: {
  user: User; signout: () => Promise<void>; telugu: boolean; chooseLanguage: (telugu: boolean) => void
  onUserChange: (user: User) => void
  account: ReturnType<typeof useData<AccountDetails>>
}) {
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState('')
  const [changed, setChanged] = useState(false)
  const [visible, setVisible] = useState(false)
  const [notice, setNotice] = useState('')
  const [profileBusy, setProfileBusy] = useState(false)
  const [profileError, setProfileError] = useState('')
  const [draftPreferences, setDraftPreferences] = useState<Preferences>()
  const [savedPreferences, setSavedPreferences] = useState<Preferences>()
  const [draftLanguage, setDraftLanguage] = useState<boolean>()
  const [settingsBusy, setSettingsBusy] = useState(false)
  const [settingsError, setSettingsError] = useState('')
  const photoInput = useRef<HTMLInputElement>(null)
  const [photoUrl, setPhotoUrl] = useState('')
  const details = account.data
  const [params, setParams] = useSearchParams()
  const editing = user.role !== 'farmer' && params.get('edit') === 'profile'
  const editableProfile = useData<User>(editing ? '/auth/me' : '')
  function showEditor(open: boolean) {
    const next = new URLSearchParams(params)
    if (open) next.set('edit', 'profile')
    else next.delete('edit')
    setParams(next, {replace: !open})
  }
  const sections = [
    ['details', 'Account details'],
    ...(user.role === 'supervisor' ? [['assignments', 'Assignments']] : []),
    ['settings', 'Settings'],
    ['security', 'Security'],
  ]
  const requestedSection = params.get('section')
  const section = sections.some(([id]) => id === requestedSection) ? requestedSection : 'details'
  const appliedPreferences = savedPreferences ?? details?.preferences
  const preferences = draftPreferences ?? appliedPreferences
  const selectedLanguage = draftLanguage ?? telugu
  const preferencesChanged = preferences?.theme !== appliedPreferences?.theme ||
    preferences?.notifications_enabled !== appliedPreferences?.notifications_enabled
  const settingsChanged = preferencesChanged || selectedLanguage !== telugu
  const photoVersion = details?.photo_updated_at
  const confirm = useConfirm()
  const role = {admin:'Administrator', manager:'Manager', supervisor:'Supervisor', farmer:'Farmer'}[user.role]
  const initials = user.name.trim().split(/\s+/).slice(0, 2).map(word => Array.from(word)[0]).join('').toLocaleUpperCase()
  useEffect(() => {
    setPhotoUrl('')
    if (!photoVersion) return
    const controller = new AbortController()
    let url = ''
    void api.get<Blob>('/account/me/photo', {responseType:'blob', signal:controller.signal}).then(({data}) => {
      if (controller.signal.aborted) return
      url = URL.createObjectURL(data)
      setPhotoUrl(url)
    }).catch(err => { if (!controller.signal.aborted) setProfileError(errorMessage(err)) })
    return () => { controller.abort(); if (url) URL.revokeObjectURL(url) }
  }, [photoVersion])
  async function updateProfile(save: () => Promise<unknown>) {
    setProfileBusy(true)
    setProfileError('')
    try { await save(); account.reload() }
    catch (err) { setProfileError(errorMessage(err)) }
    finally { setProfileBusy(false) }
  }
  function cancelSettings() {
    setDraftPreferences(undefined)
    setDraftLanguage(undefined)
    setSettingsError('')
  }
  async function saveSettings(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    if (!preferences || !settingsChanged || settingsBusy) return
    setSettingsBusy(true)
    setSettingsError('')
    try {
      if (preferencesChanged) {
        const {data} = await api.put<Preferences>('/account/me/preferences', preferences)
        setSavedPreferences(data)
        account.reload()
      }
      if (selectedLanguage !== telugu) chooseLanguage(selectedLanguage)
      cancelSettings()
    } catch (err) {
      setSettingsError(errorMessage(err))
    } finally {
      setSettingsBusy(false)
    }
  }
  async function copyEmail() {
    try {
      await navigator.clipboard.writeText(user.email)
      setNotice(t('Email copied.'))
    } catch {
      setNotice(t('Select the email address to copy it.'))
    }
  }
  async function leave() {
    if (!changed && !await confirm(t('Sign out of this device?'))) return
    setError('')
    try { await signout() } catch (err) { setError(errorMessage(err)) }
  }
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
  return <div className="account-profile">
    <Header title="My Profile" action={user.role === 'farmer' ?
      <Link className="button secondary" to="/my-profile/edit">{t('Edit Profile')}</Link> :
      <button className="button secondary" onClick={() => showEditor(true)}>{t('Edit Profile')}</button>}/>
    <section className="account-profile-identity" aria-label={t('Account details')}>
      <div className="account-avatar-control">
        {photoUrl ? <img className="account-profile-avatar" src={photoUrl} alt={user.name}/> :
          <span className="account-profile-avatar" aria-hidden="true">{initials}</span>}
        {details && <>
          <button type="button" className="account-camera-button" disabled={profileBusy}
            aria-label={t('Upload profile photo')} title={t('Upload profile photo')} onClick={() => photoInput.current?.click()}>
            <Camera size={15} aria-hidden="true"/>
          </button>
          <input ref={photoInput} hidden type="file" accept="image/jpeg,image/png,image/webp" disabled={profileBusy}
            onChange={event => {
              const file = event.currentTarget.files?.[0]
              event.currentTarget.value = ''
              if (!file) return
              if (file.size > 5_000_000) { setProfileError(t('Choose a valid profile photograph up to 5 MB.')); return }
              const body = new FormData()
              body.append('photo', file)
              void updateProfile(() => api.put('/account/me/photo', body))
            }}/>
        </>}
      </div>
      <div><h2>{user.name}</h2><p>{user.job_title ? user.job_title + ' · ' : ''}{t(role)}</p></div>
      <Badge value="active"/>
    </section>
    {profileError && <p role="alert" className="alert">{profileError}</p>}
    {editing && (editableProfile.data && !editableProfile.error ?
      <AccountEdit profile={editableProfile.data} close={() => showEditor(false)} saved={next => {
        onUserChange(next)
        account.reload()
      }}/> : <RecordDialog title="Edit Profile" onClose={() => showEditor(false)}>
        <Pending error={editableProfile.error} retry={editableProfile.reload}/>
      </RecordDialog>)}
    <nav className="tabs workflow-tabs" aria-label={t('Profile sections')}>
      {sections.map(([id, label]) => <Link key={id} to={id === 'details' ? '/account' : '/account?section=' + id}
        className={section === id ? 'active' : undefined} aria-current={section === id ? 'page' : undefined}>{t(label)}</Link>)}
    </nav>
    <div className="account-profile-content">
      <div className="account-details-view" hidden={section !== 'details'}>
        <div className="account-details-grid">
        <Panel title="Account details">
          <dl className="account-facts">
            <div className="account-fact-wide"><dt>{t('Sign-in email')}</dt>
            <dd className="account-email"><span>{user.email}</span>
              <button type="button" className="icon-button" aria-label={t('Copy email')} title={t('Copy email')}
                onClick={() => void copyEmail()}><Copy size={16} aria-hidden="true"/></button>
              {notice && <span role="status">{notice}</span>}
            </dd></div>
            <div><dt>{t('Account ID')}</dt><dd>{user._id}</dd></div>
            {details && <>
              <div><dt>{t('Organization')}</dt><dd>{details.organization_id}</dd></div>
              {details.created_at && <div><dt>{t('Account created')}</dt><dd>{prettyDate(details.created_at)}</dd></div>}
            </>}
          </dl>
          {photoVersion && <div className="actions">
            <button type="button" className="button secondary" disabled={profileBusy}
              onClick={async () => {
                if (await confirm(t('Remove profile photo?'))) await updateProfile(() => api.delete('/account/me/photo'))
              }}>{t('Remove photo')}</button>
          </div>}
        </Panel>
        {user.role !== 'farmer' && <Panel title="Staff details">
          <dl className="account-facts">
            <div><dt>{t('Staff code')}</dt><dd>{user.staff_code || '—'}</dd></div>
            <div><dt>{t('Work phone')}</dt><dd>{user.work_phone || details?.work_phone || '—'}</dd></div>
            <div><dt>{t('Job title')}</dt><dd>{user.job_title || details?.job_title || '—'}</dd></div>
            <div><dt>{t('Base district')}</dt><dd>{user.base_district || '—'}</dd></div>
            <div><dt>{t('Start date')}</dt><dd>{prettyDate(user.start_date)}</dd></div>
            <div><dt>{t('Preferred Language')}</dt><dd>{user.language === 'te' ? 'తెలుగు' : 'English'}</dd></div>
          </dl>
        </Panel>}
        </div>
        <EditHistory entries={user.profile_history}/>
      </div>
      {user.role === 'supervisor' && <div hidden={section !== 'assignments'}>
        {details ? <Panel title="Assignments">
          <dl>
            <dt>{t('Responsible Manager')}</dt>
            <dd>{details.managers?.length ? details.managers.map(manager =>
              <div key={manager._id}>{manager.name}<small>{manager.email}</small></div>) : '—'}</dd>
            <dt>{t('Assigned farms')}</dt><dd>{details.assigned_farms}</dd>
            <dt>{t('Assigned Areas')}</dt><dd>{details.assigned_areas}</dd>
          </dl>
          <Link className="button secondary" to="/areas">{t('Survey Areas')}</Link>
        </Panel> : <Pending error={account.error} retry={account.reload}/>}
      </div>}
      <div hidden={section !== 'settings'}>
        <Panel title="Settings">
          {!preferences ? <Pending error={account.error} retry={account.reload}/> : <form className="form" onSubmit={saveSettings}>
            <label>{t('Appearance')}<select value={preferences.theme} disabled={settingsBusy}
              onChange={event => {
                const theme = event.target.value as Preferences['theme']
                setDraftPreferences({...preferences, theme})
              }}>
              <option value="light">{t('Light theme')}</option><option value="dark">{t('Dark theme')}</option>
            </select></label>
            {user.role !== 'admin' && <label className="account-notification-toggle">
              <input type="checkbox" checked={preferences.notifications_enabled} disabled={settingsBusy} onChange={event => {
                const notifications_enabled = event.target.checked
                setDraftPreferences({...preferences, notifications_enabled})
              }}/>
              <span>{t('Receive in-app notifications')}</span>
            </label>}
            <div role="group" aria-label={t('Display language')}>
              <span>{t('Display language')}</span>
              <div className="account-language-options">
                <button type="button" disabled={settingsBusy} className={selectedLanguage ? 'button secondary' : 'button'} aria-pressed={!selectedLanguage} onClick={() => setDraftLanguage(false)}>English</button>
                <button type="button" disabled={settingsBusy} className={selectedLanguage ? 'button' : 'button secondary'} aria-pressed={selectedLanguage} onClick={() => setDraftLanguage(true)}>తెలుగు</button>
              </div>
            </div>
            {settingsError && <p className="alert" role="alert">{settingsError}</p>}
            <div className="actions account-settings-actions">
              <button type="submit" className="button" disabled={settingsBusy || !settingsChanged}>{t('Save changes')}</button>
              <button type="button" className="button secondary" disabled={settingsBusy || !settingsChanged} onClick={cancelSettings}>{t('Cancel')}</button>
            </div>
          </form>}
        </Panel>
      </div>
      <div hidden={section !== 'security'}>
      <Panel title="Security">
        <h3><ShieldCheck size={19} aria-hidden="true"/>{t('Change password')}</h3>
        {changed ? <p role="status">{t('Password changed. Sign in again with your new password.')}</p> :
          <form className="form" onSubmit={submit}>
            <label>{t('Current password')}<input name="current" type={visible ? 'text' : 'password'} autoComplete="current-password" required maxLength={256}/></label>
            <div className="account-profile-passwords">
              <label>{t('New Password')}<input name="password" type={visible ? 'text' : 'password'} autoComplete="new-password" required minLength={5} maxLength={256}/></label>
              <label>{t('Confirm Password')}<input name="confirm" type={visible ? 'text' : 'password'} autoComplete="new-password" required minLength={5} maxLength={256}/></label>
            </div>
            <div className="actions">
              <button className="button" disabled={busy}>{t('Change password')}</button>
              <button type="button" className="button secondary" onClick={() => setVisible(value => !value)}>
                {visible ? <EyeOff size={16}/> : <Eye size={16}/>} {t(visible ? 'Hide passwords' : 'Show passwords')}
              </button>
            </div>
          </form>}
        {error && <p role="alert" className="alert">{error}</p>}
        <div className="account-profile-session">
          <button type="button" className="button secondary" disabled={busy} onClick={() => void leave()}><LogOut size={16}/>{t('Sign out')}</button>
        </div>
      </Panel>
      </div>
    </div>
  </div>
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
