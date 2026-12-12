import React from 'react'
import ReactDOM from 'react-dom/client'
import { App } from './App'
import './styles.css'

// 若浏览器停留在旧版前端页签而服务端已重新打包，自动刷新一次加载最新 chunk
window.addEventListener('vite:preloadError', () => {
  const key = 'astock_chunk_reload_once'
  if (!sessionStorage.getItem(key)) {
    sessionStorage.setItem(key, '1')
    window.location.reload()
  }
})

ReactDOM.createRoot(document.getElementById('root')!).render(
  <React.StrictMode>
    <App />
  </React.StrictMode>,
)
