import axios from 'axios'

const api = axios.create({ baseURL: 'http://localhost:8302' })

api.interceptors.request.use(cfg => {
  const token = localStorage.getItem('admin_token')
  if (token) cfg.headers.Authorization = `Bearer ${token}`
  return cfg
})

export const adminApi = {
  demoLogin: () => api.post('/api/auth/demo-login'),
  login: (email: string, password: string) => api.post('/api/auth/login', { email, password }),
  listClaims: (params?: { status?: string; risk_lane?: string }) =>
    api.get('/api/claims', { params }),
  getClaim: (id: string) => api.get(`/api/claims/${id}`),
  manualDecision: (id: string, decision: string, reason: string, approved_amount?: number) =>
    api.post(`/api/claims/${id}/manual-decision`, { decision, reason, approved_amount }),
  getAnalytics: () => api.get('/api/analytics/overview'),
}

export default api
