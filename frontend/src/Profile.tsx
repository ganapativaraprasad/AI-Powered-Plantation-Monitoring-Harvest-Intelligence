import { useEffect, useRef, useState, type FormEvent } from 'react'
import { Camera, Copy, Eye, EyeOff, LogOut, ShieldCheck } from 'lucide-react'
import { Link, useSearchParams } from 'react-router-dom'
import { api, errorMessage, type User } from './api'
import { t } from './language'
import { Badge, Header, Panel, Pending, prettyDate, useData } from './shared'
import { useConfirm } from './popups'
import './Profile.css'

type Preferences = {theme: 'light' | 'dark'; notifications_enabled: boolean}
export type AccountDetails = {
  organization_id: string; created_at?: string; mobile?: string; job_title?: string;
  photo_updated_at?: string; preferences: Preferences;
  managers?: {_id: string; name: string; email: string}[];
  assigned_farms?: number; assigned_areas?: number;
}

export function AccountProfile({user, signout, telugu, chooseLanguage, account}: {
  user: User; signout: () => Promise<void>; telugu: boolean; chooseLanguage: (telugu: boolean) => void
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
  const photoInput = useRef<HTMLInputElement>(null)
  const [photoUrl, setPhotoUrl] = useState('')
  const details = account.data
  const [params] = useSearchParams()
  const sections = [
    ['details', 'Account details'],
    ...(user.role === 'supervisor' ? [['assignments', 'Assignments']] : []),
    ['settings', 'Settings'],
    ['security', 'Security'],
  ]
  const requestedSection = params.get('section')
  const section = sections.some(([id]) => id === requestedSection) ? requestedSection : 'details'
  const preferences = draftPreferences ?? details?.preferences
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
  useEffect(() => { setDraftPreferences(undefined) }, [details])
  async function updateProfile(save: () => Promise<unknown>) {
    setProfileBusy(true)
    setProfileError('')
    try { await save(); account.reload() }
    catch (err) { setDraftPreferences(undefined); setProfileError(errorMessage(err)) }
    finally { setProfileBusy(false) }
  }
  function savePreferences(next: Preferences) {
    setDraftPreferences(next)
    void updateProfile(() => api.put('/account/me/preferences', next))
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
    <Header title="My Profile"/>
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
      <div><h2>{user.name}</h2><p>{details?.job_title ? details.job_title + ' · ' : ''}{t(role)}</p></div>
      <Badge value="active"/>
    </section>
    {profileError && <p role="alert" className="alert">{profileError}</p>}
    <nav className="tabs workflow-tabs" aria-label={t('Profile sections')}>
      {sections.map(([id, label]) => <Link key={id} to={id === 'details' ? '/account' : '/account?section=' + id}
        className={section === id ? 'active' : undefined} aria-current={section === id ? 'page' : undefined}>{t(label)}</Link>)}
    </nav>
    <div className="account-profile-content">
      <div hidden={section !== 'details'}>
        <Panel title="Account details">
          <dl>
            <dt>{t('Sign-in email')}</dt>
            <dd className="account-email"><span>{user.email}</span>
              <button type="button" className="icon-button" aria-label={t('Copy email')} title={t('Copy email')}
                onClick={() => void copyEmail()}><Copy size={16} aria-hidden="true"/></button>
              {notice && <span role="status">{notice}</span>}
            </dd>
            <dt>{t('Account ID')}</dt><dd>{user._id}</dd>
            {details && <>
              <dt>{t('Organization')}</dt><dd>{details.organization_id}</dd>
              {details.created_at && <><dt>{t('Account created')}</dt><dd>{prettyDate(details.created_at)}</dd></>}
              {user.role === 'supervisor' && <>
                <dt>{t('Mobile Number')}</dt><dd>{details.mobile || '—'}</dd>
                <dt>{t('Job title')}</dt><dd>{details.job_title || '—'}</dd>
              </>}
            </>}
          </dl>
          {photoVersion && <div className="actions">
            <button type="button" className="button secondary" disabled={profileBusy}
              onClick={async () => {
                if (await confirm(t('Remove profile photo?'))) await updateProfile(() => api.delete('/account/me/photo'))
              }}>{t('Remove photo')}</button>
          </div>}
        </Panel>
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
          {!preferences ? <Pending error={account.error} retry={account.reload}/> : <div className="form">
            <label>{t('Appearance')}<select value={preferences.theme} disabled={profileBusy}
              onChange={event => {
                const theme = event.target.value as Preferences['theme']
                savePreferences({...preferences, theme})
              }}>
              <option value="light">{t('Light theme')}</option><option value="dark">{t('Dark theme')}</option>
            </select></label>
            {user.role !== 'admin' && <label className="account-notification-toggle">
              <input type="checkbox" checked={preferences.notifications_enabled} disabled={profileBusy} onChange={event => {
                const notifications_enabled = event.target.checked
                savePreferences({...preferences, notifications_enabled})
              }}/>
              <span>{t('Receive in-app notifications')}</span>
            </label>}
          </div>}
          <div className="actions" role="group" aria-label={t('Display language')}>
            <button type="button" className={telugu ? 'button secondary' : 'button'} aria-pressed={!telugu} onClick={() => chooseLanguage(false)}>English</button>
            <button type="button" className={telugu ? 'button' : 'button secondary'} aria-pressed={telugu} onClick={() => chooseLanguage(true)}>తెలుగు</button>
          </div>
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
