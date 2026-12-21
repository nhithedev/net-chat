import defaultAvatar from '../../../assets/avt.jpg'
import './Avatar.css'

type AvatarProps = {
  name?: string
  src?: string // users.avatar_url; thiếu thì dùng ảnh mặc định
  size?: 'small' | 'medium' | 'large' | 'xlarge'
  online?: boolean
  extra?: number // avatar nhóm: số thành viên khác mình, hiện "+x" ở góc dưới phải; 0 hoặc thiếu thì ẩn
  group?: boolean // nhóm: hai hình người chồng lên nhau để không nhầm với chat 1-1
}

export default function Avatar({ name, src, size = 'medium', online, extra, group }: AvatarProps) {
  return (
    <span className="avatar" data-size={size} data-group={group || undefined}>
      {group ? (
        <>
          <img className="avatar__back" src={defaultAvatar} alt="" />
          <img className="avatar__front" src={src || defaultAvatar} alt={name ?? ''} />
        </>
      ) : (
        <img src={src || defaultAvatar} alt={name ?? ''} />
      )}
      {online !== undefined && <i className="dot avatar__status" data-online={online} />}
      {extra !== undefined && extra > 0 && <span className="avatar__extra">+{extra}</span>}
    </span>
  )
}
