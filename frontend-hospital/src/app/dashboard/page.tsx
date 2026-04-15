'use client'
import { useState, useEffect, useCallback } from 'react'
import { useRouter } from 'next/navigation'
import { Shield, LogOut, Activity, FileText, BarChart3, RefreshCw, X, Loader2 } from 'lucide-react'
import { useQuery } from '@tanstack/react-query'
import { hospitalApi } from '../../lib/api'
import { StatusBadge, RiskBadge } from '../../components/StatusBadge'
import SubmitClaimForm from '../../components/SubmitClaimForm'
import ClaimTracker from '../../components/ClaimTracker'
import { useHospitalSocket } from '../../hooks/useSocket'
import { format } from 'date-fns'

type Tab = 'claims' | 'submit' | 'analytics'

export default function Dashboard() {
  const router = useRouter()
  const [tab, setTab] = useState<Tab>('claims')
  const [selectedClaim, setSelectedClaim] = useState<string | null>(null)
  const [liveUpdate, setLiveUpdate] = useState(0)

  const handleLiveEvent = useCallback(() => {
    setLiveUpdate(n => n + 1)
  }, [])

  useHospitalSocket(handleLiveEvent)

  const { data: claims = [], refetch: refetchClaims, isFetching } = useQuery({
    queryKey: ['hospital-claims', liveUpdate],
    queryFn: () => hospitalApi.listClaims().then(r => r.data),
    refetchInterval: 8_000,
  })

  const { data: analytics } = useQuery({
    queryKey: ['hospital-analytics'],
    queryFn: () => hospitalApi.getAnalytics().then(r => r.data),
    refetchInterval: 15_000,
    enabled: tab === 'analytics',
  })

  const logout = () => { localStorage.removeItem('hosp_token'); router.push('/login') }

  const navItems: { id: Tab; label: string; icon: any }[] = [
    { id: 'claims',    label: 'Claims',    icon: FileText },
    { id: 'submit',    label: 'New Claim', icon: Activity },
    { id: 'analytics', label: 'Analytics', icon: BarChart3 },
  ]

  return (
    <div className="min-h-screen flex flex-col bg-gray-50">
      {/* Topbar */}
      <header className="bg-white border-b sticky top-0 z-20">
        <div className="max-w-7xl mx-auto px-6 py-3 flex items-center justify-between">
          <div className="flex items-center gap-3">
            <div className="w-9 h-9 bg-blue-600 rounded-xl flex items-center justify-center">
              <Shield className="w-5 h-5 text-white" />
            </div>
            <div>
              <p className="font-bold text-gray-900 leading-none">AutonomousClaim</p>
              <p className="text-xs text-gray-400 leading-none mt-0.5">Hospital Dashboard</p>
            </div>
          </div>
          <div className="flex items-center gap-2">
            {liveUpdate > 0 && (
              <span className="flex items-center gap-1.5 text-xs text-green-600 bg-green-50 px-2.5 py-1 rounded-full">
                <span className="w-1.5 h-1.5 bg-green-500 rounded-full animate-pulse" />
                Live
              </span>
            )}
            <button onClick={logout} className="flex items-center gap-1.5 text-sm text-gray-500 hover:text-gray-800 px-3 py-1.5 rounded-lg hover:bg-gray-100 transition-colors">
              <LogOut className="w-4 h-4" /> Logout
            </button>
          </div>
        </div>
        {/* Tabs */}
        <div className="max-w-7xl mx-auto px-6 flex gap-1 border-t border-gray-100">
          {navItems.map(({ id, label, icon: Icon }) => (
            <button
              key={id} onClick={() => setTab(id)}
              className={`flex items-center gap-1.5 px-4 py-3 text-sm font-medium border-b-2 transition-colors ${
                tab === id ? 'border-blue-600 text-blue-600' : 'border-transparent text-gray-500 hover:text-gray-800'
              }`}
            >
              <Icon className="w-4 h-4" /> {label}
            </button>
          ))}
        </div>
      </header>

      <div className="flex-1 flex max-w-7xl mx-auto w-full px-6 py-6 gap-6">
        {/* Main content */}
        <div className="flex-1 min-w-0">
          {/* ── Claims Tab ── */}
          {tab === 'claims' && (
            <div className="space-y-4">
              <div className="flex items-center justify-between">
                <h1 className="text-lg font-bold text-gray-900">All Claims</h1>
                <button onClick={() => refetchClaims()} className="flex items-center gap-1.5 text-sm text-gray-500 hover:text-gray-700">
                  <RefreshCw className={`w-4 h-4 ${isFetching ? 'animate-spin' : ''}`} /> Refresh
                </button>
              </div>
              <div className="card p-0 overflow-hidden">
                <table className="w-full text-sm">
                  <thead className="bg-gray-50 border-b border-gray-100">
                    <tr>
                      {['Claim ID', 'Patient', 'Amount', 'Status', 'Risk', 'Submitted'].map(h => (
                        <th key={h} className="text-left px-4 py-3 text-xs font-semibold text-gray-500 uppercase tracking-wide">{h}</th>
                      ))}
                    </tr>
                  </thead>
                  <tbody className="divide-y divide-gray-50">
                    {claims.length === 0 && (
                      <tr><td colSpan={6} className="px-4 py-8 text-center text-gray-400">No claims yet. Submit your first claim →</td></tr>
                    )}
                    {claims.map((c: any) => (
                      <tr
                        key={c.id}
                        onClick={() => setSelectedClaim(c.id)}
                        className="hover:bg-blue-50/50 cursor-pointer transition-colors"
                      >
                        <td className="px-4 py-3 font-mono text-xs text-blue-600">{c.id.slice(0, 8)}…</td>
                        <td className="px-4 py-3 text-gray-700">{c.patient_id}</td>
                        <td className="px-4 py-3 font-medium text-gray-900">₹{Number(c.amount).toLocaleString('en-IN')}</td>
                        <td className="px-4 py-3"><StatusBadge status={c.status} /></td>
                        <td className="px-4 py-3"><RiskBadge lane={c.risk_lane} /></td>
                        <td className="px-4 py-3 text-gray-400">{format(new Date(c.created_at), 'dd MMM HH:mm')}</td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            </div>
          )}

          {/* ── Submit Tab ── */}
          {tab === 'submit' && (
            <div className="max-w-lg">
              <h1 className="text-lg font-bold text-gray-900 mb-4">Submit New Claim</h1>
              <SubmitClaimForm onSubmitted={(id) => { setSelectedClaim(id) }} />
            </div>
          )}

          {/* ── Analytics Tab ── */}
          {tab === 'analytics' && analytics && (
            <div className="space-y-4">
              <h1 className="text-lg font-bold text-gray-900">Analytics</h1>
              <div className="grid grid-cols-2 md:grid-cols-4 gap-4">
                {[
                  { label: 'Total Claims', value: analytics.total_claims, color: 'blue' },
                  { label: 'Settled', value: analytics.settled, color: 'green' },
                  { label: 'Rejected', value: analytics.rejected, color: 'red' },
                  { label: 'Total Value', value: `₹${(analytics.total_amount / 100000).toFixed(1)}L`, color: 'indigo' },
                ].map(({ label, value, color }) => (
                  <div key={label} className="card text-center">
                    <p className="text-2xl font-bold text-gray-900">{value}</p>
                    <p className={`text-sm text-${color}-600 mt-1`}>{label}</p>
                  </div>
                ))}
              </div>
              <div className="card">
                <h3 className="font-semibold text-gray-700 mb-3">Claims by Status</h3>
                <div className="space-y-2">
                  {(analytics.by_status || []).map((s: any) => (
                    <div key={s.status} className="flex items-center gap-3">
                      <StatusBadge status={s.status} />
                      <div className="flex-1 h-2 bg-gray-100 rounded-full overflow-hidden">
                        <div
                          className="h-full bg-blue-500 rounded-full"
                          style={{ width: `${Math.round((s.count / analytics.total_claims) * 100)}%` }}
                        />
                      </div>
                      <span className="text-sm font-mono text-gray-600 w-8 text-right">{s.count}</span>
                    </div>
                  ))}
                </div>
              </div>
            </div>
          )}
        </div>

        {/* ── Right panel: claim detail ── */}
        {selectedClaim && (
          <div className="w-96 flex-shrink-0">
            <div className="card sticky top-28">
              <div className="flex items-center justify-between mb-4">
                <h2 className="font-semibold text-gray-800">Claim Detail</h2>
                <button onClick={() => setSelectedClaim(null)} className="p-1 hover:bg-gray-100 rounded">
                  <X className="w-4 h-4 text-gray-400" />
                </button>
              </div>
              <p className="font-mono text-xs text-blue-600 mb-4 truncate">{selectedClaim}</p>
              <ClaimTracker claimId={selectedClaim} />
            </div>
          </div>
        )}
      </div>
    </div>
  )
}
