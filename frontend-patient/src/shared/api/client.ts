import axios from 'axios'

const BASE = 'http://localhost:8300'

const api = axios.create({ baseURL: BASE })

api.interceptors.request.use(cfg => {
  const token = localStorage.getItem('patient_token')
  if (token) cfg.headers.Authorization = `Bearer ${token}`
  return cfg
})

export const authApi = {
  sendOtp: (aadhaar_last4: string, phone: string) =>
    api.post('/api/auth/send-otp', { aadhaar_last4, phone }),
  verifyOtp: (phone: string, otp: string) =>
    api.post('/api/auth/verify-otp', { phone, otp }),
}

export const claimsApi = {
  getStatus: (claimId: string) => api.get(`/api/claims/${claimId}/status`),
  getEvents: (claimId: string) => api.get(`/api/claims/${claimId}/events`),
  getNotifications: () => api.get('/api/notifications'),
  getCoverage: (policyId: string) => api.get(`/api/policy/${policyId}/coverage-summary`),
  getAuditReport:  (claimId: string) => api.get(`/api/claims/${claimId}/report`),
  downloadReportPDF: (claimId: string) => api.get(`/api/claims/${claimId}/report/pdf`, { responseType: 'arraybuffer' }),
  fileDispute:     (claimId: string) => api.post(`/api/claims/${claimId}/dispute`),
  sendDispute:     (claimId: string) => api.post(`/api/claims/${claimId}/dispute/send`),
  getDispute:      (claimId: string) => api.get(`/api/claims/${claimId}/dispute`),
  getAuditPDF:     (claimId: string) => api.get(`/api/claims/${claimId}/audit-pdf`, { responseType: 'arraybuffer' }),
  getAuditSummary: (claimId: string) => api.get(`/api/claims/${claimId}/audit-summary`),
}

export default api
