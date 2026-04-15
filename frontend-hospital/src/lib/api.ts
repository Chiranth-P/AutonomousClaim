import axios from 'axios'

const BFF = 'http://localhost:8301'

const api = axios.create({ baseURL: BFF })
api.interceptors.request.use(cfg => {
  if (typeof window !== 'undefined') {
    const token = localStorage.getItem('hosp_token')
    if (token) cfg.headers.Authorization = `Bearer ${token}`
  }
  return cfg
})

export const adminApi = {
  getAuditSummary: () => api.get('/api/admin/audit-summary'),
}

export const hospitalApi = {
  demoLogin: () => api.post('/api/auth/demo-login'),
  login: (email: string, password: string) => api.post('/api/auth/login', { email, password }),
  submitClaim: (data: any) => api.post('/api/claims', data),
  listClaims: () => api.get('/api/claims'),
  getClaim: (id: string) => api.get(`/api/claims/${id}`),
  uploadDocument: (claimId: string, file: File) => {
    const fd = new FormData(); fd.append('file', file)
    return api.put(`/api/claims/${claimId}/documents`, fd, {
      headers: { 'Content-Type': 'multipart/form-data' }
    })
  },
  getAnalytics: () => api.get('/api/analytics/summary'),
}

export default api
