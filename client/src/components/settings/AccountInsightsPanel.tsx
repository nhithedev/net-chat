import type { Friend } from '../../types/domain'
import Avatar from '../common/Avatar'
import Card from '../common/Card'
import ListRow from '../common/ListRow'
import PagedList from '../common/PagedList'
import './AccountInsightsPanel.css'

type AccountInsightsPanelProps = {
  friends: Friend[]
}

// Danh sách bạn bè (FRIEND_LIST). protocol-v2.md không có lệnh chặn nên không có danh sách chặn.
export default function AccountInsightsPanel({ friends }: AccountInsightsPanelProps) {
  return (
    <div className="insights">
      <Card title="Bạn bè" aside={<span className="subtle">{friends.length} người</span>}>
        <PagedList
          items={friends}
          empty="Danh sách bạn bè đang trống."
          getKey={(friend) => friend.username}
          renderRow={(friend) => (
            <ListRow avatar={<Avatar name={friend.displayName} size="small" online={friend.online} />} title={friend.displayName} />
          )}
        />
      </Card>
    </div>
  )
}
