import type { Conversation } from '../../types/domain'
import Avatar from '../common/Avatar'
import Button from '../common/Button'
import RelationBadge from '../common/RelationBadge'

type ChatHeaderProps = {
  title: string
  subtitle?: string
  online?: boolean
  extraMembers?: number // nhóm: số thành viên khác mình, hiện trên avatar
  notFriend?: boolean // chat 1-1 với người chưa kết bạn
  kind: Conversation['kind']
  onInfo: () => void
  onClose: () => void
}

export default function ChatHeader({ title, subtitle, online, extraMembers, notFriend, kind, onInfo, onClose }: ChatHeaderProps) {
  const infoLabel = kind === 'group' ? 'Thông tin nhóm' : 'Thông tin người dùng'
  return (
    <header className="chat-header row">
      <Avatar name={title} online={online} group={kind !== 'dm'} extra={extraMembers} />
      <div className="grow">
        <div className="row" data-gap="2">
          <h2 className="truncate">{title}</h2>
          {notFriend && <RelationBadge isFriend={false} />}
        </div>
        {subtitle ? (
          <p className="subtle truncate">{subtitle}</p>
        ) : (
          // Chấm trạng thái đã có trên avatar, ở đây chỉ ghi chữ để không bị lặp.
          <p className="subtle">{online ? 'Đang online' : 'Ngoại tuyến'}</p>
        )}
      </div>
      {kind !== 'groupInvite' && (
        <>
          <Button shape="icon" variant="ghost" icon="info" ariaLabel={infoLabel} onClick={onInfo} />
          <Button variant="outline" onClick={onClose}>Đóng cuộc trò chuyện</Button>
        </>
      )}
    </header>
  )
}
