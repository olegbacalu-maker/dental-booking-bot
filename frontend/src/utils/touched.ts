/** Что экран изменил: `now` — новые значения тронутых полей, `was` — какими он их видел. Сервер по `was`
 *  узнаёт, что поле успел сменить другой, и отказывает, а нетронутое не меняет вовсе. */
export interface Touched<T> {
  was: Partial<T>
  now: Partial<T>
}

export function touched<T extends object>(base: T, form: T): Touched<T> {
  const out: Touched<T> = { was: {}, now: {} }
  for (const k of Object.keys(form) as (keyof T)[]) {
    if (JSON.stringify(base[k]) === JSON.stringify(form[k])) continue
    if (base[k] !== undefined) out.was[k] = base[k]
    out.now[k] = form[k]
  }
  return out
}

export const isTouched = <T extends object>(t: Touched<T>): boolean => Object.keys(t.now).length > 0
