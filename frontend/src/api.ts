import { useCallback, useEffect, useState } from 'react'

const namespace = '/api/v1'
const key = 'apply-ledger-session'
let token = sessionStorage.getItem(key)

export function setSession(value: string | null) {
  token = value
  if (value) sessionStorage.setItem(key, value)
  else sessionStorage.removeItem(key)
}

export function hasSession() { return Boolean(token) }

async function request(path: string, init: RequestInit = {}) {
  const headers = new Headers(init.headers)
  if (token) headers.set('Authorization', `Bearer ${token}`)
  const response = await fetch(namespace + path, { ...init, headers })
  if (!response.ok) {
    if (response.status === 401 && token) {
      setSession(null)
      window.dispatchEvent(new Event('session-expired'))
    }
    const data = await response.json().catch(() => null)
    const detail = data?.detail
    throw new Error(typeof detail === 'string' ? detail
      : Array.isArray(detail) ? detail.map(item => item.msg).join(' · ')
      : detail?.message || `Request failed (${response.status}).`)
  }
  return response
}

export async function api<T>(path: string, init?: RequestInit): Promise<T> {
  const response = await request(path, init)
  return response.status === 204 ? undefined as T : response.json()
}

export function save<T>(path: string, method: string, data?: unknown, headers?: Record<string, string>): Promise<T> {
  return api(path, {
    method, headers: { ...headers, ...(data !== undefined && { 'Content-Type': 'application/json' }) },
    body: data === undefined ? undefined : JSON.stringify(data),
  })
}

export async function download(path: string, filename: string) {
  const response = await request(path)
  const url = URL.createObjectURL(await response.blob())
  const link = document.createElement('a')
  link.href = url
  link.download = filename
  link.click()
  window.setTimeout(() => URL.revokeObjectURL(url), 1000)
}

export function useData<T>(path: string | null) {
  const [version, setVersion] = useState(0)
  const [data, setData] = useState<T>()
  const [error, setError] = useState('')
  const [busy, setBusy] = useState(Boolean(path))
  const reload = useCallback(() => setVersion(value => value + 1), [])
  useEffect(() => {
    setError('')
    if (!path) { setData(undefined); setBusy(false); return }
    const controller = new AbortController()
    setBusy(true)
    api<T>(path, { signal: controller.signal }).then(value => {
      if (!controller.signal.aborted) setData(value)
    }).catch(error => {
      if (!controller.signal.aborted) { setError(error.message); setData(undefined) }
    }).finally(() => {
      if (!controller.signal.aborted) setBusy(false)
    })
    return () => controller.abort()
  }, [path, version])
  return { data, error, busy, reload, setData }
}

export function useAction() {
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState('')
  const [message, setMessage] = useState('')
  async function run<T>(action: () => Promise<T>, success = '') {
    setBusy(true); setError(''); setMessage('')
    try {
      const result = await action()
      setMessage(success)
      return result
    } catch (error) {
      setError(error instanceof Error ? error.message : 'The request failed.')
      return undefined
    } finally { setBusy(false) }
  }
  return { run, busy, error, message }
}
