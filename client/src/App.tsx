import { useEffect, useState } from 'react'
import SessionRestoring from './components/auth/SessionRestoring'
import DisconnectedScreen from './components/feedback/DisconnectedScreen'
import KickedScreen from './components/feedback/KickedScreen'
import ActivityLogPanel from './components/layout/ActivityLogPanel'
import { ActivityLogContext } from './hooks/ActivityLogContext'
import useActivityLogStore from './hooks/useActivityLogStore'
import { eventForKick } from './lib/activity'
import './lib/netchat'
import { addUnique, removeBy } from './lib/list'
import AuthPage from './pages/AuthPage'
import ChatPage from './pages/ChatPage'
import UserLayout from './pages/UserLayout'
import type { Account, User } from './types/domain'
import type { KickReason } from './types/protocol'

type FatalState = { kind: 'kicked' | 'disconnected'; reason: KickReason }

const RESTORE_MS = 800

export default function App() {
  const [registeredAccount, setRegisteredAccount] = useState<Account | null>(null)
  const [currentUser, setCurrentUser] = useState<Account | null>(null)
  const [screen, setScreen] = useState<'chat' | 'account'>('chat')
  const [fatalState, setFatalState] = useState<FatalState | null>(null)
  const [restoring, setRestoring] = useState(() => window.netchat !== undefined)
  const [blockedUsers, setBlockedUsers] = useState<User[]>([])
  const activity = useActivityLogStore(currentUser?.username)

  // F5: kết nối TCP vẫn nằm ở lõi, chỉ cần hỏi main xem đang đăng nhập ai.
  useEffect(() => {
    const api = window.netchat
    if (!api) return
    void api.getSession().then((session) => {
      if (session) setCurrentUser({ username: session.username, displayName: session.display_name, password: '' })
      setRestoring(false)
    })
  }, [])

  // Quay về màn đăng nhập. Gửi LOGOUT để server hủy token và báo bạn bè offline;
  // khi kết nối đã mất (bị đá, hết phiên) request tự thất bại và disconnect dọn nốt.
  function logout() {
    const api = window.netchat
    if (api) void api.request('LOGOUT').then(() => api.disconnect())
    setCurrentUser(null)
    setScreen('chat')
    setFatalState(null)
    activity.connect()
  }

  function fail(kind: FatalState['kind'], reason: KickReason) {
    activity.log(eventForKick(reason), { detail: { reason } })
    setFatalState({ kind, reason })
  }

  function retryConnection() {
    if (window.netchat) return logout() // phiên đã mất, phải đăng nhập lại
    setFatalState(null)
    setRestoring(true)
    window.setTimeout(() => setRestoring(false), RESTORE_MS)
  }

  function renderPage() {
    if (fatalState?.kind === 'kicked') return <KickedScreen onLogin={logout} />
    if (fatalState?.kind === 'disconnected') return <DisconnectedScreen reason={fatalState.reason} onRetry={retryConnection} />
    if (restoring) return <SessionRestoring />

    if (!currentUser) {
      return <AuthPage registeredAccount={registeredAccount} onRegistered={setRegisteredAccount} onAuthenticated={setCurrentUser} />
    }

    const account =
      screen === 'account' ? (
        <UserLayout
          user={currentUser}
          blockedUsers={blockedUsers}
          onBack={() => setScreen('chat')}
          onUserChange={setCurrentUser}
          onUnblock={(user) => setBlockedUsers((current) => removeBy(current, (item) => item.username, user.username))}
          onLogout={() => {
            activity.log('logout')
            logout()
          }}
          onDelete={() => {
            activity.log('logout')
            setRegisteredAccount(null)
            logout()
          }}
        />
      ) : null

    return (
      <>
        <div style={{ display: account ? 'none' : 'contents' }}>
          <ChatPage
            user={currentUser}
            onSessionExpired={logout}
            onOpenAccount={() => setScreen('account')}
            onKicked={(reason) => fail('kicked', reason)}
            onDisconnected={(reason) => fail('disconnected', reason)}
            onBlockUser={(user) => setBlockedUsers((current) => addUnique(current, user, (item) => item.username))}
          />
        </div>
        {account}
      </>
    )
  }

  return (
    <ActivityLogContext.Provider value={activity}>
      {renderPage()}
      <ActivityLogPanel />
    </ActivityLogContext.Provider>
  )
}
