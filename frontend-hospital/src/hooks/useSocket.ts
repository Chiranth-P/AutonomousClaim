'use client'
import { useEffect, useRef, useCallback } from 'react'
import { io, Socket } from 'socket.io-client'

let _socket: Socket | null = null

export function useHospitalSocket(onAnyClaimEvent?: (e: any) => void) {
  const socketRef = useRef<Socket | null>(null)

  useEffect(() => {
    const token = typeof window !== 'undefined' ? localStorage.getItem('hosp_token') : null
    if (!token) return

    if (!_socket || !_socket.connected) {
      _socket = io('http://localhost:8301', {
        auth: { token },
        transports: ['websocket'],
      })
    }
    socketRef.current = _socket

    if (onAnyClaimEvent) {
      _socket.on('claims:update', onAnyClaimEvent)
    }

    return () => {
      if (onAnyClaimEvent && _socket) {
        _socket.off('claims:update', onAnyClaimEvent)
      }
    }
  }, [onAnyClaimEvent])

  const subscribeClaim = useCallback((claimId: string, cb: (e: any) => void) => {
    if (!socketRef.current) return () => {}
    socketRef.current.emit('subscribe_claim', { claim_id: claimId })
    const evt = `claim:${claimId}:event`
    socketRef.current.on(evt, cb)
    return () => { socketRef.current?.off(evt, cb) }
  }, [])

  return { subscribeClaim }
}
