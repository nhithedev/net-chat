import type { ConversationSummary, GroupInvite } from '../../types/domain'
import GroupInviteCard from '../groups/GroupInviteCard'
import ConversationItem from './ConversationItem'

type ConversationListProps = {
  conversations: ConversationSummary[]
  invites: GroupInvite[]
  activeKey: string | null
  activeInviteId: number | null
  onSelect: (item: ConversationSummary) => void
  onSelectInvite: (invite: GroupInvite) => void
}

// Chat 1-1 và nhóm chung một danh sách; lời mời nhóm đang chờ nằm trên cùng.
export default function ConversationList({
  conversations,
  invites,
  activeKey,
  activeInviteId,
  onSelect,
  onSelectInvite,
}: ConversationListProps) {
  return (
    <div className="stack" data-gap="1">
      {invites.length > 0 && (
        <>
          <small className="subtle list-label">Lời mời nhóm</small>
          <ul className="stack" data-gap="1">
            {invites.map((invite) => (
              <GroupInviteCard
                key={invite.groupId}
                invite={invite}
                selected={invite.groupId === activeInviteId}
                onSelect={onSelectInvite}
              />
            ))}
          </ul>
          {conversations.length > 0 && <small className="subtle list-label">Trò chuyện</small>}
        </>
      )}
      {conversations.map((item) => (
        <ConversationItem key={item.key} item={item} selected={item.key === activeKey} onSelect={onSelect} />
      ))}
    </div>
  )
}
