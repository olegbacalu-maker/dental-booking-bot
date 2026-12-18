import { useState, type FormEvent } from 'react'
import { ask } from '../../components/confirm'
import { Icon } from '../../components/Icon'
import type { DoctorGroup, DoctorGroupsData, DoctorGroupsForm } from '../settings/settings'
import type { DoctorSummary } from './doctors'

const T = {
  title: 'Grupuri',
  add: 'Grup nou',
  edit: 'Schimbă grupul',
  lblName: 'Numele grupului',
  phName: 'ex. Chirurgie',
  lblDocs: 'Medici în grup',
  leave: 'În concediu',
  need: 'Bifați cel puțin doi medici.',
  save: 'Salvează',
  cancel: 'Renunță',
  del: 'Șterge grupul',
  ask: 'Ștergeți grupul „{n}”?',
  askNote: 'Medicii rămân. Unde grupul era ales în „Programări”, se vor arăta toți medicii.',
  empty: 'Puneți medicii în grupuri, de exemplu „Chirurgie” sau „Etaj 1”: în „Programări” un grup se arată dintr-un clic, '
    + 'sub butonul „Toți medicii”.',
  hint: 'În „Programări” grupurile sunt sub butonul „Toți medicii”. Un medic poate fi în mai multe grupuri.',
} as const

const FACES = 4

interface Draft {
  /** `null` — группа новая. */
  id: string | null
  name: string
  doctors: string[]
}

interface Props {
  data: DoctorGroupsData
  /** Врачи справочника без архивных — в порядке клиники. */
  doctors: readonly DoctorSummary[]
  busy: boolean
  /** Записать тронутое; `true` — записалось. */
  onSave: (form: DoctorGroupsForm) => Promise<boolean>
}

function Face({ d }: { d: DoctorSummary }) {
  return (
    <span className="dp-grp-av" style={{ borderColor: d.color }} aria-hidden="true">
      {d.photo ? <img src={d.photo} alt="" /> : d.initials}
    </span>
  )
}

/** Блок «Grupuri» над карточками врачей: строка групп, правка — на месте, под строкой. */
export function DoctorGroups({ data, doctors, busy, onSave }: Props) {
  const [draft, setDraft] = useState<Draft | null>(null)
  const byId = new Map(doctors.map((d) => [d.id, d]))
  const was = draft?.id ? data.groups.find((g) => g.id === draft.id) : undefined
  const enough = !!draft && draft.doctors.length >= data.max.doctors

  const open = (g: DoctorGroup | null) => {
    if (g && draft?.id === g.id) setDraft(null)
    else setDraft(g ? { id: g.id, name: g.name, doctors: [...g.doctors] } : { id: null, name: '', doctors: [] })
  }
  const tick = (dk: string) => {
    if (!draft) return
    const on = draft.doctors.includes(dk)
    setDraft({ ...draft, doctors: on ? draft.doctors.filter((x) => x !== dk) : [...draft.doctors, dk] })
  }

  async function submit(e: FormEvent) {
    e.preventDefault()
    if (!draft || !draft.name.trim() || !enough) return
    const docs = doctors.map((d) => d.id).filter((id) => draft.doctors.includes(id))
    let form: DoctorGroupsForm
    if (!was) form = { new: [{ name: draft.name, doctors: docs }] }
    else {
      const edit: { name?: string; doctors?: string[] } = {}
      if (draft.name.trim() !== was.name) edit.name = draft.name
      if (docs.join() !== was.doctors.join()) edit.doctors = docs
      if (!Object.keys(edit).length) {
        setDraft(null)
        return
      }
      form = { groups: { [was.id]: edit } }
    }
    if (await onSave(form)) setDraft(null)
  }

  async function remove() {
    if (!was || !await ask({ text: T.ask.replace('{n}', was.name), note: T.askNote, danger: true })) return
    if (await onSave({ deleted: [was.id] })) setDraft(null)
  }

  return (
    <section className="dp-card dp-grp" aria-labelledby="dp-grp-h">
      <div className="dp-grp-top">
        <h2 id="dp-grp-h">{T.title}</h2>
        {data.groups.map((g) => {
          const docs = g.doctors.map((dk) => byId.get(dk)).filter((d): d is DoctorSummary => !!d)
          const shown = docs.slice(0, docs.length > FACES ? FACES - 1 : FACES)
          const on = draft?.id === g.id
          return (
            <button key={g.id} type="button" className={`dp-grp-b${on ? ' on' : ''}`} aria-expanded={on}
              title={`${T.edit}: ${docs.map((d) => d.name).join(', ')}`} disabled={busy} onClick={() => open(g)}>
              <span className="dp-grp-faces">
                {shown.map((d) => <Face key={d.id} d={d} />)}
                {docs.length > shown.length ? <span className="dp-grp-av more">+{docs.length - shown.length}</span> : null}
              </span>
              <span className="t">{g.name}</span>
              <span className="n">{docs.length}</span>
              <Icon name="pen" />
            </button>
          )
        })}
        {data.groups.length < data.max.groups && (
          <button type="button" className={`dp-btn${draft && !draft.id ? ' on' : ''}`} aria-expanded={!!draft && !draft.id}
            disabled={busy} onClick={() => open(null)}>
            <Icon name="plus" /> {T.add}
          </button>
        )}
      </div>
      {draft ? (
        <form className="dp-grp-edit" onSubmit={submit}>
          <label className="dp-grp-f">
            <span>{T.lblName}</span>
            <input type="text" className="dp-fld" value={draft.name} maxLength={data.max.name} required
              placeholder={T.phName} disabled={busy} onChange={(e) => setDraft({ ...draft, name: e.target.value })} />
          </label>
          <fieldset className="dp-grp-f" disabled={busy}>
            <legend>{T.lblDocs}</legend>
            <div className="dp-grp-docs">
              {doctors.map((d) => {
                const on = draft.doctors.includes(d.id)
                return (
                  <label key={d.id} className={`dp-grp-doc${on ? ' on' : ''}`}>
                    <input type="checkbox" checked={on} onChange={() => tick(d.id)} />
                    <Face d={d} />
                    <span className="tx">
                      <span>{d.name}</span>
                      <small>{[d.spec, d.status === 'concediu' ? T.leave : ''].filter(Boolean).join(' · ')}</small>
                    </span>
                  </label>
                )
              })}
            </div>
          </fieldset>
          <div className="dp-grp-acts">
            <button className="dp-btn pri" disabled={busy || !draft.name.trim() || !enough}>{T.save}</button>
            <button type="button" className="dp-btn" disabled={busy} onClick={() => setDraft(null)}>{T.cancel}</button>
            {enough ? null : <small className="dp-grp-need">{T.need}</small>}
            {was && (
              <button type="button" className="dp-btn dp-grp-del" disabled={busy} onClick={() => void remove()}>
                <Icon name="trash" /> {T.del}
              </button>
            )}
          </div>
        </form>
      ) : (
        <p className="dp-grp-hint">{data.groups.length ? T.hint : T.empty}</p>
      )}
    </section>
  )
}
