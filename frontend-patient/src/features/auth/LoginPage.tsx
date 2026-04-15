import React, { useState } from 'react'
import { useNavigate } from 'react-router-dom'
import { Shield, Phone, ArrowRight, Loader2 } from 'lucide-react'
import { authApi } from '../../shared/api/client'
import { useAuthStore } from '../../shared/store/auth'

export default function LoginPage() {
  const [step, setStep] = useState<'phone' | 'otp'>('phone')
  const [phone, setPhone] = useState('')
  const [aadhaarLast4, setAadhaarLast4] = useState('')
  const [otp, setOtp] = useState('')
  const [devOtp, setDevOtp] = useState('')
  const [loading, setLoading] = useState(false)
  const [error, setError] = useState('')
  const { setAuth } = useAuthStore()
  const navigate = useNavigate()

  const handleSendOtp = async () => {
    if (phone.length !== 10) { setError('Enter a valid 10-digit phone number'); return }
    setLoading(true); setError('')
    try {
      const res = await authApi.sendOtp(aadhaarLast4, phone)
      setDevOtp(res.data.dev_otp || '')
      setStep('otp')
    } catch { setError('Failed to send OTP') }
    finally { setLoading(false) }
  }

  const handleVerifyOtp = async () => {
    setLoading(true); setError('')
    try {
      const res = await authApi.verifyOtp(phone, otp)
      setAuth(res.data.access_token, res.data.patient_id, phone)
      navigate('/dashboard')
    } catch { setError('Invalid OTP. Try again.') }
    finally { setLoading(false) }
  }

  return (
    <div className="min-h-screen flex items-center justify-center bg-gradient-to-br from-blue-50 to-indigo-100 p-4">
      <div className="w-full max-w-md">
        {/* Logo */}
        <div className="text-center mb-8">
          <div className="inline-flex items-center justify-center w-16 h-16 bg-blue-600 rounded-2xl mb-4 shadow-lg">
            <Shield className="w-8 h-8 text-white" />
          </div>
          <h1 className="text-2xl font-bold text-gray-900">AutonomousClaim</h1>
          <p className="text-gray-500 mt-1">AI-powered health insurance claims</p>
        </div>

        <div className="card shadow-lg">
          {step === 'phone' ? (
            <>
              <h2 className="text-lg font-semibold mb-4">Login with OTP</h2>
              <div className="space-y-4">
                <div>
                  <label className="block text-sm font-medium text-gray-700 mb-1">Aadhaar Last 4 Digits</label>
                  <input
                    className="input" maxLength={4} placeholder="XXXX"
                    value={aadhaarLast4} onChange={e => setAadhaarLast4(e.target.value)}
                  />
                </div>
                <div>
                  <label className="block text-sm font-medium text-gray-700 mb-1">Mobile Number</label>
                  <div className="flex gap-2">
                    <span className="flex items-center px-3 bg-gray-100 border border-gray-300 rounded-lg text-sm text-gray-600">+91</span>
                    <input
                      className="input" type="tel" maxLength={10} placeholder="9876543210"
                      value={phone} onChange={e => setPhone(e.target.value)}
                    />
                  </div>
                </div>
                {error && <p className="text-sm text-red-500">{error}</p>}
                <button onClick={handleSendOtp} disabled={loading} className="btn-primary w-full flex items-center justify-center gap-2">
                  {loading ? <Loader2 className="w-4 h-4 animate-spin" /> : <Phone className="w-4 h-4" />}
                  Send OTP
                </button>
              </div>
            </>
          ) : (
            <>
              <h2 className="text-lg font-semibold mb-1">Enter OTP</h2>
              <p className="text-sm text-gray-500 mb-4">Sent to +91 {phone}</p>
              {devOtp && (
                <div className="bg-amber-50 border border-amber-200 rounded-lg p-3 mb-4">
                  <p className="text-xs text-amber-700">Dev mode OTP: <span className="font-mono font-bold text-amber-900">{devOtp}</span></p>
                </div>
              )}
              <div className="space-y-4">
                <input
                  className="input text-center text-2xl tracking-widest" maxLength={6}
                  placeholder="••••••" value={otp} onChange={e => setOtp(e.target.value)}
                />
                {error && <p className="text-sm text-red-500">{error}</p>}
                <button onClick={handleVerifyOtp} disabled={loading || otp.length < 6} className="btn-primary w-full flex items-center justify-center gap-2">
                  {loading ? <Loader2 className="w-4 h-4 animate-spin" /> : <ArrowRight className="w-4 h-4" />}
                  Verify & Login
                </button>
                <button onClick={() => setStep('phone')} className="btn-secondary w-full text-sm">
                  Change number
                </button>
              </div>
            </>
          )}
        </div>
      </div>
    </div>
  )
}
