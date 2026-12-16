const API_BASE_URL = (
  import.meta.env.VITE_API_URL || 'http://127.0.0.1:8000'
).replace(/\/$/, '')

const TOKEN_KEY = 'modelops_access_token'

export type AuthUser = {
  id: string
  email: string
  role: string
  is_active: boolean
}

type LoginResponse = {
  access_token: string
  token_type: string
  expires_in: number
}

export function getToken(): string | null {
  return sessionStorage.getItem(TOKEN_KEY)
}

export function logout(): void {
  sessionStorage.removeItem(TOKEN_KEY)
}

export async function login(
  email: string,
  password: string,
): Promise<AuthUser> {
  const response = await fetch(`${API_BASE_URL}/api/v1/auth/login`, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ email, password }),
  })

  if (!response.ok) {
    throw new Error(
      response.status === 401
        ? 'Invalid email or password.'
        : `Login failed (HTTP ${response.status}).`,
    )
  }

  const data = await response.json() as LoginResponse
  sessionStorage.setItem(TOKEN_KEY, data.access_token)

  try {
    return await getCurrentUser()
  } catch (error) {
    logout()
    throw error
  }
}

export async function getCurrentUser(): Promise<AuthUser> {
  const response = await apiFetch('/api/v1/auth/me')

  if (!response.ok) {
    throw new Error(`Session validation failed (HTTP ${response.status}).`)
  }

  return response.json() as Promise<AuthUser>
}

export async function apiFetch(
  input: string,
  init: RequestInit = {},
): Promise<Response> {
  const token = getToken()
  const headers = new Headers(init.headers)

  if (token) {
    headers.set('Authorization', `Bearer ${token}`)
  }

  const url = input.startsWith('http')
    ? input
    : `${API_BASE_URL}${input.startsWith('/') ? input : `/${input}`}`

  const response = await fetch(url, { ...init, headers })

  if (response.status === 401 && token) {
    logout()
    window.dispatchEvent(new Event('modelops:unauthorized'))
  }

  return response
}
