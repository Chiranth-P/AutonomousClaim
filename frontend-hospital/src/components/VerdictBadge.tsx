interface Props {
  compliance_score: number
  audit_decision:   string
  total_excess:     number
}

export default function VerdictBadge({ compliance_score, audit_decision, total_excess }: Props) {
  const isCompliant = audit_decision === 'COMPLIANT'
  const isFraud     = audit_decision === 'FRAUD_SUSPECTED'
  const isReview    = audit_decision === 'REVIEW_REQUIRED'

  const config = {
    emoji:     isCompliant ? '🟢' : isFraud ? '🔴' : '🟡',
    label:     isCompliant ? 'COMPLIANT' : isFraud ? 'FRAUD SUSPECTED' : 'REVIEW REQUIRED',
    bg:        isCompliant ? '#f0fdf4' : isFraud ? '#fef2f2' : '#fffbeb',
    border:    isCompliant ? '#bbf7d0' : isFraud ? '#fecaca' : '#fde68a',
    color:     isCompliant ? '#166534' : isFraud ? '#991b1b' : '#92400e',
    barColor:  isCompliant ? '#22c55e' : isFraud ? '#ef4444' : '#f59e0b',
    subtext:   isCompliant
      ? 'All charges within approved limits. Claim will proceed for settlement.'
      : isFraud
      ? `₹${total_excess.toLocaleString('en-IN')} excess detected. Fraud investigation triggered.`
      : `₹${total_excess.toLocaleString('en-IN')} excess found. Manual review required before settlement.`,
  }

  return (
    <div style={{
      background:   config.bg,
      border:       `2px solid ${config.border}`,
      borderRadius: 16,
      padding:      '20px 24px',
      marginBottom: 20,
    }}>
      {/* Main verdict */}
      <div style={{ display: 'flex', alignItems: 'center', gap: 14, marginBottom: 14 }}>
        <span style={{ fontSize: 36 }}>{config.emoji}</span>
        <div>
          <p style={{ fontSize: 22, fontWeight: 800, color: config.color, letterSpacing: '-0.5px' }}>
            {config.label}
          </p>
          <p style={{ fontSize: 13, color: config.color, opacity: 0.8, marginTop: 2 }}>
            {config.subtext}
          </p>
        </div>
      </div>

      {/* Compliance score bar */}
      <div>
        <div style={{ display: 'flex', justifyContent: 'space-between', fontSize: 12, marginBottom: 6, color: config.color }}>
          <span style={{ fontWeight: 600 }}>Compliance Score</span>
          <span style={{ fontWeight: 800, fontSize: 14 }}>{(compliance_score * 100).toFixed(1)}%</span>
        </div>
        <div style={{ height: 10, background: 'rgba(0,0,0,0.08)', borderRadius: 999, overflow: 'hidden' }}>
          <div style={{
            height: '100%', borderRadius: 999,
            width: `${compliance_score * 100}%`,
            background: config.barColor,
            transition: 'width 1s ease',
          }} />
        </div>
        <div style={{ display: 'flex', justifyContent: 'space-between', fontSize: 10, marginTop: 4, color: config.color, opacity: 0.6 }}>
          <span>0% (Non-compliant)</span>
          <span>85%+ Compliant</span>
          <span>100%</span>
        </div>
      </div>

      {/* Tooltip */}
      <p style={{ fontSize: 11, color: config.color, opacity: 0.65, marginTop: 10, fontStyle: 'italic' }}>
        Score = 1 − (excess charged / total billed) · Threshold: &lt;60% = Fraud, 60–85% = Review, &gt;85% = Compliant
      </p>
    </div>
  )
}
