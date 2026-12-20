import react from '@vitejs/plugin-react'
import { defineConfig, type Plugin } from 'vite'

// CSP của bản build (protocol-v2.md mục 10.5): renderer không có quyền ra mạng. Mọi dữ liệu đi qua
// window.netchat (IPC), nên connect-src là 'none'. font-src cho phép data: vì Vite có thể nhúng font
// nhỏ thành data URI. Bản dev (Vite HMR qua WebSocket) không áp CSP này.
const CSP = "default-src 'self'; connect-src 'none'; img-src 'self' data:; font-src 'self' data:; style-src 'self' 'unsafe-inline'"

function cspPlugin(): Plugin {
  return {
    name: 'netchat-csp',
    apply: 'build',
    transformIndexHtml(html) {
      return html.replace('<head>', `<head>\n    <meta http-equiv="Content-Security-Policy" content="${CSP}" />`)
    },
  }
}

// https://vite.dev/config/
export default defineConfig({
  // Electron mở bản build bằng file:// nên asset phải là đường dẫn tương đối
  // (mặc định "/" sẽ trỏ về gốc ổ đĩa và trang trắng tinh).
  base: './',
  plugins: [react(), cspPlugin()],
})
