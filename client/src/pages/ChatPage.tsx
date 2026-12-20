import { useState } from 'react'
import ChatView from '../components/chat/ChatView'
import EmptyState from '../components/common/EmptyState'
import ToastHost from '../components/common/ToastHost'
import AddFriendDialog from '../components/friends/AddFriendDialog'
import FriendsShortcut from '../components/friends/FriendsShortcut'
import CreateGroupDialog from '../components/groups/CreateGroupDialog'
import InviteToGroupDialog from '../components/groups/InviteToGroupDialog'
import KickedNotice from '../components/groups/KickedNotice'
import ConversationInfoDialog from '../components/layout/ConversationInfoDialog'
import GlobalStatusArea from '../components/layout/GlobalStatusArea'
import Sidebar from '../components/layout/Sidebar'
import { ChatContext } from '../hooks/ChatContext'
import useChatPrototype from '../hooks/useChatPrototype'
import useConnectionStatus from '../hooks/useConnectionStatus'
import useMockPresence from '../hooks/useMockPresence'
import type { Account } from '../types/domain'
import type { KickReason } from '../types/protocol'
import './ChatPage.css'

type ChatPageProps = {
  user: Account
  onSessionExpired: () => void
  onOpenAccount: () => void
  onKicked: (reason: KickReason) => void
  onDisconnected: (reason: KickReason) => void
}

type DialogName = 'addFriend' | 'createGroup' | 'invite'

export default function ChatPage({ user, onSessionExpired, onOpenAccount, onKicked, onDisconnected }: ChatPageProps) {
  const connection = useConnectionStatus({ onSessionExpired, onDisconnected, onKicked })
  const chat = useChatPrototype(user, connection.status)
  const [dialog, setDialog] = useState<DialogName | null>(null)
  const { state, actions } = chat

  // Trình duyệt: giả lập bạn bè lên/xuống mạng (thay cho EVT_USER_ONLINE/OFFLINE). Không ghi log hoạt động:
  // client chỉ thấy việc của chính nó.
  useMockPresence(state.live ? [] : state.userDirectory, actions.setUserPresence)
  const closeDialog = () => setDialog(null)

  return (
    <ChatContext.Provider value={chat}>
      <main className="chat-shell">
        <GlobalStatusArea connectionStatus={connection.status} offlineCount={state.offlineCount} offlineHasMore={state.offlineHasMore} />
        <div className="chat-page" data-conversation={state.activeConversation ? '' : undefined}>
          <Sidebar
            user={user}
            online={connection.status === 'open' || connection.status === 'restored'}
            onSettings={onOpenAccount}
            onAddFriend={() => setDialog('addFriend')}
            onCreateGroup={() => setDialog('createGroup')}
          />
          <section className="chat-page__main">
            {state.activeConversation ? (
              <ChatView
                conversation={state.activeConversation}
                currentUser={user.username}
                onSend={actions.sendMessage}
                onClose={actions.closeConversation}
                onInfo={actions.openInfo}
                onAcceptInvite={actions.acceptGroupInvite}
                onDeclineInvite={actions.declineGroupInvite}
              />
            ) : (
              <EmptyState
                title="Chọn một cuộc trò chuyện"
                text="Chọn bạn bè hoặc nhóm từ thanh bên để bắt đầu."
                action={state.tab === 'friends' ? undefined : <FriendsShortcut />}
              />
            )}
          </section>
        </div>
        <ConversationInfoDialog currentUser={user.username} onInvite={() => setDialog('invite')} />
        <AddFriendDialog open={dialog === 'addFriend'} search={actions.searchUsers} onClose={closeDialog} onSubmit={actions.sendFriendRequest} />
        <CreateGroupDialog open={dialog === 'createGroup'} onClose={closeDialog} onSubmit={actions.createGroup} />
        <InviteToGroupDialog open={dialog === 'invite'} users={state.inviteCandidates} full={state.groupFull} onClose={closeDialog} onSubmit={actions.inviteToGroup} />
        {state.kickedGroup && <KickedNotice groupName={state.kickedGroup.name} onClose={actions.clearKickedNotice} />}
        <ToastHost toasts={state.toasts} onDismiss={actions.dismissToast} />
      </main>
    </ChatContext.Provider>
  )
}
