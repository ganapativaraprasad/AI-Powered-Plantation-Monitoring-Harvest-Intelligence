import { useState, type FormEvent } from 'react'
import { api, errorMessage, type User } from './api'
import { t } from './language'
import { Badge, Header, Panel } from './shared'
import { Facts } from './farmers/tables'

export function AccountProfile({user, signout}: {user: User; signout: () => Promise<void>}) {
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState('')
  const [changed, setChanged] = useState(false)
  const role = {admin:'Administrator', manager:'Manager', supervisor:'Supervisor', farmer:'Farmer'}[user.role]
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
  return <>
    <Header title="My Profile" intro="View your account details and manage your password."/>
    <Panel title="Account details"><Facts items={[
      ['Name', user.name], ['Email', user.email], ['Role', t(role)], ['Status', <Badge value="active"/>],
    ]}/></Panel>
    <Panel title="Change password">
      {changed ? <><p role="status">{t('Password changed. Sign in again with your new password.')}</p><button className="button" onClick={() => void signout().catch(err=>setError(errorMessage(err)))}>{t('Sign out')}</button></> :
        <form className="form" onSubmit={submit}><div className="filter-grid">
          <label>{t('Current password')}<input name="current" type="password" autoComplete="current-password" required maxLength={256}/></label>
          <label>{t('New Password')}<input name="password" type="password" autoComplete="new-password" required minLength={5} maxLength={256}/></label>
          <label>{t('Confirm Password')}<input name="confirm" type="password" autoComplete="new-password" required minLength={5} maxLength={256}/></label>
        </div><div className="actions"><button className="button" disabled={busy}>{t('Change password')}</button></div></form>}
      {error && <p role="alert" className="alert">{error}</p>}
    </Panel>
  </>
}
