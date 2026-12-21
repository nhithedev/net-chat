import { useState } from 'react'
import Button from '../components/common/Button'
import ToastHost from '../components/common/ToastHost'
import ActivityLogToggle from '../components/layout/ActivityLogToggle'
import AccountInsightsPanel from '../components/settings/AccountInsightsPanel'
import ChangePasswordDialog from '../components/settings/ChangePasswordDialog'
import LogoutDialog from '../components/settings/LogoutDialog'
import ProfilePanel from '../components/settings/ProfilePanel'
import useAccountPrototype from '../hooks/useAccountPrototype'
import type { Account, Friend } from '../types/domain'
import './UserLayout.css'

type UserLayoutProps = {
  user: Account
  friends: Friend[]
  onBack: () => void
  onUserChange: (account: Account) => void
  onLogout: () => void
}

type DialogName = 'password' | 'logout'

export default function UserLayout({ user, friends, onBack, onUserChange, onLogout }: UserLayoutProps) {
  const [dialog, setDialog] = useState<DialogName | null>(null)
  const { state, actions } = useAccountPrototype(user, { onLogout, onProfileChange: onUserChange })
  const closeDialog = () => setDialog(null)

  return (
    <main className="user-layout">
      <header className="row user-layout__header">
        <Button shape="icon" variant="outline" icon="back" ariaLabel="Quay lại màn chính" onClick={onBack} />
        <h1 className="grow">Tài khoản của tôi</h1>
        <ActivityLogToggle />
      </header>
      <div className="user-layout__grid">
        <ProfilePanel
          user={state.profile}
          onSave={actions.saveProfile}
          onPassword={() => setDialog('password')}
          onLogout={() => setDialog('logout')}
        />
        <AccountInsightsPanel friends={friends} />
      </div>
      <ChangePasswordDialog open={dialog === 'password'} onClose={closeDialog} onSubmit={actions.changePassword} />
      <LogoutDialog open={dialog === 'logout'} onClose={closeDialog} onConfirm={actions.logout} />
      <ToastHost toasts={state.toasts} onDismiss={actions.dismissToast} />
    </main>
  )
}
