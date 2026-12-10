import { createContext, useContext } from 'react'
import type { ShellModel } from '../layouts/shell'

/** Замок журнала: контекст, а не проп — шапка внутри роутера, замок в `App` снаружи; вне провайдера кнопка — ссылка выхода. */
export type Lock = (m: ShellModel) => void

export const LockContext = createContext<Lock | null>(null)

export function useLock(): Lock | null {
  return useContext(LockContext)
}
