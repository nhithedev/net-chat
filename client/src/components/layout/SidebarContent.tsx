import { useChat } from '../../hooks/ChatContext'
import { matchesQuery } from '../../lib/list'
import ConversationList from '../chat/ConversationList'
import EmptyState from '../common/EmptyState'
import FriendList from '../friends/FriendList'
import FriendsShortcut from '../friends/FriendsShortcut'
import OnlineList from '../friends/OnlineList'

// Chọn danh sách theo tab (F-UI-2), lọc theo tên khi có từ khóa; tab rỗng thì hiện trạng thái rỗng.
export default function SidebarContent() {
  const { state, actions } = useChat()
  const query = state.search.trim()
  const byName = <T extends { username: string; displayName: string }>(list: T[]) =>
    list.filter((user) => matchesQuery(query, user.displayName, user.username))

  const noResults = <EmptyState compact title="Không tìm thấy" text={`Không có kết quả cho “${query}”.`} />

  if (state.tab === 'discover') {
    const onlineUsers = byName(state.onlineUsers)
    if (query && onlineUsers.length === 0) return noResults
    return (
      <OnlineList
        users={onlineUsers}
        isFriend={(username) => state.relationOf(username) === 'friend'}
        onSelect={actions.openFriendInfo}
      />
    )
  }

  if (state.tab === 'friends') {
    if (!state.friends.length && !state.pendingIn.length && !state.pendingOut.length) {
      return <EmptyState compact title="Chưa có bạn bè" text="Thêm bạn để cùng trò chuyện." />
    }
    const friends = byName(state.friends)
    const pendingIn = byName(state.pendingIn)
    const pendingOut = byName(state.pendingOut)
    const shown = { all: friends, requests: pendingIn, sent: pendingOut }[state.friendFilter]
    if (query && shown.length === 0) return noResults
    return (
      <FriendList
        view={state.friendFilter}
        friends={friends}
        pendingIn={pendingIn}
        pendingOut={pendingOut}
        onMessage={actions.openFriend}
        onInfo={actions.openFriendInfo}
        onAccept={actions.acceptFriend}
        onReject={actions.rejectFriend}
      />
    )
  }

  if (state.conversations.length || state.invites.length) {
    const conversations = state.conversations.filter((item) => matchesQuery(query, item.name))
    const invites = state.invites.filter((invite) => matchesQuery(query, invite.name))
    if (query && conversations.length + invites.length === 0) return noResults
    return (
      <ConversationList
        conversations={conversations}
        invites={invites}
        activeKey={state.activeKey}
        activeInviteId={state.activeInviteId}
        onSelect={actions.openConversation}
        onSelectInvite={actions.openGroupInvite}
      />
    )
  }

  return (
    <EmptyState
      compact
      title="Chưa có cuộc trò chuyện"
      text="Chọn một người bạn hoặc tạo nhóm để bắt đầu nhắn tin."
      action={<FriendsShortcut />}
    />
  )
}
