import React, { useState } from 'react'
import { useNavigate } from 'react-router-dom'
import { FileText, Bell, Shield, LogOut, ChevronRight, Plus } from 'lucide-react'
import { useAuthStore } from '../../shared/store/auth'
import { useQuery } from '@tanstack/react-query'
import { claimsApi } from '../../shared/api/client'
import ClaimTimeline from '../claim-tracker/ClaimTimeline'
import AuditReportView from '../audit/AuditReportView'

export default function Dashboard() {
  const { patientId, phone, logout } = useAuthStore()
  const navigate = useNavigate()
  const [selectedClaim, setSelectedClaim] = useState<string | null>(null)
  const [customClaimId, setCustomClaimId] = useState('')

  const { data: notifications } = useQuery({
    queryKey: ['notifications'],
    queryFn: () => claimsApi.getNotifications().then(r => r.data),
    refetchInterval: 10_000,
  })

  const unreadCount = (notifications || []).filter((n: any) => !n.read).length

  const handleTrackClaim = () => {
    if (customClaimId.trim()) setSelectedClaim(customClaimId.trim())
  }

  return (
    <div className="min-h-screen bg-gray-50">
      {/* Header */}
      <header className="bg-white border-b sticky top-0 z-10">
        <div className="max-w-lg mx-auto px-4 py-3 flex items-center justify-between">
          <div className="flex items-center gap-3">
            <div className="w-8 h-8 bg-blue-600 rounded-xl flex items-center justify-center">
              <Shield className="w-4 h-4 text-white" />
            </div>
            <div>
              <p className="text-sm font-semibold">AutonomousClaim</p>
              <p className="text-xs text-gray-400">{patientId}</p>
            </div>
          </div>
          <div className="flex items-center gap-2">
            <button className="relative p-2 hover:bg-gray-100 rounded-lg">
              <Bell className="w-5 h-5 text-gray-600" />
              {unreadCount > 0 && (
                <span className="absolute -top-0.5 -right-0.5 w-4 h-4 bg-red-500 text-white text-xs rounded-full flex items-center justify-center">
                  {unreadCount}
                </span>
              )}
            </button>
            <button onClick={() => { logout(); navigate('/') }} className="p-2 hover:bg-gray-100 rounded-lg">
              <LogOut className="w-5 h-5 text-gray-600" />
            </button>
          </div>
        </div>
      </header>

      <main className="max-w-lg mx-auto px-4 py-6 space-y-6">
        {/* Coverage card */}
        <div className="bg-gradient-to-br from-blue-600 to-indigo-700 rounded-2xl p-5 text-white shadow-lg">
          <p className="text-blue-100 text-sm mb-1">Sum Insured</p>
          <p className="text-3xl font-bold">₹5,00,000</p>
          <div className="mt-3 bg-white/20 rounded-full h-2">
            <div className="bg-white h-2 rounded-full" style={{ width: '25%' }} />
          </div>
          <div className="flex justify-between text-xs text-blue-100 mt-1">
            <span>Used: ₹1,25,000</span>
            <span>Available: ₹3,75,000</span>
          </div>
        </div>

        {/* Track a claim */}
        <div className="card">
          <h2 className="font-semibold text-gray-800 mb-3 flex items-center gap-2">
            <FileText className="w-4 h-4 text-blue-600" /> Track Your Claim
          </h2>
          <div className="flex gap-2">
            <input
              className="input flex-1 text-sm" placeholder="Paste claim ID..."
              value={customClaimId} onChange={e => setCustomClaimId(e.target.value)}
              onKeyDown={e => e.key === 'Enter' && handleTrackClaim()}
            />
            <button onClick={handleTrackClaim} className="btn-primary px-4">
              Track
            </button>
          </div>
        </div>

        {/* Claim timeline */}
        {selectedClaim && (
          <div>
            <div className="flex items-center justify-between mb-3">
              <h3 className="font-medium text-gray-700 text-sm">Claim: <span className="font-mono text-xs text-blue-600">{selectedClaim}</span></h3>
              <button onClick={() => setSelectedClaim(null)} className="text-xs text-gray-400 hover:text-gray-600">✕ Close</button>
            </div>
            <ClaimTimeline claimId={selectedClaim} />
            <div style={{marginTop: 16}}>
              <AuditReportView claimId={selectedClaim} />
            </div>
          </div>
        )}

        {/* Notifications */}
        {(notifications || []).length > 0 && (
          <div className="card">
            <h2 className="font-semibold text-gray-800 mb-3 flex items-center gap-2">
              <Bell className="w-4 h-4 text-blue-600" /> Notifications
            </h2>
            <div className="space-y-2">
              {(notifications || []).slice(0, 5).map((n: any) => (
                <div key={n.id} className={`flex items-start gap-3 p-3 rounded-lg ${!n.read ? 'bg-blue-50' : 'bg-gray-50'}`}>
                  <div className={`w-2 h-2 mt-1.5 rounded-full flex-shrink-0 ${!n.read ? 'bg-blue-500' : 'bg-gray-300'}`} />
                  <div>
                    <p className="text-sm text-gray-700">{n.message}</p>
                    <p className="text-xs text-gray-400 mt-0.5">
                      {n.claim_id && <span className="font-mono mr-2">{n.claim_id.slice(0, 8)}…</span>}
                    </p>
                  </div>
                </div>
              ))}
            </div>
          </div>
        )}

        {/* Quick actions */}
        <div className="card">
          <h2 className="font-semibold text-gray-800 mb-3">Quick Actions</h2>
          <div className="space-y-2">
            {[
              { label: 'View Policy Coverage', icon: Shield, color: 'blue' },
              { label: 'Raise Grievance', icon: FileText, color: 'orange' },
            ].map(({ label, icon: Icon, color }) => (
              <button key={label} className="w-full flex items-center justify-between p-3 hover:bg-gray-50 rounded-xl transition-colors">
                <div className="flex items-center gap-3">
                  <div className={`w-8 h-8 bg-${color}-100 rounded-lg flex items-center justify-center`}>
                    <Icon className={`w-4 h-4 text-${color}-600`} />
                  </div>
                  <span className="text-sm font-medium text-gray-700">{label}</span>
                </div>
                <ChevronRight className="w-4 h-4 text-gray-400" />
              </button>
            ))}
          </div>
        </div>
      </main>
    </div>
  )
}
