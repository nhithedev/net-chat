import { useChat } from '../../hooks/ChatContext'
import Button from '../common/Button'

// Lối tắt sang tab "Bạn bè" cho chỗ trống chưa có ai để nhắn.
export default function FriendsShortcut() {
  const { actions } = useChat()
  return (
    <Button variant="soft" shape="pill" onClick={() => actions.setTab('friends')}>
      Mở danh sách bạn bè
    </Button>
  )
}
