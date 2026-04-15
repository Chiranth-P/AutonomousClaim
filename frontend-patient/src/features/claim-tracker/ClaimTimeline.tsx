import React, { useEffect, useRef, useState } from 'react'
import { CheckCircle, Clock, XCircle, AlertTriangle, Loader2 } from 'lucide-react'
import { claimsApi } from '../../shared/api/client'
import { useSocket } from '../../shared/hooks/useSocket'
import { format } from 'date-fns'

const STATUS_META: Record<string, { label: string; color: string; icon: any }> = {
  SUBMITTED:           { label: 'Claim Submitted',       color: 'blue',   icon: Clock },
  DOCUMENT_PROCESSING: { label: 'Processing Documents',  color: 'purple', icon: Loader2 },
  POLICY_EVALUATION:   { label: 'Policy Evaluation',     color: 'indigo', icon: Loader2 },
  FRAUD_SCORING:       { label: 'Risk Assessment',       color: 'orange', icon: Loader2 },
  DECISION:            { label: 'Decision in Progress',  color: 'yellow', icon: Loader2 },
  PAYMENT:             { label: 'Payment Processing',    color: 'teal',   icon: Loader2 },
  SETTLED:             { label: 'Claim Settled ✓',       color: 'green',  icon: CheckCircle },
  REJECTED:            { label: 'Claim Rejected',        color: 'red',    icon: XCircle },
  MANUAL_REVIEW:       { label: 'Manual Review',         color: 'amber',  icon: AlertTriangle },
}

const TERMINAL = ['SETTLED', 'REJECTED', 'MANUAL_REVIEW']

interface Event {
  agent: string; status: string; explanation: string
  cited_clauses: string[]; created_at: string
}

interface Props { claimId: string }

export default function ClaimTimeline({ claimId }: Props) {
  const [events,  setEvents]  = useState<Event[]>([])
  const [status,  setStatus]  = useState<string>('SUBMITTED')
  const [loading, setLoading] = useState(true)
  const { subscribeClaim, onClaimEvent } = useSocket()
  const stoppedRef = useRef(false)

  // WebSocket live events
  useEffect(() => {
    subscribeClaim(claimId)
    const unsub = onClaimEvent(claimId, (e: any) => {
      setEvents(prev => {
        if (prev.find(ev => ev.status === e.status && ev.agent === e.agent)) return prev
        return [...prev, e]
      })
      setStatus(e.status)
    })
    return unsub
  }, [claimId, subscribeClaim, onClaimEvent])

  // Poll every 3s — catches already-settled claims and auth-missed WS events
  useEffect(() => {
    stoppedRef.current = false

    const fetchLatest = () => {
      Promise.all([
        claimsApi.getEvents(claimId),
        claimsApi.getStatus(claimId),
      ]).then(([evRes, stRes]) => {
        if (stoppedRef.current) return
        const evs = evRes.data || []
        const st  = stRes.data?.status || 'SUBMITTED'
        setEvents(evs)
        setStatus(st)
        if (TERMINAL.includes(st)) stoppedRef.current = true
      }).catch(() => {}).finally(() => setLoading(false))
    }

    fetchLatest()
    const interval = setInterval(() => {
      if (!stoppedRef.current) fetchLatest()
    }, 3000)

    return () => { stoppedRef.current = true; clearInterval(interval) }
  }, [claimId])

  const meta       = STATUS_META[status] || STATUS_META['SUBMITTED']
  const isTerminal = TERMINAL.includes(status)

  if (loading) return (
    <div className="flex items-center justify-center py-12">
      <Loader2 className="w-8 h-8 animate-spin text-blue-500" />
    </div>
  )

  return (
    <div className="space-y-6">
      {/* Status banner */}
      <div className={`card border-l-4 border-l-${meta.color}-500 flex items-center gap-4`}>
        <meta.icon className={`w-8 h-8 text-${meta.color}-500 ${!isTerminal ? 'animate-spin' : ''}`} />
        <div>
          <p className="text-sm text-gray-500">Current Status</p>
          <p className={`text-xl font-bold text-${meta.color}-600`}>{meta.label}</p>
        </div>
        {!isTerminal && (
          <div className="ml-auto flex items-center gap-2 text-sm text-gray-500">
            <div className="w-2 h-2 rounded-full bg-blue-500 animate-pulse" />
            Processing
          </div>
        )}
      </div>

      {/* Timeline */}
      <div className="card">
        <h3 className="font-semibold text-gray-700 mb-4">Claim Journey</h3>
        <div className="relative">
          {events.length === 0 && (
            <p className="text-gray-400 text-sm">Waiting for events...</p>
          )}
          {events.map((ev, i) => {
            const m    = STATUS_META[ev.status] || { color: 'gray', label: ev.status, icon: Clock }
            const Icon = m.icon
            const isLast = i === events.length - 1
            return (
              <div key={i} className="flex gap-4 pb-6 relative">
                {!isLast && <div className="absolute left-4 top-8 bottom-0 w-0.5 bg-gray-100" />}
                <div className={`flex-shrink-0 w-8 h-8 rounded-full flex items-center justify-center bg-${m.color}-100 text-${m.color}-600`}>
                  <Icon className="w-4 h-4" />
                </div>
                <div className="flex-1 min-w-0">
                  <div className="flex items-center justify-between">
                    <span className={`text-sm font-medium text-${m.color}-700`}>{m.label}</span>
                    <span className="text-xs text-gray-400">
                      {format(new Date(ev.created_at), 'HH:mm:ss')}
                    </span>
                  </div>
                  <p className="text-sm text-gray-600 mt-1">{ev.explanation}</p>
                  {ev.cited_clauses?.length > 0 && (
                    <div className="mt-2 flex flex-wrap gap-1">
                      {ev.cited_clauses.map((c: string, j: number) => (
                        <span key={j} className="badge bg-blue-50 text-blue-700">{c}</span>
                      ))}
                    </div>
                  )}
                  <p className="text-xs text-gray-400 mt-1 capitalize">Agent: {ev.agent.replace('_', ' ')}</p>
                </div>
              </div>
            )
          })}
        </div>
      </div>
    </div>
  )
}
