'use client'
import { useState, useEffect, useCallback } from 'react'
import { Loader2, CheckCircle, XCircle, AlertTriangle, Clock, ChevronDown, ChevronRight } from 'lucide-react'
import { format } from 'date-fns'
import { hospitalApi } from '../lib/api'
import { useHospitalSocket } from '../hooks/useSocket'

const STATUS_META: Record<string, { label: string; color: string; pulse: boolean }> = {
  SUBMITTED:           { label: 'Submitted',          color: 'blue',   pulse: false },
  DOCUMENT_PROCESSING: { label: 'Processing Docs',    color: 'purple', pulse: true  },
  POLICY_EVALUATION:   { label: 'Policy Check',       color: 'indigo', pulse: true  },
  FRAUD_SCORING:       { label: 'Fraud Scoring',      color: 'orange', pulse: true  },
  DECISION:            { label: 'Decision',           color: 'yellow', pulse: true  },
  PAYMENT:             { label: 'Payment',            color: 'teal',   pulse: true  },
  SETTLED:             { label: '✓ Settled',          color: 'green',  pulse: false },
  REJECTED:            { label: '✕ Rejected',         color: 'red',    pulse: false },
  MANUAL_REVIEW:       { label: '⚠ Manual Review',   color: 'amber',  pulse: false },
}

interface ClaimEvent { agent: string; status: string; explanation: string; cited_clauses: any[]; created_at: string; metadata?: any }

export default function ClaimTracker({ claimId }: { claimId: string }) {
  const [events, setEvents] = useState<ClaimEvent[]>([])
  const [status, setStatus] = useState('SUBMITTED')
  const [expanded, setExpanded] = useState<number | null>(null)
  const [loading, setLoading] = useState(true)
  const { subscribeClaim } = useHospitalSocket()

  useEffect(() => {
    hospitalApi.getClaim(claimId).then(res => {
      setEvents(res.data.events || [])
      setStatus(res.data.status)
    }).finally(() => setLoading(false))
  }, [claimId])

  useEffect(() => {
    const unsub = subscribeClaim(claimId, (e: any) => {
      setStatus(e.status)
      setEvents(prev => {
        const dup = prev.find(ev => ev.status === e.status && ev.agent === e.agent)
        if (dup) return prev
        return [...prev, { ...e, created_at: e.timestamp || new Date().toISOString() }]
      })
    })
    return unsub
  }, [claimId, subscribeClaim])

  const meta = STATUS_META[status] || { label: status, color: 'gray', pulse: false }

  if (loading) return (
    <div className="flex items-center justify-center py-8">
      <Loader2 className="w-6 h-6 animate-spin text-blue-500" />
    </div>
  )

  return (
    <div className="space-y-4">
      {/* Status header */}
      <div className={`flex items-center gap-3 p-4 rounded-xl bg-${meta.color}-50 border border-${meta.color}-100`}>
        {meta.pulse
          ? <div className={`w-3 h-3 rounded-full bg-${meta.color}-500 animate-pulse`} />
          : <div className={`w-3 h-3 rounded-full bg-${meta.color}-500`} />
        }
        <span className={`font-semibold text-${meta.color}-700`}>{meta.label}</span>
        {meta.pulse && <span className="text-xs text-gray-400 ml-auto">Processing…</span>}
      </div>

      {/* Events */}
      <div className="space-y-2">
        {events.map((ev, i) => {
          const m = STATUS_META[ev.status] || { label: ev.status, color: 'gray', pulse: false }
          const isOpen = expanded === i
          const clauses = Array.isArray(ev.cited_clauses) ? ev.cited_clauses : []
          return (
            <div key={i} className="border border-gray-100 rounded-xl overflow-hidden">
              <button
                onClick={() => setExpanded(isOpen ? null : i)}
                className="w-full flex items-center gap-3 p-3 hover:bg-gray-50 text-left transition-colors"
              >
                <div className={`w-2 h-2 rounded-full bg-${m.color}-500 flex-shrink-0`} />
                <div className="flex-1 min-w-0">
                  <div className="flex items-center justify-between">
                    <span className="text-sm font-medium text-gray-800">{m.label}</span>
                    <span className="text-xs text-gray-400">{format(new Date(ev.created_at), 'HH:mm:ss')}</span>
                  </div>
                  <p className="text-xs text-gray-500 truncate">{ev.explanation}</p>
                </div>
                {isOpen ? <ChevronDown className="w-4 h-4 text-gray-400 flex-shrink-0" /> : <ChevronRight className="w-4 h-4 text-gray-400 flex-shrink-0" />}
              </button>
              {isOpen && (
                <div className="px-4 pb-4 pt-1 bg-gray-50 border-t border-gray-100 space-y-3">
                  <div>
                    <p className="text-xs font-medium text-gray-500 mb-1">Agent Explanation</p>
                    <p className="text-sm text-gray-700">{ev.explanation}</p>
                  </div>
                  {clauses.length > 0 && (
                    <div>
                      <p className="text-xs font-medium text-gray-500 mb-1">Policy Clauses Cited</p>
                      <div className="flex flex-wrap gap-1">
                        {clauses.map((c: string, j: number) => (
                          <span key={j} className="bg-blue-100 text-blue-700 text-xs px-2 py-0.5 rounded-full">{c}</span>
                        ))}
                      </div>
                    </div>
                  )}
                  {ev.metadata && Object.keys(ev.metadata).length > 0 && (
                    <div>
                      <p className="text-xs font-medium text-gray-500 mb-1">Metadata</p>
                      <pre className="text-xs text-gray-600 bg-white rounded p-2 border border-gray-100 overflow-auto">
                        {JSON.stringify(ev.metadata, null, 2)}
                      </pre>
                    </div>
                  )}
                  <p className="text-xs text-gray-400">Agent: <span className="font-mono">{ev.agent}</span></p>
                </div>
              )}
            </div>
          )
        })}
        {events.length === 0 && (
          <p className="text-sm text-gray-400 text-center py-4">Waiting for agent events…</p>
        )}
      </div>
    </div>
  )
}
