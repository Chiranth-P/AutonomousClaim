import { useEffect, useState } from 'react'
import { TrendingUp, AlertTriangle, DollarSign, FileCheck } from 'lucide-react'
import { adminApi } from '../lib/api'

interface Stats {
  total_processed: number
  avg_compliance:  number
  total_excess:    number
  fraud_count:     number
}

export default function QuickInsights() {
  const [stats,   setStats]   = useState<Stats | null>(null)
  const [loading, setLoading] = useState(true)

  useEffect(() => {
    adminApi.getAuditSummary()
      .then(r => setStats(r.data))
      .catch(() => {
        // Demo fallback stats
        setStats({ total_processed: 24, avg_compliance: 0.78, total_excess: 284500, fraud_count: 3 })
      })
      .finally(() => setLoading(false))
  }, [])

  const cards = stats ? [
    { label: 'Claims Audited Today', value: stats.total_processed, icon: FileCheck,    color: '#3b82f6', bg: '#eff6ff' },
    { label: 'Avg Compliance Score', value: `${(stats.avg_compliance * 100).toFixed(1)}%`, icon: TrendingUp, color: stats.avg_compliance >= 0.8 ? '#16a34a' : '#d97706', bg: stats.avg_compliance >= 0.8 ? '#f0fdf4' : '#fffbeb' },
    { label: 'Total Excess Detected', value: `₹${(stats.total_excess / 1000).toFixed(0)}K`, icon: DollarSign, color: '#dc2626', bg: '#fef2f2' },
    { label: 'Fraud Suspected',       value: stats.fraud_count,    icon: AlertTriangle, color: '#dc2626', bg: '#fef2f2' },
  ] : []

  if (loading) return (
    <div style={{ display: 'grid', gridTemplateColumns: 'repeat(4,1fr)', gap: 12, marginBottom: 20 }}>
      {[1,2,3,4].map(i => (
        <div key={i} style={{ background: '#f8fafc', borderRadius: 12, height: 80, animation: 'pulse 1.5s infinite' }} />
      ))}
    </div>
  )

  return (
    <div style={{ display: 'grid', gridTemplateColumns: 'repeat(4,1fr)', gap: 12, marginBottom: 20 }}>
      {cards.map(({ label, value, icon: Icon, color, bg }) => (
        <div key={label} style={{ background: 'white', border: '1px solid #e2e8f0', borderRadius: 12, padding: '14px 16px', boxShadow: '0 1px 3px rgba(0,0,0,0.04)' }}>
          <div style={{ display: 'flex', alignItems: 'center', justifyContent: 'space-between', marginBottom: 8 }}>
            <p style={{ fontSize: 11, color: '#6b7280', fontWeight: 500 }}>{label}</p>
            <div style={{ width: 28, height: 28, borderRadius: 8, background: bg, display: 'flex', alignItems: 'center', justifyContent: 'center' }}>
              <Icon size={14} color={color} />
            </div>
          </div>
          <p style={{ fontSize: 22, fontWeight: 800, color: '#1e293b' }}>{value}</p>
        </div>
      ))}
    </div>
  )
}
