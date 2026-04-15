import { clsx } from 'clsx'

const STATUS_STYLES: Record<string, string> = {
  SUBMITTED:           'badge-blue',
  DOCUMENT_PROCESSING: 'bg-purple-100 text-purple-700 badge',
  POLICY_EVALUATION:   'bg-indigo-100 text-indigo-700 badge',
  FRAUD_SCORING:       'bg-orange-100 text-orange-700 badge',
  DECISION:            'bg-yellow-100 text-yellow-700 badge',
  PAYMENT:             'bg-teal-100 text-teal-700 badge',
  SETTLED:             'badge-green',
  REJECTED:            'badge-red',
  MANUAL_REVIEW:       'bg-amber-100 text-amber-800 badge',
}

const STATUS_LABELS: Record<string, string> = {
  SUBMITTED:           'Submitted',
  DOCUMENT_PROCESSING: 'Docs Processing',
  POLICY_EVALUATION:   'Policy Check',
  FRAUD_SCORING:       'Risk Scoring',
  DECISION:            'Decision',
  PAYMENT:             'Paying',
  SETTLED:             '✓ Settled',
  REJECTED:            '✕ Rejected',
  MANUAL_REVIEW:       '⚠ Manual Review',
}

export function StatusBadge({ status }: { status: string }) {
  return (
    <span className={clsx(STATUS_STYLES[status] || 'badge-gray')}>
      {STATUS_LABELS[status] || status}
    </span>
  )
}

const RISK_STYLES: Record<string, string> = {
  low:    'badge-green',
  medium: 'badge-yellow',
  high:   'badge-red',
}
export function RiskBadge({ lane }: { lane?: string | null }) {
  if (!lane) return null
  return <span className={RISK_STYLES[lane] || 'badge-gray'}>{lane.toUpperCase()}</span>
}
