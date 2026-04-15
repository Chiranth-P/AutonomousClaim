import { useEffect, useRef, useCallback } from 'react'
import { io, Socket } from 'socket.io-client'
import { useAuthStore } from '../store/auth'

let _socket: Socket | null = null

export function useSocket() {
  const token = useAuthStore(s => s.token)
  const socketRef = useRef<Socket | null>(null)

  useEffect(() => {
    if (!token) return
    if (_socket?.connected) { socketRef.current = _socket; return }

    _socket = io('http://localhost:8300', {
      auth: { token },
      transports: ['websocket'],
    })
    socketRef.current = _socket

    return () => {
      // Keep singleton — don't disconnect on unmount
    }
  }, [token])

  const subscribeClaim = useCallback((claimId: string) => {
    socketRef.current?.emit('subscribe_claim', { claim_id: claimId })
  }, [])

  const onClaimEvent = useCallback((claimId: string, cb: (e: any) => void) => {
    const evt = `claim:${claimId}:event`
    socketRef.current?.on(evt, cb)
    return () => { socketRef.current?.off(evt, cb) }
  }, [])

  return { socket: socketRef.current, subscribeClaim, onClaimEvent }
}
