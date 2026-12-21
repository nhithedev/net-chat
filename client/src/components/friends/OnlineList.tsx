import type { Friend } from '../../types/domain'
import Avatar from '../common/Avatar'
import EmptyState from '../common/EmptyState'
import ListRow from '../common/ListRow'
import RelationBadge from '../common/RelationBadge'

type OnlineListProps = {
  users: Friend[]
  isFriend: (username: string) => boolean
  onSelect: (user: Friend) => void
}

// F-PRE-1: mọi user đang online trong hệ thống (ONLINE_LIST), không riêng bạn bè.
// Cùng bố cục với danh sách tin nhắn: nhãn nhỏ rồi các hàng, cuộn trong sidebar.
export default function OnlineList({ users, isFriend, onSelect }: OnlineListProps) {
  if (users.length === 0) return <EmptyState compact icon={null} text="Hiện chưa có ai online." />

  return (
    <div className="stack" data-gap="1">
      <small className="subtle list-label">Đang online · {users.length} người</small>
      <ul className="stack" data-gap="1">
        {users.map((user) => (
          <ListRow
            key={user.username}
            avatar={<Avatar name={user.displayName} online />}
            title={user.displayName}
            subtitle={`@${user.username}`}
            trailing={<RelationBadge isFriend={isFriend(user.username)} />}
            onClick={() => onSelect(user)}
          />
        ))}
      </ul>
    </div>
  )
}
