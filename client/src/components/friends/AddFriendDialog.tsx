import { useState } from 'react'
import useUserSearch from '../../hooks/useUserSearch'
import { ErrorCode } from '../../types/protocol'
import type { ActionResult, Relation, UserSearchFn } from '../../types/domain'
import Avatar from '../common/Avatar'
import Badge from '../common/Badge'
import Button from '../common/Button'
import Dialog from '../common/Dialog'
import ListRow from '../common/ListRow'
import Pagination from '../common/Pagination'
import TextField from '../common/TextField'

type AddFriendDialogProps = {
  open: boolean
  search: UserSearchFn
  onClose: () => void
  onSubmit: (username: string) => ActionResult | Promise<ActionResult>
}

const errorText: Record<string, string> = {
  [ErrorCode.AlreadyExists]: 'Người này đã là bạn hoặc đã có lời mời đang chờ.',
  [ErrorCode.NotFound]: 'Không tìm thấy người dùng này.',
  self: 'Bạn không thể gửi lời mời cho chính mình.',
}

// Người đã là bạn hoặc đang có lời mời thì không mời lại được: hiện trạng thái thay vì cho chọn.
const relationLabel: Record<Exclude<Relation, 'none'>, string> = {
  friend: 'Bạn bè',
  pending_out: 'Đã gửi lời mời',
  pending_in: 'Đã mời bạn',
}

// Chỉ mount khi mở nên state tự reset mỗi lần mở lại.
export default function AddFriendDialog({ open, ...props }: AddFriendDialogProps) {
  return open ? <AddFriendForm {...props} /> : null
}

function AddFriendForm({ search, onClose, onSubmit }: Omit<AddFriendDialogProps, 'open'>) {
  // Ô nhập vừa là username gửi đi, vừa là từ khóa tìm trong mọi người dùng đã đăng ký (kể cả đang offline).
  const picker = useUserSearch(search)
  const [error, setError] = useState('')
  const username = picker.query.trim()

  const [sending, setSending] = useState(false)

  async function submit() {
    setSending(true)
    const result = await onSubmit(username)
    setSending(false)
    if (result.ok) {
      onClose()
      return
    }
    setError((result.code !== undefined && errorText[result.code]) || 'Không thể gửi lời mời lúc này.')
  }

  return (
    <Dialog
      open
      title="Thêm bạn"
      onClose={onClose}
      actions={
        <>
          <Button variant="ghost" onClick={onClose}>Hủy</Button>
          <Button disabled={sending || !username} onClick={() => void submit()}>Gửi lời mời</Button>
        </>
      }
    >
      <div className="stack">
        <TextField
          name="username"
          value={picker.query}
          placeholder="Tìm theo tên hoặc username..."
          error={error}
          onChange={(event) => {
            setError('')
            picker.search(event.target.value)
          }}
        />
        <span className="subtle">
          {picker.error || (picker.loading ? 'Đang tìm...' : `${picker.total} người dùng khớp (có thể nhập username bất kỳ)`)}
        </span>
        <ul className="stack" data-gap="1">
          {picker.users.map((user) => (
            <ListRow
              key={user.username}
              avatar={<Avatar name={user.displayName} size="small" online={user.online} />}
              title={user.displayName}
              subtitle={`@${user.username}`}
              trailing={user.relation === 'none' ? undefined : <Badge label={relationLabel[user.relation]} variant="muted" />}
              onClick={user.relation === 'none' ? () => picker.search(user.username) : undefined}
            />
          ))}
        </ul>
        {!picker.loading && !picker.error && picker.users.length === 0 && <p className="subtle">Không tìm thấy người dùng phù hợp.</p>}
        <Pagination page={picker.page} totalPages={picker.totalPages} onChange={picker.setPage} />
      </div>
    </Dialog>
  )
}
