import React from 'react'
import ReactDOM from 'react-dom/client'
import App from './App'
import './index.css'

const isIngress = window.location.pathname.includes('/api/hassio_ingress/')

if ('serviceWorker' in navigator && !isIngress) {
  const hadController = Boolean(navigator.serviceWorker.controller)
  let reloaded = false
  navigator.serviceWorker.addEventListener('controllerchange', () => {
    if (hadController && !reloaded) {
      reloaded = true
      window.location.reload()
    }
  })

  window.addEventListener('load', () => {
    navigator.serviceWorker
      .register('./sw.js', { scope: '/', updateViaCache: 'none' })
      .then((reg) => {
        document.addEventListener('visibilitychange', () => {
          if (document.visibilityState === 'visible') {
            reg.update().catch(() => {})
          }
        })
      })
      .catch(() => {
        // Non-fatal (e.g. insecure localhost or private browsing)
      })
  })
}

ReactDOM.createRoot(document.getElementById('root')!).render(
  <React.StrictMode>
    <App />
  </React.StrictMode>
)
