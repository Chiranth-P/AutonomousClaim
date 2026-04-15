import { useState, useCallback, useEffect } from 'react'
import { useNavigate } from 'react-router-dom'
import { useQuery, useQueryClient } from '@tanstack/react-query'
import { adminApi } from '../lib/api'
import { useAdminSocket } from '../hooks/useSocket'
import ClaimDetailPanel from './ClaimDetailPanel'
import { ShieldCheck, LogOut, Activity, BarChart3, AlertTriangle, Filter, RefreshCw, Loader2, X } from 'lucide-react'
import { format } from 'date-fns'
import { BarChart, Bar, XAxis, YAxis, Tooltip, ResponsiveContainer, Cell } from 'recharts'

const STATUS_STYLES: Record<string, { bg: string; color: string }> = {
  SUBMITTED:           { bg: 'rgba(59,130,246,0.2)',   color: '#93c5fd' },
  DOCUMENT_PROCESSING: { bg: 'rgba(139,92,246,0.2)',   color: '#c4b5fd' },
  POLICY_EVALUATION:   { bg: 'rgba(99,102,241,0.2)',   color: '#a5b4fc' },
  FRAUD_SCORING:       { bg: 'rgba(249,115,22,0.2)',   color: '#fdba74' },
  DECISION:            { bg: 'rgba(234,179,8,0.2)',    color: '#fde047' },
  PAYMENT:             { bg: 'rgba(20,184,166,0.2)',   color: '#5eead4' },
  SETTLED:             { bg: 'rgba(34,197,94,0.2)',    color: '#86efac' },
  REJECTED:            { bg: 'rgba(239,68,68,0.2)',    color: '#fca5a5' },
  MANUAL_REVIEW:       { bg: 'rgba(245,158,11,0.2)',   color: '#fcd34d' },
}

const RISK_STYLES: Record<string, { bg: string; color: string }> = {
  low:    { bg: 'rgba(34,197,94,0.2)',  color: '#86efac' },
  medium: { bg: 'rgba(234,179,8,0.2)', color: '#fde047' },
  high:   { bg: 'rgba(239,68,68,0.2)', color: '#fca5a5' },
}

type Tab = 'queue' | 'analytics'

export default function AdminDashboard() {
  const nav = useNavigate()
  const qc  = useQueryClient()
  const [tab,          setTab]         = useState<Tab>('queue')
  const [selectedId,   setSelectedId]  = useState<string | null>(null)
  const [filterStatus, setFilterStatus] = useState('')
  const [filterRisk,   setFilterRisk]   = useState('')
  const [liveCount,    setLiveCount]    = useState(0)

  const onLive = useCallback(() => {
    setLiveCount(n => n + 1)
    qc.invalidateQueries({ queryKey: ['admin-claims'] })
  }, [qc])

  useAdminSocket(onLive)

  const { data: claims = [], isFetching, refetch } = useQuery({
    queryKey: ['admin-claims', filterStatus, filterRisk],
    queryFn: () => adminApi.listClaims({
      ...(filterStatus ? { status: filterStatus } : {}),
      ...(filterRisk   ? { risk_lane: filterRisk } : {}),
    }).then(r => r.data),
    refetchInterval: 5000,
  })

  const { data: analytics } = useQuery({
    queryKey: ['admin-analytics'],
    queryFn:  () => adminApi.getAnalytics().then(r => r.data),
    refetchInterval: 20_000,
    enabled: tab === 'analytics',
  })

  const manualCount = claims.filter((c: any) => c.status === 'MANUAL_REVIEW').length
  const logout = () => { localStorage.removeItem('admin_token'); nav('/') }

  return (
    <div style={{ minHeight: '100vh', background: '#020817', display: 'flex', flexDirection: 'column' }}>

      {/* ── Topbar ── */}
      <header style={{
        background: '#0f172a', borderBottom: '1px solid #1e293b',
        position: 'sticky', top: 0, zIndex: 20,
      }}>
        <div style={{ maxWidth: 1400, margin: '0 auto', padding: '0 24px', display: 'flex', alignItems: 'center', justifyContent: 'space-between', height: 56 }}>
          <div style={{ display: 'flex', alignItems: 'center', gap: 12 }}>
            <div style={{
              width: 36, height: 36, borderRadius: 10,
              background: 'linear-gradient(135deg,#3b82f6,#8b5cf6)',
              display: 'flex', alignItems: 'center', justifyContent: 'center',
            }}>
              <ShieldCheck size={18} color="white" />
            </div>
            <div>
              <p style={{ fontWeight: 700, color: '#f1f5f9', fontSize: 14, lineHeight: 1.2 }}>AutonomousClaim</p>
              <p style={{ fontSize: 11, color: '#64748b', lineHeight: 1.2 }}>Admin Console</p>
            </div>
          </div>

          <div style={{ display: 'flex', alignItems: 'center', gap: 12 }}>
            {liveCount > 0 && (
              <div style={{ display: 'flex', alignItems: 'center', gap: 6, fontSize: 12, color: '#34d399', background: 'rgba(52,211,153,0.1)', padding: '4px 12px', borderRadius: 999 }}>
                <span style={{ width: 6, height: 6, borderRadius: '50%', background: '#34d399', animation: 'pulse 2s infinite' }} />
                {liveCount} live event{liveCount !== 1 ? 's' : ''}
              </div>
            )}
            {manualCount > 0 && (
              <div style={{ display: 'flex', alignItems: 'center', gap: 6, fontSize: 12, color: '#fbbf24', background: 'rgba(251,191,36,0.1)', padding: '4px 12px', borderRadius: 999 }}>
                <AlertTriangle size={12} />
                {manualCount} need review
              </div>
            )}
            <button onClick={logout} style={{ display: 'flex', alignItems: 'center', gap: 6, fontSize: 13, color: '#64748b', background: 'none', border: 'none', cursor: 'pointer', padding: '6px 12px', borderRadius: 8 }}>
              <LogOut size={14} /> Logout
            </button>
          </div>
        </div>

        {/* Tabs */}
        <div style={{ maxWidth: 1400, margin: '0 auto', padding: '0 24px', display: 'flex', borderTop: '1px solid #1e293b' }}>
          {(['queue', 'analytics'] as Tab[]).map(t => (
            <button key={t} onClick={() => setTab(t)} style={{
              display: 'flex', alignItems: 'center', gap: 6, padding: '12px 16px',
              fontSize: 13, fontWeight: 500, border: 'none', background: 'none', cursor: 'pointer',
              borderBottom: tab === t ? '2px solid #3b82f6' : '2px solid transparent',
              color: tab === t ? '#60a5fa' : '#64748b',
              textTransform: 'capitalize',
            }}>
              {t === 'queue' ? <Activity size={14} /> : <BarChart3 size={14} />}
              {t === 'queue' ? 'Claims Queue' : 'Analytics'}
            </button>
          ))}
        </div>
      </header>

      {/* ── Body ── */}
      <div style={{ flex: 1, maxWidth: 1400, margin: '0 auto', width: '100%', padding: '20px 24px', display: 'flex', gap: 20 }}>

        {/* ── Main column ── */}
        <div style={{ flex: 1, minWidth: 0 }}>

          {/* QUEUE TAB */}
          {tab === 'queue' && (
            <div>
              {/* Filters */}
              <div style={{ display: 'flex', alignItems: 'center', gap: 12, marginBottom: 16, flexWrap: 'wrap' }}>
                <div style={{ display: 'flex', alignItems: 'center', gap: 6, fontSize: 12, color: '#64748b' }}>
                  <Filter size={13} /> Filters:
                </div>
                <select
                  value={filterStatus} onChange={e => setFilterStatus(e.target.value)}
                  style={{ background: '#1e293b', border: '1px solid #334155', borderRadius: 8, padding: '6px 12px', fontSize: 12, color: '#cbd5e1', cursor: 'pointer' }}
                >
                  <option value="">All Statuses</option>
                  {['SUBMITTED','DOCUMENT_PROCESSING','POLICY_EVALUATION','FRAUD_SCORING','DECISION','PAYMENT','SETTLED','REJECTED','MANUAL_REVIEW'].map(s => (
                    <option key={s} value={s}>{s.replace(/_/g,' ')}</option>
                  ))}
                </select>
                <select
                  value={filterRisk} onChange={e => setFilterRisk(e.target.value)}
                  style={{ background: '#1e293b', border: '1px solid #334155', borderRadius: 8, padding: '6px 12px', fontSize: 12, color: '#cbd5e1', cursor: 'pointer' }}
                >
                  <option value="">All Risk Lanes</option>
                  <option value="low">Low</option>
                  <option value="medium">Medium</option>
                  <option value="high">High</option>
                </select>
                {(filterStatus || filterRisk) && (
                  <button onClick={() => { setFilterStatus(''); setFilterRisk('') }}
                    style={{ fontSize: 12, color: '#64748b', background: 'none', border: 'none', cursor: 'pointer' }}>
                    Clear
                  </button>
                )}
                <button onClick={() => refetch()} style={{ marginLeft: 'auto', display: 'flex', alignItems: 'center', gap: 6, fontSize: 12, color: '#64748b', background: 'none', border: 'none', cursor: 'pointer' }}>
                  <RefreshCw size={13} className={isFetching ? 'animate-spin' : ''} /> Refresh
                </button>
              </div>

              {/* Table */}
              <div style={{ background: '#0f172a', border: '1px solid #1e293b', borderRadius: 14, overflow: 'hidden' }}>
                <table style={{ width: '100%', borderCollapse: 'collapse', fontSize: 12 }}>
                  <thead>
                    <tr style={{ borderBottom: '1px solid #1e293b' }}>
                      {['Claim ID','Patient','Hospital','Amount','Status','Risk','Fraud Score','Submitted'].map(h => (
                        <th key={h} style={{ textAlign: 'left', padding: '12px 16px', color: '#64748b', fontSize: 11, fontWeight: 600, textTransform: 'uppercase', letterSpacing: '0.05em' }}>{h}</th>
                      ))}
                    </tr>
                  </thead>
                  <tbody>
                    {claims.length === 0 && (
                      <tr><td colSpan={8} style={{ padding: '40px 16px', textAlign: 'center', color: '#475569' }}>
                        {isFetching ? <Loader2 size={20} className="animate-spin" style={{ margin: '0 auto' }} /> : 'No claims match current filters'}
                      </td></tr>
                    )}
                    {claims.map((c: any) => {
                      const ss = STATUS_STYLES[c.status] || { bg: 'rgba(100,116,139,0.2)', color: '#94a3b8' }
                      const rs = c.risk_lane ? RISK_STYLES[c.risk_lane] : null
                      const isSelected = c.id === selectedId
                      const isManual   = c.status === 'MANUAL_REVIEW'
                      return (
                        <tr key={c.id}
                          onClick={() => setSelectedId(isSelected ? null : c.id)}
                          style={{
                            borderBottom: '1px solid rgba(30,41,59,0.5)',
                            cursor: 'pointer',
                            background: isSelected ? 'rgba(59,130,246,0.08)' : isManual ? 'rgba(245,158,11,0.04)' : 'transparent',
                            borderLeft: isManual ? '3px solid #f59e0b' : '3px solid transparent',
                          }}
                        >
                          <td style={{ padding: '12px 16px', fontFamily: 'monospace', color: '#60a5fa' }}>{c.id.slice(0,8)}…</td>
                          <td style={{ padding: '12px 16px', color: '#cbd5e1' }}>{c.patient_id}</td>
                          <td style={{ padding: '12px 16px', color: '#94a3b8' }}>{c.hospital_id}</td>
                          <td style={{ padding: '12px 16px', color: '#f1f5f9', fontWeight: 600 }}>₹{Number(c.amount).toLocaleString('en-IN')}</td>
                          <td style={{ padding: '12px 16px' }}>
                            <span style={{ padding: '3px 10px', borderRadius: 999, fontSize: 11, fontWeight: 500, background: ss.bg, color: ss.color }}>
                              {c.status?.replace(/_/g,' ')}
                            </span>
                          </td>
                          <td style={{ padding: '12px 16px' }}>
                            {rs && <span style={{ padding: '3px 10px', borderRadius: 999, fontSize: 11, fontWeight: 500, background: rs.bg, color: rs.color }}>{c.risk_lane?.toUpperCase()}</span>}
                          </td>
                          <td style={{ padding: '12px 16px', fontFamily: 'monospace', color: c.composite_score > 0.7 ? '#f87171' : c.composite_score > 0.4 ? '#fbbf24' : '#34d399' }}>
                            {c.composite_score != null ? `${(c.composite_score * 100).toFixed(1)}%` : '—'}
                          </td>
                          <td style={{ padding: '12px 16px', color: '#475569' }}>{format(new Date(c.created_at), 'dd MMM HH:mm')}</td>
                        </tr>
                      )
                    })}
                  </tbody>
                </table>
              </div>
            </div>
          )}

          {/* ANALYTICS TAB */}
          {tab === 'analytics' && analytics && (
            <div style={{ display: 'flex', flexDirection: 'column', gap: 20 }}>
              <div style={{ display: 'grid', gridTemplateColumns: 'repeat(4,1fr)', gap: 12 }}>
                {[
                  { label: 'Total Claims', value: analytics.total_claims,   color: '#60a5fa' },
                  { label: 'Avg Amount',   value: `₹${(analytics.avg_amount/1000).toFixed(0)}K`, color: '#c4b5fd' },
                  { label: 'Settled',      value: analytics.by_status?.find((s:any)=>s.status==='SETTLED')?.count || 0, color: '#34d399' },
                  { label: 'High Risk',    value: analytics.by_risk_lane?.find((r:any)=>r.risk_lane==='high')?.count || 0, color: '#f87171' },
                ].map(({ label, value, color }) => (
                  <div key={label} style={{ background: '#0f172a', border: '1px solid #1e293b', borderRadius: 14, padding: '16px 20px' }}>
                    <p style={{ fontSize: 24, fontWeight: 700, color: '#f1f5f9' }}>{value}</p>
                    <p style={{ fontSize: 13, color, marginTop: 4 }}>{label}</p>
                  </div>
                ))}
              </div>

              <div style={{ display: 'grid', gridTemplateColumns: '1fr 1fr', gap: 20 }}>
                <div style={{ background: '#0f172a', border: '1px solid #1e293b', borderRadius: 14, padding: 20 }}>
                  <p style={{ fontSize: 13, fontWeight: 600, color: '#cbd5e1', marginBottom: 16 }}>Claims by Status</p>
                  <ResponsiveContainer width="100%" height={200}>
                    <BarChart data={analytics.by_status || []} layout="vertical">
                      <XAxis type="number" tick={{ fontSize: 10, fill: '#64748b' }} />
                      <YAxis dataKey="status" type="category" width={130} tick={{ fontSize: 10, fill: '#64748b' }} tickFormatter={(v: string) => v.replace(/_/g,' ')} />
                      <Tooltip contentStyle={{ background: '#1e293b', border: '1px solid #334155', borderRadius: 8, fontSize: 11 }} />
                      <Bar dataKey="count" radius={[0,4,4,0]}>
                        {(analytics.by_status || []).map((_: any, i: number) => (
                          <Cell key={i} fill={['#3b82f6','#8b5cf6','#6366f1','#f97316','#eab308','#14b8a6','#22c55e','#ef4444','#f59e0b'][i % 9]} />
                        ))}
                      </Bar>
                    </BarChart>
                  </ResponsiveContainer>
                </div>

                <div style={{ background: '#0f172a', border: '1px solid #1e293b', borderRadius: 14, padding: 20 }}>
                  <p style={{ fontSize: 13, fontWeight: 600, color: '#cbd5e1', marginBottom: 16 }}>Recent Fraud Scores</p>
                  <div style={{ display: 'flex', flexDirection: 'column', gap: 10 }}>
                    {(analytics.recent_fraud_scores || []).slice(0,8).map((f: any) => {
                      const pct = f.composite_score * 100
                      const col = pct > 70 ? '#ef4444' : pct > 40 ? '#f59e0b' : '#22c55e'
                      return (
                        <div key={f.claim_id} style={{ display: 'flex', alignItems: 'center', gap: 10 }}>
                          <span style={{ fontFamily: 'monospace', fontSize: 11, color: '#475569', width: 70 }}>{String(f.claim_id).slice(0,8)}</span>
                          <div style={{ flex: 1, height: 6, background: '#1e293b', borderRadius: 999, overflow: 'hidden' }}>
                            <div style={{ height: '100%', borderRadius: 999, width: `${pct}%`, background: col }} />
                          </div>
                          <span style={{ fontFamily: 'monospace', fontSize: 12, color: col, width: 40, textAlign: 'right' }}>{pct.toFixed(0)}%</span>
                        </div>
                      )
                    })}
                  </div>
                </div>
              </div>
            </div>
          )}
        </div>

        {/* ── Right panel — properly scrollable ── */}
        {selectedId && (
          <div style={{ width: 420, flexShrink: 0 }}>
            <div style={{
              position: 'sticky',
              top: 110,
              maxHeight: 'calc(100vh - 130px)',
              overflowY: 'auto',
              background: '#0f172a',
              border: '1px solid #1e293b',
              borderRadius: 14,
              padding: 20,
            }}>
              <ClaimDetailPanel claimId={selectedId} onClose={() => setSelectedId(null)} />
            </div>
          </div>
        )}
      </div>
    </div>
  )
}
