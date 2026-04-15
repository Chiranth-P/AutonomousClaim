import { useState, useRef, useCallback } from 'react'
import { Upload, CheckCircle, XCircle, Loader2, Eye, Tag } from 'lucide-react'
import api from '../lib/api'
import { DEMO_NORMAL, DEMO_FRAUD } from '../lib/demoData'
import VerdictBadge from './VerdictBadge'
import ProcessingSteps from './ProcessingSteps'
import PipelineTimeline from './PipelineTimeline'

interface Confidence {
  overall: number; word_accuracy: number; text_density: number; image_quality: number
}
interface OCRResult {
  document_id: string; filename: string; confidence: Confidence
  raw_text: string; page_count: number; ocr_status: string
  minio_uploaded: boolean; document_type: string; kafka_emitted: boolean
  extraction?: any; audit_report?: any; is_demo?: boolean
}

interface Props {
  claimId?:    string
  onUploaded?: (result: OCRResult) => void
  label?:      string
  accept?:     string
  docLabel?:   string
}

const DOC_TYPE_LABELS: Record<string, string> = {
  hospital_bill: '🏥 Hospital Bill', discharge_summary: '📋 Discharge Summary',
  prescription: '💊 Prescription', aadhaar: '🪪 Aadhaar ID',
  lab_report: '🔬 Lab Report', unknown: '📄 Document',
}

const fmt = (n: number) => `₹${Number(n).toLocaleString('en-IN')}`
const confColor = (v: number) => v >= 0.80 ? '#22c55e' : v >= 0.60 ? '#f59e0b' : '#ef4444'
const confLabel = (v: number) => v >= 0.80 ? 'High' : v >= 0.60 ? 'Medium' : 'Low'

type Mode = 'real' | 'demo'

export default function FileUpload({
  claimId, onUploaded,
  label = 'Upload Document',
  accept = '.pdf,.jpg,.jpeg,.png,.webp',
  docLabel = '',
}: Props) {
  const [mode,       setMode]       = useState<Mode>('real')
  const [dragging,   setDragging]   = useState(false)
  const [uploading,  setUploading]  = useState(false)
  const [processing, setProcessing] = useState(false)
  const [result,     setResult]     = useState<OCRResult | null>(null)
  const [error,      setError]      = useState<string | null>(null)
  const [showText,   setShowText]   = useState(false)
  const inputRef = useRef<HTMLInputElement>(null)

  // ── Reset everything to clean state ──────────────────────────────────────
  const resetToReal = useCallback(() => {
    console.log('[FileUpload] Mode switched to REAL — clearing demo data')
    setMode('real')
    setResult(null)
    setError(null)
    setUploading(false)
    setProcessing(false)
    setShowText(false)
  }, [])

  // ── Load demo data ────────────────────────────────────────────────────────
  const applyDemo = useCallback((type: 'normal' | 'fraud') => {
    console.log(`[FileUpload] Mode switched to DEMO (${type})`)
    setMode('demo')
    setError(null)
    setUploading(false)
    setProcessing(false)
    const data = (type === 'normal' ? DEMO_NORMAL : DEMO_FRAUD) as unknown as OCRResult
    setResult({ ...data, is_demo: true })
    onUploaded?.({ ...data, is_demo: true })
  }, [onUploaded])

  // ── Real file upload ──────────────────────────────────────────────────────
  const upload = useCallback(async (file: File) => {
    if (file.size > 10 * 1024 * 1024) { setError('File too large. Max 10MB.'); return }

    // Force real mode — wipe any demo state immediately
    console.log('[FileUpload] Uploading document — forcing REAL mode')
    setMode('real')
    setResult(null)
    setError(null)
    setUploading(true)
    setProcessing(false)

    const formData = new FormData()
    formData.append('file', file)
    let url = '/api/claims/upload'
    const params: string[] = []
    if (claimId)  params.push(`claim_id=${claimId}`)
    if (docLabel) params.push(`doc_label=${docLabel}`)
    if (params.length) url += '?' + params.join('&')

    console.log(`[FileUpload] Uploading to ${url}`)

    try {
      const res = await api.post(url, formData, {
        headers: { 'Content-Type': 'multipart/form-data' },
      })
      setUploading(false)
      setProcessing(true)
      console.log(`[FileUpload] Upload success — doc_id=${res.data.document_id} doc_type=${res.data.document_type}`)

      // Show processing animation then set real result
      setTimeout(() => {
        // Ensure we're still in real mode before setting result
        setMode('real')
        setResult(res.data)
        setProcessing(false)
        console.log(`[FileUpload] Real result set — patient=${res.data.extraction?.extracted_fields?.patient_name}`)
        onUploaded?.(res.data)
      }, 6000)
    } catch (e: any) {
      setUploading(false)
      setProcessing(false)
      const msg = e.response?.data?.detail || 'Upload failed — check that the backend is running.'
      console.error(`[FileUpload] Upload error: ${msg}`)
      setError(msg)
      // Do NOT fall back to demo — show the error clearly
    }
  }, [claimId, docLabel, onUploaded])

  const onDrop = (e: React.DragEvent) => {
    e.preventDefault(); setDragging(false)
    const file = e.dataTransfer.files[0]
    if (file) upload(file)
  }

  const ar = result?.audit_report

  return (
    <div style={{ width: '100%', fontFamily: 'system-ui, sans-serif' }}>

      {/* ── Mode toggle ──────────────────────────────────────────────────── */}
      <div style={{
        display: 'flex', alignItems: 'center', gap: 8, marginBottom: 12,
        background: '#f8fafc', borderRadius: 10, padding: '8px 12px',
        border: '1px solid #e2e8f0',
      }}>
        <span style={{ fontSize: 11, color: '#6b7280', fontWeight: 600 }}>Mode:</span>
        <button
          onClick={resetToReal}
          style={{
            padding: '4px 14px', borderRadius: 6, fontSize: 12, fontWeight: 600,
            border: 'none', cursor: 'pointer', transition: 'all 0.15s',
            background: mode === 'real' ? '#1e293b' : '#e2e8f0',
            color:      mode === 'real' ? 'white'   : '#6b7280',
          }}
        >
          📄 Real Upload
        </button>
        <button
          onClick={() => applyDemo('normal')}
          style={{
            padding: '4px 14px', borderRadius: 6, fontSize: 12, fontWeight: 600,
            border: 'none', cursor: 'pointer', transition: 'all 0.15s',
            background: mode === 'demo' ? '#166534' : '#e2e8f0',
            color:      mode === 'demo' ? 'white'   : '#6b7280',
          }}
        >
          🟢 Demo Normal
        </button>
        <button
          onClick={() => applyDemo('fraud')}
          style={{
            padding: '4px 14px', borderRadius: 6, fontSize: 12, fontWeight: 600,
            border: 'none', cursor: 'pointer', transition: 'all 0.15s',
            background: mode === 'demo' && result?.document_id === 'demo-fraud-001' ? '#991b1b' : '#e2e8f0',
            color:      mode === 'demo' && result?.document_id === 'demo-fraud-001' ? 'white'   : '#6b7280',
          }}
        >
          🔴 Demo Fraud
        </button>
      </div>

      {/* ── Real upload zone (only shown in real mode and no result yet) ── */}
      {mode === 'real' && !result && !processing && (
        <div
          onClick={() => !uploading && inputRef.current?.click()}
          onDragOver={e => { e.preventDefault(); setDragging(true) }}
          onDragLeave={() => setDragging(false)}
          onDrop={onDrop}
          style={{
            border: `2px dashed ${dragging ? '#3b82f6' : '#d1d5db'}`,
            borderRadius: 12, padding: '24px 20px', textAlign: 'center',
            cursor: uploading ? 'not-allowed' : 'pointer',
            background: dragging ? '#eff6ff' : '#fafafa',
            transition: 'all 0.2s',
          }}
        >
          <input
            ref={inputRef} type="file" accept={accept}
            onChange={e => { const f = e.target.files?.[0]; if (f) upload(f); e.target.value = '' }}
            style={{ display: 'none' }}
          />
          {uploading ? (
            <div>
              <Loader2 size={24} color="#3b82f6" style={{ display: 'block', margin: '0 auto 8px', animation: 'spin 1s linear infinite' }} />
              <p style={{ color: '#374151', fontSize: 13 }}>Uploading your document...</p>
            </div>
          ) : (
            <div>
              <Upload size={24} color="#6b7280" style={{ display: 'block', margin: '0 auto 8px' }} />
              <p style={{ color: '#374151', fontSize: 13, fontWeight: 600 }}>{label}</p>
              <p style={{ color: '#9ca3af', fontSize: 11, marginTop: 4 }}>PDF, JPG, PNG · max 10MB</p>
            </div>
          )}
        </div>
      )}

      {/* ── Processing steps ─────────────────────────────────────────────── */}
      {mode === 'real' && <ProcessingSteps active={processing} />}

      {/* ── Error (real mode only) ───────────────────────────────────────── */}
      {mode === 'real' && error && (
        <div style={{
          display: 'flex', gap: 8, alignItems: 'flex-start',
          background: '#fef2f2', border: '1px solid #fecaca',
          borderRadius: 10, padding: '10px 14px', marginTop: 8,
        }}>
          <XCircle size={14} color="#dc2626" style={{ flexShrink: 0, marginTop: 1 }} />
          <p style={{ fontSize: 12, color: '#dc2626' }}>{error}</p>
        </div>
      )}

      {/* ── Demo mode banner ─────────────────────────────────────────────── */}
      {mode === 'demo' && result && (
        <div style={{
          display: 'flex', alignItems: 'center', gap: 8, marginBottom: 12,
          background: '#fffbeb', border: '1px solid #fde68a',
          borderRadius: 10, padding: '8px 14px',
        }}>
          <span style={{ fontSize: 13 }}>⚠️</span>
          <p style={{ fontSize: 12, color: '#92400e', fontWeight: 500 }}>
            Demo mode — mock data. Click <b>📄 Real Upload</b> to use your actual documents.
          </p>
        </div>
      )}

      {/* ── Result (real or demo) ────────────────────────────────────────── */}
      {result && (
        <div style={{ display: 'flex', flexDirection: 'column', gap: 14 }}>

          {/* Verdict badge */}
          {ar?.audit_decision && (
            <VerdictBadge
              compliance_score={ar.compliance_score}
              audit_decision={ar.audit_decision}
              total_excess={ar.total_excess}
            />
          )}

          {/* Pipeline timeline */}
          <PipelineTimeline result={result} />

          {/* Document info */}
          <div style={{ background: 'white', border: '1px solid #e2e8f0', borderRadius: 12, padding: 16 }}>
            <div style={{ display: 'flex', alignItems: 'center', gap: 8, marginBottom: 12 }}>
              <CheckCircle size={16} color="#22c55e" />
              <span style={{ fontSize: 13, fontWeight: 600, color: '#1e293b' }}>
                {mode === 'real' ? 'Your document processed' : 'Demo document loaded'}
              </span>
              {result.kafka_emitted && !result.is_demo && (
                <span style={{ fontSize: 10, background: '#eff6ff', color: '#1d4ed8', padding: '2px 8px', borderRadius: 999, marginLeft: 'auto' }}>Kafka ✓</span>
              )}
            </div>

            <span style={{ display: 'inline-flex', alignItems: 'center', gap: 5, fontSize: 12, background: '#f5f3ff', color: '#6d28d9', padding: '4px 12px', borderRadius: 999, fontWeight: 500, marginBottom: 12 }}>
              <Tag size={11} /> {DOC_TYPE_LABELS[result.document_type] || result.document_type}
            </span>

            <div style={{ display: 'grid', gridTemplateColumns: '1fr 1fr 1fr', gap: 8, marginBottom: 14 }}>
              {[
                { label: 'File',  value: result.filename?.replace('.pdf','')?.slice(0, 20) },
                { label: 'Pages', value: result.page_count },
                { label: 'Time',  value: `${result.processing_time_ms || 0}ms` },
              ].map(({ label, value }) => (
                <div key={label} style={{ background: '#f8fafc', borderRadius: 8, padding: '8px 10px', textAlign: 'center' }}>
                  <p style={{ fontSize: 10, color: '#6b7280', marginBottom: 2 }}>{label}</p>
                  <p style={{ fontSize: 12, fontWeight: 600, color: '#1e293b' }}>{String(value)}</p>
                </div>
              ))}
            </div>

            {/* Confidence */}
            {result.confidence && (
              <>
                <p style={{ fontSize: 11, fontWeight: 600, color: '#374151', marginBottom: 8 }}>OCR Confidence</p>
                {(['overall','word_accuracy','text_density','image_quality'] as const).map(key => {
                  const v = result.confidence[key] || 0
                  return (
                    <div key={key} style={{ marginBottom: 8 }}>
                      <div style={{ display: 'flex', justifyContent: 'space-between', fontSize: 11, marginBottom: 3 }}>
                        <span style={{ color: '#6b7280', textTransform: 'capitalize' }}>{key.replace(/_/g,' ')}</span>
                        <span style={{ color: confColor(v), fontWeight: 600 }}>{(v*100).toFixed(1)}% ({confLabel(v)})</span>
                      </div>
                      <div style={{ height: 4, background: '#f1f5f9', borderRadius: 999, overflow: 'hidden' }}>
                        <div style={{ height: '100%', width: `${v*100}%`, background: confColor(v), borderRadius: 999 }} />
                      </div>
                    </div>
                  )
                })}
              </>
            )}
          </div>

          {/* Extracted fields */}
          {result.extraction?.extracted_fields && (
            <div style={{ background: 'white', border: '1px solid #e2e8f0', borderRadius: 12, padding: 16 }}>
              <div style={{ display: 'flex', alignItems: 'center', justifyContent: 'space-between', marginBottom: 12 }}>
                <p style={{ fontSize: 13, fontWeight: 700, color: '#1e293b' }}>🧠 AI Extracted Fields</p>
                <div style={{ display: 'flex', gap: 6 }}>
                  <span style={{ fontSize: 10, background: result.extraction.llm_used ? '#f5f3ff' : '#fffbeb', color: result.extraction.llm_used ? '#6d28d9' : '#d97706', padding: '2px 8px', borderRadius: 999 }}>
                    {result.extraction.llm_used ? 'Groq LLM' : 'Regex fallback'}
                  </span>
                  <span style={{ fontSize: 10, color: '#6b7280' }}>{result.extraction.processing_time_ms}ms</span>
                </div>
              </div>
              <div style={{ display: 'grid', gridTemplateColumns: '1fr 1fr', gap: 8 }}>
                {Object.entries(result.extraction.extracted_fields)
                  .filter(([k, v]) => v !== null && v !== '' && !Array.isArray(v) && k !== 'line_items')
                  .slice(0, 8)
                  .map(([key, value]) => {
                    const detail = result.extraction?.field_confidence?.[key]
                    const conf   = detail?.confidence || 0
                    const source = detail?.source || 'unknown'
                    return (
                      <div key={key} style={{ background: '#f8fafc', borderRadius: 8, padding: '8px 10px' }}>
                        <div style={{ height: 3, background: '#e2e8f0', borderRadius: 999, marginBottom: 6, overflow: 'hidden' }}>
                          <div style={{ height: '100%', width: `${conf*100}%`, background: confColor(conf), borderRadius: 999 }} />
                        </div>
                        <div style={{ display: 'flex', justifyContent: 'space-between', marginBottom: 2 }}>
                          <p style={{ fontSize: 9, color: '#9ca3af', textTransform: 'capitalize' }}>{key.replace(/_/g,' ')}</p>
                          <span style={{ fontSize: 9, color: source==='llm'?'#6d28d9':source==='regex'?'#d97706':'#9ca3af' }}>{source}</span>
                        </div>
                        <p style={{ fontSize: 12, fontWeight: 600, color: '#1e293b', overflow: 'hidden', textOverflow: 'ellipsis', whiteSpace: 'nowrap' }}>
                          {typeof value === 'number' ? fmt(value as number) : String(value)}
                        </p>
                      </div>
                    )
                  })}
              </div>
            </div>
          )}

          {/* Audit deviations */}
          {ar?.deviations?.length > 0 && (
            <div style={{ background: 'white', border: '1px solid #e2e8f0', borderRadius: 12, padding: 16 }}>
              <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', marginBottom: 12 }}>
                <p style={{ fontSize: 13, fontWeight: 700, color: '#1e293b' }}>⚖️ Billing vs Benchmarks</p>
                <div style={{ fontSize: 11, display: 'flex', gap: 10, color: '#6b7280' }}>
                  <span>Billed: <b style={{ color: '#1e293b' }}>{fmt(ar.total_billed)}</b></span>
                  <span>Approved: <b style={{ color: '#16a34a' }}>{fmt(ar.total_approved)}</b></span>
                  {ar.total_excess > 0 && <span>Excess: <b style={{ color: '#dc2626' }}>{fmt(ar.total_excess)}</b></span>}
                </div>
              </div>
              {ar.deviations.map((d: any, i: number) => {
                const sevColor = d.severity==='critical'?'#dc2626':d.severity==='high'?'#ea580c':d.severity==='medium'?'#d97706':'#22c55e'
                return (
                  <div key={i} style={{ marginBottom: 10, padding: '10px 12px', borderRadius: 10, background: d.flagged?'#fef2f2':'#f0fdf4', borderLeft: `3px solid ${sevColor}` }}>
                    <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', marginBottom: 4 }}>
                      <span style={{ fontSize: 12, fontWeight: 600, color: '#1e293b', textTransform: 'capitalize' }}>{d.item.replace(/_/g,' ')}</span>
                      <span style={{ fontSize: 12, fontWeight: 700, color: d.flagged?'#dc2626':'#16a34a' }}>{d.flagged?`+${d.pct_deviation}%`:'✓'}</span>
                    </div>
                    <div style={{ display: 'flex', gap: 16, fontSize: 11, color: '#6b7280' }}>
                      <span>Billed: <b style={{ color: d.flagged?'#dc2626':'#1e293b' }}>{fmt(d.billed)}</b></span>
                      <span>Approved: <b style={{ color: '#16a34a' }}>{fmt(d.benchmark)}</b></span>
                      {d.excess > 0 && <span>Excess: <b style={{ color: '#dc2626' }}>{fmt(d.excess)}</b></span>}
                    </div>
                    {d.explanation && <p style={{ fontSize: 11, color: '#6b7280', marginTop: 4, lineHeight: 1.4 }}>{d.explanation}</p>}
                  </div>
                )
              })}
              {ar.patient_summary && (
                <div style={{ marginTop: 12, padding: '10px 14px', background: '#f8fafc', borderRadius: 10, borderLeft: '3px solid #3b82f6' }}>
                  <p style={{ fontSize: 12, color: '#374151', lineHeight: 1.6 }}>{ar.patient_summary}</p>
                </div>
              )}
            </div>
          )}

          {/* Raw text */}
          {result.raw_text && mode === 'real' && (
            <button onClick={() => setShowText(v => !v)} style={{ display: 'flex', alignItems: 'center', justifyContent: 'center', gap: 6, background: '#f8fafc', border: '1px solid #e2e8f0', borderRadius: 8, padding: '8px', fontSize: 12, color: '#6b7280', cursor: 'pointer', width: '100%' }}>
              <Eye size={12} /> {showText ? 'Hide' : 'View'} raw OCR text
            </button>
          )}
          {showText && mode === 'real' && (
            <pre style={{ background: '#0f172a', border: '1px solid #1e293b', borderRadius: 8, padding: 12, fontSize: 10, color: '#94a3b8', overflowX: 'auto', maxHeight: 160, overflowY: 'auto', whiteSpace: 'pre-wrap', fontFamily: 'monospace' }}>
              {result.raw_text}
            </pre>
          )}

          {/* Reset button */}
          {mode === 'real' && (
            <button onClick={resetToReal} style={{ fontSize: 11, color: '#9ca3af', background: 'none', border: 'none', cursor: 'pointer', textDecoration: 'underline', textAlign: 'center' }}>
              Upload different document
            </button>
          )}
        </div>
      )}
    </div>
  )
}
