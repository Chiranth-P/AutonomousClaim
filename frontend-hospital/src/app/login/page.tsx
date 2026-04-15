'use client'
import { useState } from 'react'
import { useRouter } from 'next/navigation'
import { Shield, Loader2, Zap } from 'lucide-react'
import { hospitalApi } from '../../lib/api'

export default function LoginPage() {
  const [email, setEmail] = useState('hospital@demo.com')
  const [password, setPassword] = useState('demo123')
  const [loading, setLoading] = useState(false)
  const [error, setError] = useState('')
  const router = useRouter()

  const doLogin = async (demo = false) => {
    setLoading(true); setError('')
    try {
      const res = demo
        ? await hospitalApi.demoLogin()
        : await hospitalApi.login(email, password)
      localStorage.setItem('hosp_token', res.data.access_token)
      localStorage.setItem('hosp_user', JSON.stringify(res.data.user))
      router.push('/dashboard')
    } catch {
      setError('Invalid credentials')
    } finally {
      setLoading(false)
    }
  }

  return (
    <div className="min-h-screen flex items-center justify-center bg-gradient-to-br from-slate-900 to-blue-950 p-4">
      <div className="w-full max-w-md">
        <div className="text-center mb-8">
          <div className="inline-flex items-center justify-center w-16 h-16 bg-blue-500 rounded-2xl mb-4 shadow-lg shadow-blue-500/30">
            <Shield className="w-8 h-8 text-white" />
          </div>
          <h1 className="text-2xl font-bold text-white">Hospital Portal</h1>
          <p className="text-blue-300 mt-1 text-sm">AutonomousClaim — Claim Management</p>
        </div>

        <div className="bg-white/10 backdrop-blur-sm border border-white/20 rounded-2xl p-6 shadow-xl">
          <div className="space-y-4">
            <div>
              <label className="block text-sm font-medium text-blue-100 mb-1">Email</label>
              <input
                className="w-full bg-white/10 border border-white/20 rounded-lg px-3 py-2 text-white placeholder-white/40 focus:outline-none focus:ring-2 focus:ring-blue-400 text-sm"
                type="email" value={email} onChange={e => setEmail(e.target.value)}
                placeholder="hospital@demo.com"
              />
            </div>
            <div>
              <label className="block text-sm font-medium text-blue-100 mb-1">Password</label>
              <input
                className="w-full bg-white/10 border border-white/20 rounded-lg px-3 py-2 text-white placeholder-white/40 focus:outline-none focus:ring-2 focus:ring-blue-400 text-sm"
                type="password" value={password} onChange={e => setPassword(e.target.value)}
              />
            </div>
            {error && <p className="text-red-400 text-sm">{error}</p>}
            <button
              onClick={() => doLogin(false)} disabled={loading}
              className="w-full bg-blue-500 hover:bg-blue-400 text-white font-semibold py-2.5 rounded-lg transition-colors flex items-center justify-center gap-2 disabled:opacity-50"
            >
              {loading ? <Loader2 className="w-4 h-4 animate-spin" /> : null}
              Sign In
            </button>
            <div className="relative flex items-center gap-3">
              <div className="flex-1 h-px bg-white/20" />
              <span className="text-white/40 text-xs">or</span>
              <div className="flex-1 h-px bg-white/20" />
            </div>
            <button
              onClick={() => doLogin(true)} disabled={loading}
              className="w-full bg-emerald-500/20 hover:bg-emerald-500/30 border border-emerald-400/40 text-emerald-300 font-semibold py-2.5 rounded-lg transition-colors flex items-center justify-center gap-2"
            >
              <Zap className="w-4 h-4" />
              One-Click Demo Login
            </button>
          </div>
        </div>

        <p className="text-center text-white/30 text-xs mt-6">
          Demo: hospital@demo.com / demo123
        </p>
      </div>
    </div>
  )
}
