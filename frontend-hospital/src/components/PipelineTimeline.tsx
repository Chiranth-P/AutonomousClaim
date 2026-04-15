import { CheckCircle, Circle, Upload, ScanText, Brain, Scale, FileText, MessageSquare } from 'lucide-react'

const PIPELINE_STEPS = [
  { id: 'uploaded',   label: 'Document Uploaded',   icon: Upload,        field: 'minio_uploaded'  },
  { id: 'ocr',        label: 'OCR Complete',         icon: ScanText,      field: 'ocr_status'      },
  { id: 'extracted',  label: 'AI Extraction Done',   icon: Brain,         field: 'extraction'      },
  { id: 'audited',    label: 'Audit Complete',        icon: Scale,         field: 'audit_report'    },
  { id: 'reported',   label: 'Report Generated',     icon: FileText,      field: 'report_generated'},
  { id: 'disputed',   label: 'Dispute Filed',         icon: MessageSquare, field: 'dispute_filed'   },
]

interface Props {
  result: Record<string, any>
  hasReport?:  boolean
  hasDispute?: boolean
}

export default function PipelineTimeline({ result, hasReport, hasDispute }: Props) {
  const isStepDone = (step: typeof PIPELINE_STEPS[0]) => {
    if (step.id === 'uploaded')  return result?.minio_uploaded === true
    if (step.id === 'ocr')       return result?.ocr_status === 'ocr_done'
    if (step.id === 'extracted') return result?.extraction?.extraction_status === 'complete'
    if (step.id === 'audited')   return !!result?.audit_report?.audit_decision
    if (step.id === 'reported')  return !!hasReport
    if (step.id === 'disputed')  return !!hasDispute
    return false
  }

  const doneCount = PIPELINE_STEPS.filter(s => isStepDone(s)).length

  return (
    <div style={{
      background: 'white', borderRadius: 14, padding: 20,
      border: '1px solid #e2e8f0', boxShadow: '0 1px 4px rgba(0,0,0,0.06)',
    }}>
      <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', marginBottom: 16 }}>
        <p style={{ fontWeight: 700, color: '#1e293b', fontSize: 14 }}>Pipeline Status</p>
        <span style={{
          fontSize: 11, fontWeight: 700, padding: '3px 10px', borderRadius: 999,
          background: doneCount === PIPELINE_STEPS.length ? '#dcfce7' : '#eff6ff',
          color: doneCount === PIPELINE_STEPS.length ? '#166534' : '#1d4ed8',
        }}>
          {doneCount}/{PIPELINE_STEPS.length} steps
        </span>
      </div>

      <div style={{ position: 'relative' }}>
        {/* Vertical line */}
        <div style={{
          position: 'absolute', left: 14, top: 18, bottom: 18,
          width: 2, background: '#f1f5f9', zIndex: 0,
        }} />

        {PIPELINE_STEPS.map((step, i) => {
          const done = isStepDone(step)
          const Icon = step.icon
          return (
            <div key={step.id} style={{
              display: 'flex', alignItems: 'center', gap: 14,
              marginBottom: i < PIPELINE_STEPS.length - 1 ? 14 : 0,
              position: 'relative', zIndex: 1,
            }}>
              {/* Icon circle */}
              <div style={{
                width: 30, height: 30, borderRadius: '50%', flexShrink: 0,
                background: done ? '#dcfce7' : '#f8fafc',
                border: `2px solid ${done ? '#22c55e' : '#e2e8f0'}`,
                display: 'flex', alignItems: 'center', justifyContent: 'center',
              }}>
                <Icon size={14} color={done ? '#16a34a' : '#9ca3af'} />
              </div>

              {/* Label */}
              <div style={{ flex: 1 }}>
                <p style={{
                  fontSize: 13, fontWeight: done ? 600 : 400,
                  color: done ? '#1e293b' : '#9ca3af',
                }}>
                  {step.label}
                </p>
              </div>

              {/* Check */}
              {done
                ? <CheckCircle size={16} color="#22c55e" />
                : <Circle      size={16} color="#d1d5db" />
              }
            </div>
          )
        })}
      </div>
    </div>
  )
}
