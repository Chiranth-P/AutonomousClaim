import { create } from 'zustand'
import { persist } from 'zustand/middleware'

interface AuthState {
  token: string | null
  patientId: string | null
  phone: string | null
  setAuth: (token: string, patientId: string, phone: string) => void
  logout: () => void
}

export const useAuthStore = create<AuthState>()(
  persist(
    (set) => ({
      token: null,
      patientId: null,
      phone: null,
      setAuth: (token, patientId, phone) => {
        localStorage.setItem('patient_token', token)
        set({ token, patientId, phone })
      },
      logout: () => {
        localStorage.removeItem('patient_token')
        set({ token: null, patientId: null, phone: null })
      },
    }),
    { name: 'patient-auth' }
  )
)
