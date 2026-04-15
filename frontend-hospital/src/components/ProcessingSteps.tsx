import { useEffect, useState } from 'react'
import { CheckCircle, Loader2, Circle } from 'lucide-react'

const STEPS = [
  { id: 'upload',    label: 'Uploading document...',         duration: 800  },
  { id: 'ocr',       label: 'Extracting text with OCR...',   duration: 2000 },
  { id: 'ai',        label: 'Analysing with AI (Groq)...',   duration: 2500 },
  { id: 'benchmark', label: 'Comparing against policy...',   duration: 1500 },
  { id: 'report',    label: 'Generating audit report...',    duration: 1000 },
]

interface Props {
  active:   boolean
  onComplete?: () => void
}

export default function ProcessingSteps({ active, onComplete }: Props) {
  const [currentStep, setCurrentStep] = useState(-1)
  const [done,        setDone]        = useState(false)

  useEffect(() => {
    if (!active) { setCurrentStep(-1); setDone(false); return }

    let step = 0
    setCurrentStep(0)

    const advance = () => {
      step++
      if (step < STEPS.length) {
        setCurrentStep(step)
        setTimeout(advance, STEPS[step].duration)
      } else {
        setDone(true)
        onComplete?.()
      }
    }

    const timer = setTimeout(advance, STEPS[0].duration)
    return () => clearTimeout(timer)
  }, [active])

  if (!active && !done) return null

  const totalProgress = done ? 100 : Math.round((currentStep / STEPS.length) * 100)

  return (
    <div style={{
      background: 'white', borderRadius: 14, padding: 20,
      border: '1px solid #e2e8f0', marginTop: 12,
      boxShadow: '0 2px 8px rgba(0,0,0,0.06)',
    }}>
      {/* Progress bar */}
      <div style={{ marginBottom: 16 }}>
        <div style={{ display: 'flex', justifyContent: 'space-between', marginBottom: 6 }}>
          <span style={{ fontSize: 12, fontWeight: 600, color: '#374151' }}>
            {done ? 'Analysis Complete' : 'Processing...'}
          </span>
          <span style={{ fontSize: 12, fontWeight: 700, color: '#3b82f6' }}>{totalProgress}%</span>
        </div>
        <div style={{ height: 6, background: '#f1f5f9', borderRadius: 999, overflow: 'hidden' }}>
          <div style={{
            height: '100%', borderRadius: 999,
            width: `${totalProgress}%`,
            background: done ? '#22c55e' : '#3b82f6',
            transition: 'width 0.5s ease, background 0.3s',
          }} />
        </div>
      </div>

      {/* Step list */}
      <div style={{ display: 'flex', flexDirection: 'column', gap: 10 }}>
        {STEPS.map((step, i) => {
          const isActive  = i === currentStep && !done
          const isComplete = i < currentStep || done

          return (
            <div key={step.id} style={{
              display: 'flex', alignItems: 'center', gap: 10,
              opacity: i > currentStep && !done ? 0.35 : 1,
              transition: 'opacity 0.3s',
            }}>
              {isComplete ? (
                <CheckCircle size={18} color="#22c55e" />
              ) : isActive ? (
                <Loader2 size={18} color="#3b82f6"
                  style={{ animation: 'spin 1s linear infinite', flexShrink: 0 }} />
              ) : (
                <Circle size={18} color="#d1d5db" />
              )}
              <span style={{
                fontSize: 13,
                color: isComplete ? '#166534' : isActive ? '#1d4ed8' : '#9ca3af',
                fontWeight: isActive ? 600 : 400,
              }}>
                {step.label}
              </span>
            </div>
          )
        })}
      </div>
    </div>
  )
}
