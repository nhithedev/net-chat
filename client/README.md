# net-chat — client

Giao diện React + TypeScript (Vite) chạy trong Electron. Toàn bộ phần mạng nằm ở lõi C `native/`; React không có quyền ra mạng. Cách chạy cả hệ thống: [../README.md](../README.md). Giao thức: [../protocol-v2.md](../protocol-v2.md).

## Lệnh

| Lệnh | Việc |
|---|---|
| `npm run dev` | Vite trong trình duyệt, **nhánh giả lập theo quy tắc của server** (không có Electron, không có server) |
| `npm run electron:dev -- --profile=<tên>` | Electron nạp `http://localhost:5173` (chạy `npm run dev` trước); `--profile` cho thư mục dữ liệu + file log riêng, để mở nhiều tài khoản |
| `npm run build` | `tsc --noEmit` rồi `vite build` → `dist/` (bản này có CSP `connect-src 'none'`) |
| `npm run typecheck` · `npm run lint` | TypeScript · oxlint |
| `npm run test:contract` | Node 22: nhánh giả lập khớp bảng lỗi của protocol (`tests/contract/rules.test.ts`); lưu lượng → sự kiện log khớp bảng `lib/activityEvents.json` (`activity.test.ts`) |
| `npm run check:activity` | Python: bảng sự kiện còn khớp mọi dòng `net_log` của server (`tools/audit/activity_check.py --static`). Đối chiếu log thật: `python3 tools/audit/activity_check.py server.log activity.json` |

Chạy Electron trên bản build (không dev server): bỏ biến `ELECTRON_DEV`, ví dụ `npx electron . --profile=1` sau `npm run build`.

## Cấu trúc

```
client/
├─ electron/        main.cjs (cửa sổ, chạy lõi qua wsl.exe, --profile, đường dẫn log)
│                   core-link.cjs (pipe với lõi, bảng id→Promise, đệm EVT_*, token phiên)
│                   preload.cjs (cầu duy nhất: window.netchat)
├─ native/          lõi mạng C: src/{core,conn,pipe}.c, Makefile, tests/ (build trong WSL)
├─ tests/contract/  activity.test.ts, rules.test.ts (Node, `npm run test:contract`)
└─ src/
   ├─ lib/          netchat.ts (kiểu window.netchat, request/call + bus quan sát lưu lượng), errors.ts (mã lỗi → tiếng Việt)
   │                activityEvents.json (bảng sự kiện log duy nhất) · activity.ts (nhãn, màu) · activityMap.ts (lưu lượng → sự kiện)
   ├─ hooks/        useChatPrototype (state màn chat; nhánh live gọi 2 hook dưới)
   │                useServerChat (bạn bè, online, chat 1-1, tin offline)
   │                useServerGroups (nhóm) · useAccountPrototype (tên, mật khẩu)
   │                useConnectionStatus · useActivityLogStore (suy ra từ lưu lượng) + useAuditStore (panel log)
   ├─ pages/        AuthPage · ChatPage · UserLayout
   ├─ components/   auth, chat, friends, groups, layout (panel log), settings, common
   ├─ mocks/        chat.ts (dữ liệu mẫu cho chế độ trình duyệt) · rules.ts (quy tắc server mà mock phải theo, có test)
   └─ types/        domain.ts (kiểu giao diện), protocol.ts (mã lỗi, giới hạn)
```

## Hai chế độ

- **live** (trong Electron, có `window.netchat`): bạn bè, chat, nhóm, tin offline, đổi tên/mật khẩu đều qua server thật. Những gì protocol không có đã gỡ ở cả hai chế độ: bio/avatar, "online lần cuối", xóa tài khoản, chặn, hủy lời mời.
- **giả lập** (trình duyệt): dữ liệu mẫu trong `src/mocks/chat.ts`, tài khoản `demo / demo123`, để dựng giao diện mà không cần server. Hành vi theo `src/mocks/rules.ts` (cùng bảng lỗi và thứ tự kiểm tra với server) và báo lại bằng `simulate()` để thẻ "Hoạt động" dùng đúng một bảng ánh xạ.

Hook kiểm tra `hasServer()` (`lib/netchat.ts`) để chọn nhánh; chỉ nhánh `live` gọi server. Thẻ "Hoạt động" không có hàm ghi log: `useActivityLogStore` quan sát `request()`, `EVT_*` (qua `publishEvent` ở `useServerChat`, vì main chỉ đệm `EVT_*` khi chưa có ai nghe), `STATUS` và dòng `HELLO` của lõi.

## Lõi mạng được chạy thế nào

`main.cjs` spawn lõi `native/build/netchat-core`: trên Windows là `wsl.exe --exec /mnt/c/.../netchat-core` (stdin/stdout của `wsl.exe` chuyển byte nguyên vẹn), nơi khác chạy thẳng. `NETCHAT_CORE` đổi đường dẫn lõi, `NETCHAT_CORE_WSL=0` bỏ lớp `wsl.exe`. Build lõi: `make -C native` trong WSL. Chi tiết: protocol-v2.md mục 10.
