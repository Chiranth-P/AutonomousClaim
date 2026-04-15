import { useEffect, useRef, useCallback } from 'react'
import { io, Socket } from 'socket.io-client'

let _socket: Socket | null = null

export function useAdminSocket(onLive?: (e: any) => void) {
  const ref = useRef<Socket | null>(null)

  useEffect(() => {
    const token = localStorage.getItem('admin_token')
    if (!token) return
    if (!_socket || !_socket.connected) {
      _socket = io('http://localhost:8302', { auth: { token }, transports: ['websocket'] })
    }
    ref.current = _socket
    if (onLive) _socket.on('claims:live', onLive)
    return () => { if (onLive && _socket) _socket.off('claims:live', onLive) }
  }, [onLive])

  const subscribe = useCallback((claimId: string, cb: (e: any) => void) => {
    ref.current?.emit('subscribe_claim', { claim_id: claimId })
    ref.current?.on(`claim:${claimId}:event`, cb)
    return () => ref.current?.off(`claim:${claimId}:event`, cb)
  }, [])

  return { subscribe }
}
