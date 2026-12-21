import Badge from './Badge'

// Quan hệ với người dùng hiện tại: bạn bè hay chưa kết bạn (vẫn nhắn tin được, protocol-v2.md mục 5.4).
export default function RelationBadge({ isFriend }: { isFriend: boolean }) {
  return <Badge label={isFriend ? 'Bạn bè' : 'Chưa kết bạn'} variant={isFriend ? 'accent' : 'muted'} />
}
