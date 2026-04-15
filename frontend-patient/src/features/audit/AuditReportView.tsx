import { useState, useEffect } from 'react'
import { Download, AlertTriangle, CheckCircle, XCircle, Loader2, Send, FileText, Scale } from 'lucide-react'
import { claimsApi } from '../../shared/api/client'

interface Props { claimId: string }

interface AuditSummary {
  total_billed:     number
  total_approved:   number
  total_excess:     number
  compliance_score: number
  audit_decision:   string
  deviations:       any[]
}

const fmt = (n: number) => `₹${Number(n).toLocaleString('en-IN')}`

function getVerdict(score: number, excess: number, decision: string) {
  // Validation: excess > 0 cannot be COMPLIANT
  if (excess > 0 && decision === 'COMPLIANT') decision = 'REVIEW_REQUIRED'
  if (decision === 'FRAUD_SUSPECTED' || score < 0.60) return {
    label: 'FRAUD SUSPECTED', emoji: '🔴',
    bg: '#fef2f2', border: '#fecaca', color: '#991b1b',
    bar: '#ef4444',
  }
  if (decision === 'REVIEW_REQUIRED' || excess > 0) return {
    label: 'REVIEW REQUIRED', emoji: '🟡',
    bg: '#fffbeb', border: '#fde68a', color: '#92400e',
    bar: '#f59e0b',
  }
  return {
    label: 'COMPLIANT', emoji: '🟢',
    bg: '#f0fdf4', border: '#bbf7d0', color: '#166534',
    bar: '#22c55e',
  }
}

export default function AuditReportView({ claimId }: Props) {
  const [summary,    setSummary]    = useState<AuditSummary | null>(null)
  const [loading,    setLoading]    = useState(true)
  const [downloading,setDownloading]= useState(false)
  const [dispute,    setDispute]    = useState<any>(null)
  const [disputing,  setDisputing]  = useState(false)
  const [sending,    setSending]    = useState(false)
  const [error,      setError]      = useState<string | null>(null)
  const [tab,        setTab]        = useState<'summary' | 'dispute'>('summary')

  // Auto-load audit summary on mount
  useEffect(() => {
    const load = async () => {
      try {
        const res = await claimsApi.getAuditSummary(claimId)
        if (res.data.has_audit) {
          setSummary({
            total_billed:     res.data.total_billed,
            total_approved:   res.data.total_approved,
            total_excess:     res.data.total_excess,
            compliance_score: res.data.compliance_score,
            audit_decision:   res.data.audit_decision,
            deviations:       res.data.deviations || [],
          })
        }
      } catch { /* no audit yet — show download button anyway */ }
      finally { setLoading(false) }
    }
    load()
  }, [claimId])

  const downloadPDF = async () => {
    setDownloading(true); setError(null)
    try {
      const res  = await claimsApi.getAuditPDF(claimId)
      const blob = new Blob([res.data], { type: 'application/pdf' })
      const url  = URL.createObjectURL(blob)
      const a    = document.createElement('a')
      a.href = url; a.download = `audit_report_${claimId.slice(0, 8)}.pdf`; a.click()
      URL.revokeObjectURL(url)
    } catch (e: any) {
      setError('PDF download failed. ' + (e.response?.data?.detail || ''))
    } finally { setDownloading(false) }
  }

  const fileDispute = async () => {
    setDisputing(true); setError(null)
    try {
      const res = await claimsApi.fileDispute(claimId)
      setDispute(res.data); setTab('dispute')
    } catch (e: any) {
      setError(e.response?.data?.detail || 'Failed to generate dispute letter.')
    } finally { setDisputing(false) }
  }

  const sendDispute = async () => {
    if (!dispute) return
    setSending(true)
    try {
      await claimsApi.sendDispute(claimId)
      setDispute((d: any) => d ? { ...d, status: 'sent' } : d)
    } catch { setError('Failed to submit.') }
    finally { setSending(false) }
  }

  const S: React.CSSProperties = { fontFamily: 'system-ui,sans-serif' }

  return (
    <div style={{ ...S, background: 'white', borderRadius: 16, padding: 24, boxShadow: '0 1px 3px rgba(0,0,0,0.08)' }}>

      {/* Header */}
      <div style={{ display: 'flex', alignItems: 'center', gap: 10, marginBottom: 20 }}>
        <div style={{ width: 40, height: 40, borderRadius: 10, background: '#eff6ff', display: 'flex', alignItems: 'center', justifyContent: 'center' }}>
          <Scale size={20} color="#3b82f6" />
        </div>
        <div>
          <p style={{ fontWeight: 700, color: '#1e293b', fontSize: 15 }}>Billing Audit</p>
          <p style={{ fontSize: 12, color: '#6b7280' }}>Evidence-based claim analysis</p>
        </div>
      </div>

      {/* Tabs */}
      {dispute && (
        <div style={{ display: 'flex', gap: 4, marginBottom: 20, background: '#f8fafc', borderRadius: 10, padding: 4 }}>
          {(['summary', 'dispute'] as const).map(t => (
            <button key={t} onClick={() => setTab(t)} style={{
              flex: 1, padding: '8px 0', borderRadius: 8, fontSize: 13, fontWeight: 500,
              border: 'none', cursor: 'pointer',
              background: tab === t ? 'white' : 'transparent',
              color:      tab === t ? '#1e293b' : '#6b7280',
              boxShadow:  tab === t ? '0 1px 3px rgba(0,0,0,0.1)' : 'none',
            }}>
              {t === 'summary' ? '📋 Summary' : '⚖️ Dispute'}
            </button>
          ))}
        </div>
      )}

      {/* Summary tab */}
      {tab === 'summary' && (
        <>
          {loading && (
            <div style={{ textAlign: 'center', padding: '16px 0' }}>
              <Loader2 size={20} color="#3b82f6" style={{ display: 'block', margin: '0 auto 8px', animation: 'spin 1s linear infinite' }} />
              <p style={{ color: '#6b7280', fontSize: 12 }}>Loading audit data...</p>
            </div>
          )}

          {/* Audit summary card — shown if we have data */}
          {summary && (() => {
            const v = getVerdict(summary.compliance_score, summary.total_excess, summary.audit_decision)
            return (
              <div style={{ marginBottom: 16 }}>
                {/* Verdict */}
                <div style={{ background: v.bg, border: `1.5px solid ${v.border}`, borderRadius: 12, padding: '14px 18px', marginBottom: 14 }}>
                  <div style={{ display: 'flex', alignItems: 'center', gap: 10, marginBottom: 8 }}>
                    <span style={{ fontSize: 22 }}>{v.emoji}</span>
                    <p style={{ fontSize: 16, fontWeight: 800, color: v.color }}>{v.label}</p>
                  </div>
                  <div style={{ height: 8, background: 'rgba(0,0,0,0.08)', borderRadius: 999, overflow: 'hidden' }}>
                    <div style={{ height: '100%', width: `${summary.compliance_score * 100}%`, background: v.bar, borderRadius: 999 }} />
                  </div>
                  <p style={{ fontSize: 11, color: v.color, marginTop: 4, opacity: 0.8 }}>
                    Compliance Score: {(summary.compliance_score * 100).toFixed(1)}%
                  </p>
                </div>

                {/* Amounts */}
                <div style={{ display: 'grid', gridTemplateColumns: '1fr 1fr 1fr', gap: 8, marginBottom: 14 }}>
                  {[
                    { label: 'Total Billed',    value: fmt(summary.total_billed),   color: '#1e293b' },
                    { label: 'Total Approved',  value: fmt(summary.total_approved), color: '#16a34a' },
                    { label: 'Excess Charged',  value: fmt(summary.total_excess),   color: summary.total_excess > 0 ? '#dc2626' : '#16a34a' },
                  ].map(({ label, value, color }) => (
                    <div key={label} style={{ background: '#f8fafc', border: '1px solid #e2e8f0', borderRadius: 10, padding: '10px 12px', textAlign: 'center' }}>
                      <p style={{ fontSize: 9, color: '#6b7280', marginBottom: 4 }}>{label}</p>
                      <p style={{ fontSize: 13, fontWeight: 700, color }}>{value}</p>
                    </div>
                  ))}
                </div>

                {/* Flagged items preview */}
                {summary.deviations?.filter((d: any) => d.flagged).slice(0, 3).map((d: any, i: number) => (
                  <div key={i} style={{ display: 'flex', justifyContent: 'space-between', fontSize: 12, padding: '6px 12px', background: '#fef2f2', borderRadius: 8, marginBottom: 6, borderLeft: '3px solid #ef4444' }}>
                    <span style={{ color: '#374151', textTransform: 'capitalize' }}>{d.item?.replace(/_/g,' ')}</span>
                    <span style={{ color: '#dc2626', fontWeight: 600 }}>+{d.pct_deviation?.toFixed(0)}% over limit</span>
                  </div>
                ))}
              </div>
            )
          })()}

          {/* No audit yet — show download button still */}
          {!loading && !summary && (
            <div style={{ background: '#f8fafc', border: '1px solid #e2e8f0', borderRadius: 12, padding: 16, marginBottom: 16, textAlign: 'center' }}>
              <FileText size={24} color="#94a3b8" style={{ display: 'block', margin: '0 auto 8px' }} />
              <p style={{ fontSize: 13, color: '#374151', fontWeight: 600, marginBottom: 4 }}>Audit in progress</p>
              <p style={{ fontSize: 12, color: '#6b7280' }}>Download the PDF for your full audit report</p>
            </div>
          )}

          {/* Download PDF — primary action */}
          <button onClick={downloadPDF} disabled={downloading} style={{
            width: '100%', padding: '14px 0', borderRadius: 12, fontSize: 14,
            fontWeight: 700, border: 'none', cursor: downloading ? 'not-allowed' : 'pointer',
            background: downloading ? '#e2e8f0' : '#1e293b', color: 'white',
            display: 'flex', alignItems: 'center', justifyContent: 'center', gap: 8,
            marginBottom: 10,
          }}>
            {downloading ? <Loader2 size={16} style={{ animation: 'spin 1s linear infinite' }} /> : <Download size={16} />}
            {downloading ? 'Generating PDF...' : 'Download Audit Report (PDF)'}
          </button>

          <p style={{ fontSize: 11, color: '#94a3b8', textAlign: 'center', marginBottom: 14 }}>
            Includes billing comparison, key findings, legal section &amp; action guidance
          </p>

          {/* File dispute */}
          {!dispute ? (
            <button onClick={fileDispute} disabled={disputing} style={{
              width: '100%', padding: '10px 0', borderRadius: 10, fontSize: 13,
              fontWeight: 600, border: 'none', cursor: 'pointer',
              background: disputing ? '#e2e8f0' : '#fef3c7', color: '#92400e',
              display: 'flex', alignItems: 'center', justifyContent: 'center', gap: 6,
            }}>
              {disputing ? <Loader2 size={14} /> : <AlertTriangle size={14} />}
              File Dispute Letter
            </button>
          ) : (
            <button onClick={() => setTab('dispute')} style={{
              width: '100%', padding: '10px 0', borderRadius: 10, fontSize: 13,
              fontWeight: 600, border: 'none', cursor: 'pointer',
              background: '#dcfce7', color: '#166534',
              display: 'flex', alignItems: 'center', justifyContent: 'center', gap: 6,
            }}>
              <CheckCircle size={14} /> View Dispute Letter
            </button>
          )}
        </>
      )}

      {/* Dispute tab */}
      {tab === 'dispute' && dispute && (
        <>
          <div style={{ display: 'flex', alignItems: 'center', gap: 8, marginBottom: 16, padding: '10px 14px', borderRadius: 10, background: dispute.status === 'sent' ? '#dcfce7' : '#fef3c7' }}>
            {dispute.status === 'sent' ? <CheckCircle size={16} color="#16a34a" /> : <AlertTriangle size={16} color="#d97706" />}
            <p style={{ fontSize: 13, fontWeight: 600, color: dispute.status === 'sent' ? '#166534' : '#92400e' }}>
              Dispute {dispute.status === 'sent' ? 'Submitted' : 'Draft — Review before sending'}
            </p>
          </div>

          <div style={{ background: '#f8fafc', borderRadius: 12, padding: 20, marginBottom: 16, fontFamily: 'Georgia,serif', fontSize: 13, lineHeight: 1.8, color: '#1e293b', whiteSpace: 'pre-wrap', maxHeight: 400, overflowY: 'auto', border: '1px solid #e2e8f0' }}>
            {dispute.letter_text}
          </div>

          {dispute.status === 'draft' && (
            <button onClick={sendDispute} disabled={sending} style={{ width: '100%', padding: '12px 0', borderRadius: 10, fontSize: 14, fontWeight: 600, border: 'none', cursor: 'pointer', background: sending ? '#e2e8f0' : '#1e293b', color: 'white', display: 'flex', alignItems: 'center', justifyContent: 'center', gap: 8 }}>
              {sending ? <Loader2 size={16} /> : <Send size={16} />}
              {sending ? 'Submitting...' : 'Confirm & Submit Dispute'}
            </button>
          )}
        </>
      )}

      {/* Error */}
      {error && (
        <div style={{ marginTop: 12, padding: '10px 14px', borderRadius: 10, background: '#fef2f2', border: '1px solid #fecaca', display: 'flex', gap: 8, alignItems: 'center' }}>
          <XCircle size={14} color="#dc2626" />
          <p style={{ fontSize: 12, color: '#dc2626' }}>{error}</p>
        </div>
      )}
    </div>
  )
}
