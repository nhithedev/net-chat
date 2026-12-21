import { useEffect, useRef, useState } from 'react'
import type { SearchUser, UserSearchFn } from '../types/domain'

// Từ khóa gõ liên tục chỉ gửi USER_SEARCH sau khi dừng một nhịp (server giới hạn 20 request/giây mỗi kết nối).
const TYPING_DELAY_MS = 250

type Result = { users: SearchUser[]; total: number; error: string; loading: boolean }

// Tìm người dùng qua USER_SEARCH và phân trang theo `total` của server. Dùng trong component chỉ mount khi
// dialog mở nên tự reset. Kết quả của lần tìm đã bị thay bằng từ khóa/trang mới thì bỏ.
export default function useUserSearch(search: UserSearchFn, pageSize = 5) {
  const [query, setQuery] = useState('')
  const [page, setPage] = useState(1)
  const [result, setResult] = useState<Result>({ users: [], total: 0, error: '', loading: true })
  const latestSearch = useRef(search) // `search` đổi tham chiếu mỗi lần render, không để nó kích hoạt tìm lại
  const lastKeyword = useRef<string | null>(null)
  const keyword = query.trim()

  useEffect(() => {
    latestSearch.current = search
  })

  useEffect(() => {
    // Chỉ chờ khi từ khóa vừa đổi; lần mở đầu tiên và khi chuyển trang thì tìm ngay.
    const typing = lastKeyword.current !== null && lastKeyword.current !== keyword
    lastKeyword.current = keyword
    let stale = false
    const timer = window.setTimeout(
      () => {
        setResult((current) => ({ ...current, loading: true }))
        void latestSearch.current(keyword, (page - 1) * pageSize, pageSize).then((res) => {
          if (stale) return
          if (!res.ok) {
            setResult({ users: [], total: 0, error: res.error ?? 'Không tìm được người dùng lúc này.', loading: false })
            return
          }
          const lastPage = Math.max(1, Math.ceil(res.total / pageSize))
          if (page > lastPage) {
            setPage(lastPage) // danh sách ngắn lại (có người vừa đổi trạng thái): lùi về trang cuối
            return
          }
          setResult({ users: res.users, total: res.total, error: '', loading: false })
        })
      },
      typing ? TYPING_DELAY_MS : 0,
    )
    return () => {
      stale = true
      window.clearTimeout(timer)
    }
  }, [keyword, page, pageSize])

  function searchFor(value: string) {
    setQuery(value)
    setPage(1)
  }

  return {
    ...result,
    query,
    search: searchFor,
    page,
    setPage,
    totalPages: Math.max(1, Math.ceil(result.total / pageSize)),
  }
}
