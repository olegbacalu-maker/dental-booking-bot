import { useState, type FormEvent } from 'react'
import { Icon } from '../../components/Icon'
import type { ApiResult } from '../../services/api'
import { doctors, type ServiceRow } from './doctors'

const T = { save: 'Salvează serviciile' } as const

interface Props {
  dk: string
  services: ServiceRow[]
  /** Галочки, которые изменил человек; остальные показывают список сервера. */
  touched: Record<string, boolean>
  onTouch: (id: string, on: boolean) => void
  onSaved: (services: ServiceRow[], r: ApiResult<unknown>) => void
  onFail: (e: unknown) => void
}

/**
 * Галочки услуг врача. Правило «услуга не остаётся без активного врача» живёт
 * на сервере (_set_services) — здесь только выбор и отправка.
 */
export function DoctorServices({ dk, services, touched, onTouch, onSaved, onFail }: Props) {
  const on = (s: ServiceRow) => touched[s.id] ?? s.checked
  const [saving, setSaving] = useState(false)

  async function onSubmit(e: FormEvent) {
    e.preventDefault()
    setSaving(true)
    try {
      const r = await doctors.setServices(dk, services.filter(on).map((s) => s.id),
        services.filter((s) => on(s) !== s.checked).map((s) => s.id))
      onSaved(r.data.services, r)
    } catch (err) {
      onFail(err)
    } finally {
      setSaving(false)
    }
  }

  return (
    <form onSubmit={onSubmit}>
      <div className="svcpick">
        {services.map((s) => (
          <label key={s.id}>
            <input
              type="checkbox"
              checked={on(s)}
              onChange={(e) => onTouch(s.id, e.target.checked)}
              disabled={saving}
            />{' '}
            {s.name}<small>{s.note}</small>
          </label>
        ))}
      </div>
      <button className="savebtn" style={{ marginTop: 10 }} disabled={saving}>
        <Icon name="save" /> {T.save}
      </button>
    </form>
  )
}
