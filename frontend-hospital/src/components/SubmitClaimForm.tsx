'use client'
import { useState, useRef } from 'react'
import { PlusCircle, Loader2, CheckCircle, Copy, FileText, Upload, X } from 'lucide-react'
import { hospitalApi } from '../lib/api'
import api from '../lib/api'

const PROCEDURES = [
  { code: 'LAP001', label: 'Laparoscopic Surgery' },
  { code: 'CAR001', label: 'Cardiac Catheterization' },
  { code: 'ORT001', label: 'Orthopedic Procedure' },
  { code: 'ORT002', label: 'Joint Replacement' },
  { code: 'MAT001', label: 'Maternity / Delivery' },
  { code: 'NEU001', label: 'Neurology Procedure' },
  { code: 'GEN001', label: 'General Surgery' },
  { code: 'GEN002', label: 'General Procedure' },
  { code: 'URO001', label: 'Urology Procedure' },
  { code: 'COS001', label: 'Cosmetic Procedure (Excluded)' },
  { code: 'DEN001', label: 'Dental Procedure (Excluded)' },
]

interface FileEntry { file: File; label: string }
interface UploadResult {
  filename: string
  document_type: string
  patient_name?: string
  status: 'uploading' | 'done' | 'error'
  error?: string
}
interface Props { onSubmitted?: (claimId: string) => void }

export default function SubmitClaimForm({ onSubmitted }: Props) {
  const [form, setForm] = useState({
    patient_id:     'PAT-' + Math.random().toString(36).slice(2, 6).toUpperCase(),
    amount:         '',
    procedure_code: 'GEN001',
  })
  const [files,      setFiles]      = useState<FileEntry[]>([])
  const [dragging,   setDragging]   = useState(false)
  const [loading,    setLoading]    = useState(false)
  const [results,    setResults]    = useState<UploadResult[]>([])
  const [claimId,    setClaimId]    = useState<string | null>(null)
  const [error,      setError]      = useState('')
  const [copied,     setCopied]     = useState(false)
  const inputRef = useRef<HTMLInputElement>(null)

  const addFiles = (newFiles: File[]) => {
    const entries: FileEntry[] = newFiles.map(f => ({
      file: f,
      label: f.name.toLowerCase().includes('discharge') ? 'Discharge Summary' : 'Hospital Bill',
    }))
    setFiles(prev => [...prev, ...entries])
  }

  const removeFile = (i: number) => setFiles(prev => prev.filter((_, j) => j !== i))

  const handleSubmit = async () => {
    if (!form.amount || isNaN(Number(form.amount))) { setError('Enter a valid amount'); return }
    setLoading(true); setError('')

    try {
      // Step 1: Create claim
      const res = await hospitalApi.submitClaim({
        patient_id:     form.patient_id,
        amount:         parseFloat(form.amount),
        procedure_code: form.procedure_code,
        documents:      [],
      })
      const id = res.data.claim_id
      setClaimId(id)
      onSubmitted?.(id)

      // Step 2: Upload all staged files with the real claim_id
      if (files.length > 0) {
        // Wait for claim to be persisted in DB before uploading
        await new Promise(resolve => setTimeout(resolve, 2000))

        const uploadResults: UploadResult[] = files.map(f => ({
          filename: f.file.name, document_type: '', status: 'uploading',
        }))
        setResults(uploadResults)

        await Promise.all(files.map(async (entry, i) => {
          const fd = new FormData()
          fd.append('file', entry.file)
          const label = entry.file.name.toLowerCase().includes('discharge') ? 'discharge' : 'bill'
          try {
            // Use relative URL → goes through Next.js route handler → streams to FastAPI
            // This works both locally and when accessed remotely
            const token = typeof window !== 'undefined' ? localStorage.getItem('hosp_token') : ''
            const uploadResp = await fetch(
              `/api/claims/upload?claim_id=${id}&doc_label=${label}`,
              {
                method:  'POST',
                headers: { 'Authorization': `Bearer ${token}` },
                body:    fd,   // DO NOT set Content-Type — let browser set boundary
              }
            )
            if (!uploadResp.ok) {
              const errData = await uploadResp.json().catch(() => ({}))
              throw new Error((errData as any).detail || `Upload failed: ${uploadResp.status}`)
            }
            const r = { data: await uploadResp.json() }
            const patientName = r.data.extraction?.extracted_fields?.patient_name
            setResults(prev => prev.map((u, j) => j === i ? {
              ...u, status: 'done',
              document_type: r.data.document_type || '',
              patient_name: patientName,
            } : u))
          } catch (e: any) {
            const errMsg = e.response?.data?.detail || e.message || 'Upload failed'
            console.error('Upload error:', errMsg, e.response?.status)
            setResults(prev => prev.map((u, j) => j === i ? {
              ...u, status: 'error', error: errMsg,
            } : u))
          }
        }))
      }
    } catch (e: any) {
      setError(e?.response?.data?.detail || 'Submission failed')
    } finally {
      setLoading(false)
    }
  }

  const copy = () => {
    if (!claimId) return
    navigator.clipboard.writeText(claimId)
    setCopied(true)
    setTimeout(() => setCopied(false), 2000)
  }

  const reset = () => {
    setClaimId(null); setFiles([]); setResults([]); setError('')
    setForm(f => ({
      ...f,
      patient_id: 'PAT-' + Math.random().toString(36).slice(2, 6).toUpperCase(),
      amount: '',
    }))
  }

  // ── Success state ──────────────────────────────────────────────────────────
  if (claimId) return (
    <div className="card space-y-4">
      <div className="text-center">
        <div className="w-14 h-14 bg-green-100 rounded-full flex items-center justify-center mx-auto mb-3">
          <CheckCircle className="w-7 h-7 text-green-500" />
        </div>
        <p className="font-semibold text-gray-800 text-lg">Claim Submitted!</p>
        <p className="text-sm text-gray-500 mt-1">AI agents are processing now</p>
      </div>

      <div className="bg-gray-50 rounded-xl p-3">
        <p className="text-xs text-gray-500 mb-1">Claim ID (share with patient)</p>
        <div className="flex items-center gap-2">
          <code className="text-xs font-mono text-blue-700 flex-1 break-all">{claimId}</code>
          <button onClick={copy} className="p-1.5 hover:bg-gray-200 rounded">
            {copied ? <CheckCircle className="w-4 h-4 text-green-500" /> : <Copy className="w-4 h-4 text-gray-400" />}
          </button>
        </div>
      </div>

      {results.length > 0 && (
        <div className="space-y-2">
          <p className="text-sm font-medium text-gray-700">Document Processing</p>
          {results.map((r, i) => (
            <div key={i} className="flex items-center gap-3 p-3 bg-gray-50 rounded-lg border border-gray-200">
              <FileText size={15} className="text-gray-400 flex-shrink-0" />
              <div className="flex-1 min-w-0">
                <p className="text-sm font-medium text-gray-700 truncate">{r.filename}</p>
                {r.patient_name && (
                  <p className="text-xs text-green-600">✓ {r.patient_name} · {r.document_type.replace(/_/g,' ')}</p>
                )}
                {r.error && <p className="text-xs text-red-500">{r.error}</p>}
              </div>
              {r.status === 'uploading' && <Loader2 size={15} className="animate-spin text-blue-500" />}
              {r.status === 'done'      && <CheckCircle size={15} className="text-green-500" />}
              {r.status === 'error'     && <span className="text-xs text-red-500">Failed</span>}
            </div>
          ))}
        </div>
      )}

      <button onClick={reset} className="btn-secondary w-full">Submit Another Claim</button>
    </div>
  )

  // ── Form ───────────────────────────────────────────────────────────────────
  return (
    <div className="card space-y-5">
      <h2 className="font-semibold text-gray-800 flex items-center gap-2">
        <PlusCircle className="w-5 h-5 text-blue-600" /> New Claim Submission
      </h2>

      {/* Patient ID */}
      <div>
        <label className="block text-sm font-medium text-gray-700 mb-1">Patient ID</label>
        <input className="input" value={form.patient_id}
          onChange={e => setForm(f => ({ ...f, patient_id: e.target.value }))} />
      </div>

      {/* Procedure */}
      <div>
        <label className="block text-sm font-medium text-gray-700 mb-1">Procedure</label>
        <select className="input" value={form.procedure_code}
          onChange={e => setForm(f => ({ ...f, procedure_code: e.target.value }))}>
          {PROCEDURES.map(p => (
            <option key={p.code} value={p.code}>{p.code} — {p.label}</option>
          ))}
        </select>
      </div>

      {/* Amount */}
      <div>
        <label className="block text-sm font-medium text-gray-700 mb-1">Claim Amount (₹)</label>
        <div className="relative">
          <span className="absolute left-3 top-1/2 -translate-y-1/2 text-gray-500 text-sm">₹</span>
          <input className="input pl-7" type="number" placeholder="120000"
            value={form.amount} onChange={e => setForm(f => ({ ...f, amount: e.target.value }))} />
        </div>
        <p className="text-xs text-gray-400 mt-1">Max sum insured: ₹5,00,000</p>
      </div>

      {/* Document upload — shown immediately */}
      <div>
        <label className="block text-sm font-medium text-gray-700 mb-2 flex items-center gap-2">
          <FileText size={14} className="text-blue-500" />
          Attach Documents
          <span className="text-xs text-gray-400 font-normal">(optional — bill, discharge summary)</span>
        </label>

        {/* Staged files */}
        {files.length > 0 && (
          <div className="space-y-2 mb-3">
            {files.map((entry, i) => (
              <div key={i} className="flex items-center gap-3 p-2.5 bg-blue-50 rounded-lg border border-blue-200">
                <FileText size={14} className="text-blue-500 flex-shrink-0" />
                <div className="flex-1 min-w-0">
                  <p className="text-sm font-medium text-gray-700 truncate">{entry.file.name}</p>
                  <p className="text-xs text-blue-500">{entry.label}</p>
                </div>
                <button onClick={() => removeFile(i)} className="p-1 hover:bg-blue-100 rounded">
                  <X size={13} className="text-gray-400" />
                </button>
              </div>
            ))}
          </div>
        )}

        {/* Drop zone */}
        <div
          onDragOver={e => { e.preventDefault(); setDragging(true) }}
          onDragLeave={() => setDragging(false)}
          onDrop={e => {
            e.preventDefault(); setDragging(false)
            addFiles(Array.from(e.dataTransfer.files))
          }}
          onClick={() => inputRef.current?.click()}
          className={`border-2 border-dashed rounded-xl p-5 text-center cursor-pointer transition-colors ${
            dragging ? 'border-blue-400 bg-blue-50' : 'border-gray-300 hover:border-blue-300 hover:bg-gray-50'
          }`}
        >
          <input
            ref={inputRef} type="file" multiple accept=".pdf,.jpg,.jpeg,.png"
            className="hidden"
            onChange={e => { addFiles(Array.from(e.target.files || [])); e.target.value = '' }}
          />
          <Upload size={18} className="text-gray-400 mx-auto mb-2" />
          <p className="text-sm text-gray-600 font-medium">Drop files here or click to select</p>
          <p className="text-xs text-gray-400 mt-1">PDF, JPG, PNG · Hospital Bill · Discharge Summary</p>
        </div>
      </div>

      {error && <p className="text-sm text-red-500 bg-red-50 rounded-lg px-3 py-2">{error}</p>}

      <button
        onClick={handleSubmit} disabled={loading}
        className="btn-primary w-full flex items-center justify-center gap-2"
      >
        {loading
          ? <><Loader2 className="w-4 h-4 animate-spin" /> Submitting & uploading...</>
          : <><PlusCircle className="w-4 h-4" /> Submit Claim{files.length > 0 ? ` + ${files.length} document${files.length > 1 ? 's' : ''}` : ''}</>
        }
      </button>

      <p className="text-xs text-gray-400 text-center">
        Documents are OCR-processed and linked to the claim automatically
      </p>
    </div>
  )
}
