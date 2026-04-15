import { useState, useEffect } from 'react'
import { useQuery, useMutation, useQueryClient } from '@tanstack/react-query'
import { adminApi } from '../lib/api'
import { useAdminSocket } from '../hooks/useSocket'
import { X, AlertTriangle, CheckCircle, XCircle, ChevronDown, ChevronRight, Loader2 } from 'lucide-react'
import { format } from 'date-fns'

const STATUS_META: Record<string, { label: string; color: string }> = {
  SUBMITTED:           { label: 'Submitted',        color: 'blue'    },
  DOCUMENT_PROCESSING: { label: 'Docs Processing',  color: 'purple'  },
  POLICY_EVALUATION:   { label: 'Policy Check',     color: 'indigo'  },
  FRAUD_SCORING:       { label: 'Fraud Scoring',    color: 'orange'  },
  DECISION:            { label: 'Decision',         color: 'yellow'  },
  PAYMENT:             { label: 'Payment',          color: 'teal'    },
  SETTLED:             { label: 'Settled ✓',        color: 'emerald' },
  REJECTED:            { label: 'Rejected ✕',       color: 'red'     },
  MANUAL_REVIEW:       { label: 'Manual Review ⚠',  color: 'amber'   },
}

export default function ClaimDetailPanel({ claimId, onClose }: { claimId: string; onClose: () => void }) {
  const [expanded, setExpanded] = useState<number | null>(null)
  const [decisionReason, setDecisionReason] = useState('')
  const qc = useQueryClient()

  const { data: claim, refetch } = useQuery({
    queryKey: ['admin-claim', claimId],
    queryFn: () => adminApi.getClaim(claimId).then(r => r.data),
    refetchInterval: 3000,
  })

  const { subscribe } = useAdminSocket()
  useEffect(() => {
    const unsub = subscribe(claimId, () => refetch())
    return unsub
  }, [claimId, subscribe, refetch])

  const decisionMutation = useMutation({
    mutationFn: ({ decision }: { decision: string }) =>
      adminApi.manualDecision(claimId, decision, decisionReason || 'Manual adjudicator decision', claim?.amount),
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: ['admin-claims'] })
      refetch()
    },
  })

  if (!claim) return (
    <div style={{ display: 'flex', alignItems: 'center', justifyContent: 'center', padding: '3rem' }}>
      <Loader2 className="w-6 h-6 animate-spin text-blue-400" />
    </div>
  )

  const meta        = STATUS_META[claim.status] || { label: claim.status, color: 'gray' }
  const isManual    = claim.status === 'MANUAL_REVIEW'
  const fraud       = claim.fraud_score
  const policy      = claim.policy_evaluation
  const fraudRisk   = fraud ? (fraud.composite_score > 0.7 ? 'HIGH' : fraud.composite_score > 0.4 ? 'MEDIUM' : 'LOW') : null
  const fraudColor  = fraudRisk === 'HIGH' ? '#ef4444' : fraudRisk === 'MEDIUM' ? '#f59e0b' : '#10b981'

  return (
    <div style={{ display: 'flex', flexDirection: 'column', gap: '1rem' }}>

      {/* ── Header ── */}
      <div style={{ display: 'flex', alignItems: 'center', justifyContent: 'space-between' }}>
        <h2 style={{ color: '#f1f5f9', fontWeight: 700, fontSize: 15 }}>Claim Detail</h2>
        <button onClick={onClose}
          style={{ background: 'none', border: 'none', cursor: 'pointer', padding: 6, borderRadius: 8 }}>
          <X size={16} color="#94a3b8" />
        </button>
      </div>

      {/* ── Status badge ── */}
      <div style={{
        display: 'inline-flex', alignItems: 'center', gap: 6, padding: '4px 12px',
        borderRadius: 999, fontSize: 13, fontWeight: 500,
        background: isManual ? 'rgba(245,158,11,0.15)' : 'rgba(59,130,246,0.15)',
        color: isManual ? '#fbbf24' : '#60a5fa',
        width: 'fit-content',
      }}>
        <span style={{ width: 8, height: 8, borderRadius: '50%', background: isManual ? '#f59e0b' : '#3b82f6', display: 'inline-block' }} />
        {meta.label}
      </div>

      {/* ── Claim info grid ── */}
      <div style={{ display: 'grid', gridTemplateColumns: '1fr 1fr', gap: 8 }}>
        {[
          { label: 'Patient',   value: claim.patient_id },
          { label: 'Hospital',  value: claim.hospital_id },
          { label: 'Amount',    value: `₹${Number(claim.amount).toLocaleString('en-IN')}` },
          { label: 'Procedure', value: claim.procedure_code || '—' },
        ].map(({ label, value }) => (
          <div key={label} style={{ background: 'rgba(30,41,59,0.6)', borderRadius: 10, padding: '10px 12px' }}>
            <p style={{ fontSize: 11, color: '#64748b', marginBottom: 3 }}>{label}</p>
            <p style={{ fontSize: 13, fontWeight: 600, color: '#e2e8f0' }}>{value}</p>
          </div>
        ))}
      </div>

      {/* ── MANUAL REVIEW ACTION — shown prominently at top when needed ── */}
      {isManual && (
        <div style={{
          background: 'rgba(245,158,11,0.08)',
          border: '1px solid rgba(245,158,11,0.35)',
          borderRadius: 12, padding: 16,
        }}>
          <div style={{ display: 'flex', alignItems: 'center', gap: 8, marginBottom: 12 }}>
            <AlertTriangle size={16} color="#fbbf24" />
            <span style={{ fontSize: 13, fontWeight: 600, color: '#fbbf24' }}>Manual Review Required</span>
          </div>
          <textarea
            placeholder="Enter adjudication reason before approving or rejecting…"
            value={decisionReason}
            onChange={e => setDecisionReason(e.target.value)}
            style={{
              width: '100%', background: '#1e293b', border: '1px solid #334155',
              borderRadius: 8, padding: '8px 12px', fontSize: 12, color: '#e2e8f0',
              resize: 'none', outline: 'none', marginBottom: 12, boxSizing: 'border-box',
              fontFamily: 'inherit',
            }}
            rows={3}
          />
          <div style={{ display: 'flex', gap: 10 }}>
            <button
              onClick={() => decisionMutation.mutate({ decision: 'approve' })}
              disabled={decisionMutation.isPending || !decisionReason.trim()}
              style={{
                flex: 1, display: 'flex', alignItems: 'center', justifyContent: 'center', gap: 6,
                background: decisionReason.trim() ? '#059669' : '#334155',
                color: decisionReason.trim() ? '#fff' : '#64748b',
                border: 'none', borderRadius: 8, padding: '10px 0',
                fontSize: 13, fontWeight: 600, cursor: decisionReason.trim() ? 'pointer' : 'not-allowed',
                transition: 'background 0.15s',
              }}
            >
              {decisionMutation.isPending
                ? <Loader2 size={14} className="animate-spin" />
                : <CheckCircle size={14} />}
              Approve
            </button>
            <button
              onClick={() => decisionMutation.mutate({ decision: 'reject' })}
              disabled={decisionMutation.isPending || !decisionReason.trim()}
              style={{
                flex: 1, display: 'flex', alignItems: 'center', justifyContent: 'center', gap: 6,
                background: decisionReason.trim() ? '#dc2626' : '#334155',
                color: decisionReason.trim() ? '#fff' : '#64748b',
                border: 'none', borderRadius: 8, padding: '10px 0',
                fontSize: 13, fontWeight: 600, cursor: decisionReason.trim() ? 'pointer' : 'not-allowed',
                transition: 'background 0.15s',
              }}
            >
              {decisionMutation.isPending
                ? <Loader2 size={14} className="animate-spin" />
                : <XCircle size={14} />}
              Reject
            </button>
          </div>
          <p style={{ fontSize: 11, color: '#64748b', marginTop: 8, textAlign: 'center' }}>
            Type a reason above to enable the buttons
          </p>
        </div>
      )}

      {/* ── Fraud Score ── */}
      {fraud && (
        <div style={{
          background: fraudRisk === 'HIGH' ? 'rgba(239,68,68,0.08)' : 'rgba(16,185,129,0.08)',
          border: `1px solid ${fraudRisk === 'HIGH' ? 'rgba(239,68,68,0.3)' : 'rgba(16,185,129,0.3)'}`,
          borderRadius: 12, padding: 16,
        }}>
          <div style={{ display: 'flex', alignItems: 'center', justifyContent: 'space-between', marginBottom: 12 }}>
            <span style={{ fontSize: 13, fontWeight: 600, color: '#f1f5f9' }}>Fraud Risk Score</span>
            <span style={{
              fontSize: 11, fontWeight: 700, padding: '3px 10px', borderRadius: 999,
              background: fraudRisk === 'HIGH' ? 'rgba(239,68,68,0.2)' : 'rgba(16,185,129,0.2)',
              color: fraudColor,
            }}>{fraudRisk}</span>
          </div>

          {/* Score bar */}
          <div style={{ marginBottom: 12 }}>
            <div style={{ display: 'flex', justifyContent: 'space-between', fontSize: 12, color: '#94a3b8', marginBottom: 6 }}>
              <span>Composite Score</span>
              <span style={{ fontWeight: 700, color: fraudColor }}>{(fraud.composite_score * 100).toFixed(1)}%</span>
            </div>
            <div style={{ height: 8, background: '#1e293b', borderRadius: 999, overflow: 'hidden' }}>
              <div style={{
                height: '100%', borderRadius: 999,
                width: `${fraud.composite_score * 100}%`,
                background: fraudColor,
                transition: 'width 0.5s ease',
              }} />
            </div>
          </div>

          {/* Tier scores */}
          {(() => {
            const tsRaw = fraud.tier_scores
            const tsObj: Record<string, number> = tsRaw && typeof tsRaw === 'object' && !Array.isArray(tsRaw)
              ? tsRaw
              : (typeof tsRaw === 'string' ? (() => { try { return JSON.parse(tsRaw) } catch { return {} } })() : {})
            return Object.entries(tsObj).map(([k, v]: any) => (
              <div key={k} style={{ display: 'flex', justifyContent: 'space-between', fontSize: 12, marginBottom: 4 }}>
                <span style={{ color: '#64748b', textTransform: 'capitalize' }}>{k.replace(/_/g, ' ')}</span>
                <span style={{ color: '#cbd5e1', fontFamily: 'monospace' }}>
                  {typeof v === 'number' && isFinite(v) ? (v * 100).toFixed(1) + '%' : '—'}
                </span>
              </div>
            ))
          })()}

          {/* SHAP features */}
          {(() => {
            const shapRaw = fraud.shap_features
            const shapArr: any[] = Array.isArray(shapRaw)
              ? shapRaw
              : (typeof shapRaw === 'string' ? (() => { try { return JSON.parse(shapRaw) } catch { return [] } })() : [])
            return shapArr.length > 0 ? (
            <div style={{ marginTop: 12, paddingTop: 12, borderTop: '1px solid rgba(51,65,85,0.5)' }}>
              <p style={{ fontSize: 11, color: '#64748b', marginBottom: 8 }}>Top SHAP Features</p>
              {shapArr.slice(0, 3).map((f: any, i: number) => (
                <div key={i} style={{ display: 'flex', justifyContent: 'space-between', fontSize: 12, marginBottom: 4 }}>
                  <span style={{ color: '#94a3b8', textTransform: 'capitalize' }}>{f.feature.replace(/_/g, ' ')}</span>
                  <span style={{ fontFamily: 'monospace', color: f.shap > 0 ? '#f87171' : '#34d399' }}>
                    {f.shap > 0 ? '+' : ''}{f.shap.toFixed(3)}
                  </span>
                </div>
              ))}
            </div>
          ) : null
          })()}
        </div>
      )}

      {/* ── Policy Evaluation ── */}
      {policy && (
        <div style={{ background: 'rgba(30,41,59,0.5)', borderRadius: 12, padding: 16 }}>
          <p style={{ fontSize: 13, fontWeight: 600, color: '#f1f5f9', marginBottom: 10 }}>Policy Evaluation</p>
          <div style={{ display: 'flex', justifyContent: 'space-between', fontSize: 12, marginBottom: 6 }}>
            <span style={{ color: '#64748b' }}>Eligible</span>
            <span style={{ color: policy.eligible ? '#34d399' : '#f87171' }}>{policy.eligible ? 'Yes' : 'No'}</span>
          </div>
          {policy.approved_amount && (
            <div style={{ display: 'flex', justifyContent: 'space-between', fontSize: 12, marginBottom: 6 }}>
              <span style={{ color: '#64748b' }}>Approved Amount</span>
              <span style={{ color: '#e2e8f0' }}>₹{Number(policy.approved_amount).toLocaleString('en-IN')}</span>
            </div>
          )}
          {policy.rejection_reason && (
            <p style={{ fontSize: 12, color: '#f87171', marginTop: 6 }}>{policy.rejection_reason}</p>
          )}
          {policy.cited_clauses && (Array.isArray(policy.cited_clauses) ? policy.cited_clauses : []).map((c: string, i: number) => (
            <span key={i} style={{
              display: 'inline-block', marginRight: 4, marginTop: 6,
              background: 'rgba(59,130,246,0.15)', color: '#93c5fd',
              padding: '2px 8px', borderRadius: 6, fontSize: 11,
            }}>{c}</span>
          ))}
        </div>
      )}

      {/* ── Agent Timeline ── */}
      <div>
        <p style={{ fontSize: 13, fontWeight: 600, color: '#cbd5e1', marginBottom: 10 }}>Agent Timeline</p>
        <div style={{ display: 'flex', flexDirection: 'column', gap: 6 }}>
          {(claim.events || []).map((ev: any, i: number) => {
            const m      = STATUS_META[ev.status] || { label: ev.status, color: 'slate' }
            const isOpen = expanded === i
            return (
              <div key={i} style={{ border: '1px solid #1e293b', borderRadius: 10, overflow: 'hidden' }}>
                <button
                  onClick={() => setExpanded(isOpen ? null : i)}
                  style={{
                    width: '100%', display: 'flex', alignItems: 'center', gap: 10,
                    padding: '10px 12px', background: 'none', border: 'none',
                    cursor: 'pointer', textAlign: 'left',
                  }}
                >
                  <span style={{ width: 8, height: 8, borderRadius: '50%', background: '#3b82f6', flexShrink: 0 }} />
                  <span style={{ fontSize: 12, fontWeight: 500, color: '#cbd5e1', flex: 1 }}>{m.label}</span>
                  <span style={{ fontSize: 11, color: '#475569' }}>{format(new Date(ev.created_at), 'HH:mm:ss')}</span>
                  {isOpen
                    ? <ChevronDown size={12} color="#64748b" />
                    : <ChevronRight size={12} color="#64748b" />}
                </button>
                {isOpen && (
                  <div style={{ padding: '8px 12px 12px', background: 'rgba(30,41,59,0.4)', borderTop: '1px solid #1e293b' }}>
                    <p style={{ fontSize: 12, color: '#cbd5e1', lineHeight: 1.5 }}>{ev.explanation}</p>
                    <p style={{ fontSize: 11, color: '#475569', marginTop: 6 }}>
                      Agent: <span style={{ fontFamily: 'monospace', color: '#64748b' }}>{ev.agent}</span>
                    </p>
                  </div>
                )}
              </div>
            )
          })}
        </div>
      </div>

    </div>
  )
}
