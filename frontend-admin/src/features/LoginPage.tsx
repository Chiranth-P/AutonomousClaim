import { useState } from 'react'
import { useNavigate } from 'react-router-dom'
import { ShieldCheck, Loader2, Zap } from 'lucide-react'
import { adminApi } from '../lib/api'

export default function AdminLogin() {
  const [email, setEmail] = useState('admin@demo.com')
  const [password, setPassword] = useState('admin123')
  const [loading, setLoading] = useState(false)
  const [error, setError] = useState('')
  const nav = useNavigate()

  const doLogin = async (demo = false) => {
    setLoading(true); setError('')
    try {
      const res = demo ? await adminApi.demoLogin() : await adminApi.login(email, password)
      localStorage.setItem('admin_token', res.data.access_token)
      nav('/dashboard')
    } catch { setError('Invalid credentials') }
    finally { setLoading(false) }
  }

  return (
    <div className="min-h-screen flex items-center justify-center bg-gradient-to-br from-slate-950 to-slate-900 p-4">
      <div className="w-full max-w-md">
        <div className="text-center mb-8">
          <div className="inline-flex items-center justify-center w-16 h-16 bg-gradient-to-br from-blue-500 to-purple-600 rounded-2xl mb-4 shadow-lg">
            <ShieldCheck className="w-8 h-8 text-white" />
          </div>
          <h1 className="text-2xl font-bold text-white">Admin Console</h1>
          <p className="text-slate-400 mt-1 text-sm">AutonomousClaim Operations</p>
        </div>
        <div className="card space-y-4">
          <div>
            <label className="block text-xs font-medium text-slate-400 mb-1 uppercase tracking-wide">Email</label>
            <input className="input" type="email" value={email} onChange={e => setEmail(e.target.value)} />
          </div>
          <div>
            <label className="block text-xs font-medium text-slate-400 mb-1 uppercase tracking-wide">Password</label>
            <input className="input" type="password" value={password} onChange={e => setPassword(e.target.value)} />
          </div>
          {error && <p className="text-red-400 text-sm">{error}</p>}
          <button onClick={() => doLogin(false)} disabled={loading}
            className="w-full bg-blue-600 hover:bg-blue-500 text-white font-semibold py-2.5 rounded-lg flex items-center justify-center gap-2 disabled:opacity-50 transition-colors">
            {loading && <Loader2 className="w-4 h-4 animate-spin" />} Sign In
          </button>
          <button onClick={() => doLogin(true)} disabled={loading}
            className="w-full bg-purple-600/30 hover:bg-purple-600/50 border border-purple-500/40 text-purple-300 font-semibold py-2.5 rounded-lg flex items-center justify-center gap-2 transition-colors">
            <Zap className="w-4 h-4" /> Demo Login
          </button>
        </div>
        <p className="text-center text-slate-600 text-xs mt-4">admin@demo.com / admin123</p>
      </div>
    </div>
  )
}
