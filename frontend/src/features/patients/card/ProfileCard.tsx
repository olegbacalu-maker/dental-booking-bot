import { useEffect, useLayoutEffect, useRef, useState, type FormEvent } from 'react'
import { AppLink, useAppNavigate } from '../../../components/AppLink'
import { ask } from '../../../components/confirm'
import { Icon } from '../../../components/Icon'
import type { IconName } from '../../../components/icons'
import { useFormTouched, type CardActions } from './actions'
import { patientCard, type PatientCard, type ProfileForm } from './card'
import { printHref } from './print'
import { isTouched, overlay, rebase, staleOf, touch, touchedBody, UNTOUCHED, type Touched } from '../../../utils/touched'

/* Правила (имя обязательно, дата не в будущем, IDNP из 13 цифр, чужой номер называется вслух) живут на сервере. */
const T = {
  title: 'Date pacient',
  rows: {
    phone: 'Telefon', birth: 'Data nașterii', gender: 'Gen', idnp: 'IDNP', email: 'E-mail',
    address: 'Adresă', insurance: 'Asigurare', doctor: 'Medic curant', since: 'Pacient din',
  },
  noPhone: 'fără telefon',
  smsRow: 'Remindere SMS',
  smsOff: 'Fără remindere SMS',
  smsOn: 'se trimit',
  smsOffTitle: 'Pacientul a renunțat la memento-urile SMS (Legea 195: dreptul la opoziție)',
  mktRow: 'Acord marketing',
  mktTitle: 'Răspunsul pacientului la acordul opțional de marketing de pe foaia Legea 195',
  mktNone: 'nu s-a întrebat',
  mktAsk: 'Răspuns pe foaia de hârtie:',
  mktDa: 'DA', mktNu: 'NU',
  mktEcran: 'semnat pe ecran {at}',
  mktManual: 'marcat manual {at} (foaie pe hârtie)',
  edit: 'Editează profilul',
  ph: {
    name: 'Nume', phone: 'Telefon', idnp: 'IDNP (opțional)', email: 'E-mail', address: 'Adresă',
    insurance: 'Asigurare (ex. CNAM activă)', file_no: 'Nr. dosar', notes: 'Notițe interne',
  },
  genderNone: 'Gen —', doctorNone: 'Medic curant —',
  langTitle: 'Limba documentelor tipărite',
  langRo: 'Documente în română', langRu: 'Документы по-русски',
  save: 'Salvează profilul',
  archive: 'Arhivează pacientul', unarchive: 'Scoate din arhivă',
  export: 'Descarcă datele pacientului',
  exportTitle: 'Copie completă a datelor — pentru cererea pacientului (Legea 195)',
  acord: 'Informare / acord — tipărire',
  acordTitle: 'Formular de informare cu datele pacientului, pentru semnare (Legea 195)',
  eraseTitle: 'Ștergerea datelor (Legea 195)',
  eraseDelete: 'Pacientul nu are înregistrări medicale — fișa va fi ',
  eraseDeleteB: 'ștearsă definitiv',
  eraseDeleteTail: ', împreună cu programările.',
  eraseAnon: 'Pacientul are înregistrări medicale, pe care clinica e obligată să le păstreze. Se șterg ',
  eraseAnonB: 'datele de identitate',
  eraseAnonTail: ' (nume, telefon, IDNP, adresă…); tratamentul rămâne sub numărul fișei.',
  irreversible: ' Acțiunea este ',
  irreversibleB: 'ireversibilă',
  eraseConfirmDelete: 'Fișa „{name}" se șterge definitiv, împreună cu programările. Acțiunea este ireversibilă.',
  eraseConfirmAnon: 'Datele de identitate ale pacientului „{name}" se șterg; tratamentul rămâne sub numărul fișei. Acțiunea este ireversibilă.',
  erasePh: 'scrieți STERG',
  eraseBtnDelete: 'Șterge definitiv', eraseBtnAnon: 'Șterge datele personale',
} as const

function formOf(card: PatientCard): ProfileForm {
  const p = card.profile
  return {
    name: p.name, phone: p.phone, birth_date: p.birth_date, gender: p.gender, idnp: p.idnp,
    email: p.email, address: p.address, insurance: p.insurance, primary_doctor: p.primary_doctor,
    file_no: p.file_no, notes: p.notes, lang: p.lang,
  }
}

interface Props {
  card: PatientCard
  a: CardActions
  /** Форма раскрыта извне: отказ сервера с полем, «Notiță» из быстрых действий,
   *  «Editează» предпросмотра списка (`?edit=1`). */
  editOpen: boolean
  onEditOpen: (open: boolean) => void
  /** Курсор в заметки — только по просьбе «Notiță» и один раз: невидимое поле ниже края забирало бы клавиши. */
  noteFocus: boolean
  onNoteFocused: () => void
  /** Ушли из фиши после полного удаления (адрес — от сервера). */
  navigate: (url: string) => void
  onFail: (e: unknown) => void
}

interface Draft {
  pid: number
  t: Touched
  /** `null` — галочку не трогали: она следует за телефоном записи */
  noPhone: boolean | null
}

const blank = (pid: number): Draft => ({ pid, t: UNTOUCHED, noPhone: null })

export function ProfileCard({ card, a, editOpen, onEditOpen, noteFocus, onNoteFocused, navigate, onFail }: Props) {
  const goTo = useAppNavigate(navigate)
  const p = card.profile
  /* Черновик — только тронутые поля и только этого пациента: действие соседней карточки приносит свежую
     фишу, а набранное остаётся. Снимает его удачная запись самого профиля. */
  const [draft, setDraft] = useState<Draft>(() => blank(card.id))
  const cur = draft.pid === card.id ? draft : blank(card.id)
  const saved = formOf(card)
  const form = overlay(saved, cur.t)
  const noPhone = cur.noPhone ?? !p.phone
  /* тронута — только раскрытая форма: свёрнутая значит «не правлю» */
  useFormTouched(a, 'profile', editOpen && (noPhone !== !p.phone || isTouched(cur.t, saved)))
  const [invalid, setInvalid] = useState('')
  const [confirm, setConfirm] = useState('')
  const [erasing, setErasing] = useState(false)
  const notesRef = useRef<HTMLTextAreaElement>(null)
  const cardRef = useRef<HTMLDivElement>(null)
  /* низ карточки в окне ДО схлопывания формы — якорь удачи (эффект ниже) */
  const keepBottom = useRef<number | null>(null)
  const set = (patch: Partial<ProfileForm>, over: Partial<Draft> = {}) => setDraft((d) => {
    const b = d.pid === card.id ? d : blank(card.id)
    const t = (Object.keys(patch) as (keyof ProfileForm)[]).reduce((x, k) => touch(x, k, patch[k] ?? '', saved[k]), b.t)
    return { ...b, ...over, t }
  })
  const setNoPhone = (on: boolean) => set(on ? { phone: '' } : {}, { noPhone: on })

  useEffect(() => {
    if (!noteFocus) return
    notesRef.current?.focus({ preventScroll: true })
    onNoteFocused()
  }, [noteFocus, onNoteFocused])

  /* Удача схлопывает форму — низ карточки остаётся на месте, как у якоря прокрутки браузера. Только на удаче:
     закрытие кнопкой «Editează» не компенсируется — человек смотрит на неё. */
  useLayoutEffect(() => {
    if (editOpen || keepBottom.current === null) return
    const was = keepBottom.current
    keepBottom.current = null
    const el = cardRef.current
    if (!el) return
    const dy = el.getBoundingClientRect().bottom - was
    if (Math.abs(dy) > 1) window.scrollBy({ top: dy, behavior: 'auto' })
  }, [editOpen])

  async function onSubmit(e: FormEvent) {
    e.preventDefault()
    setInvalid('')
    const err = await a.act(() => patientCard.saveProfile(a.pid, a.views, touchedBody(cur.t)))
    const now = staleOf(err)
    if (now) setDraft({ ...cur, t: rebase(cur.t, now) })
    else if (err?.field) setInvalid(err.field)
    else if (!err) {
      /* снимок до схлопывания: свежая фиша и скрытая форма рисуются одним
         кадром, эффект сверит с ним положение после */
      keepBottom.current = cardRef.current?.getBoundingClientRect().bottom ?? null
      setDraft(blank(card.id))
      onEditOpen(false)
    }
  }

  async function onErase(e: FormEvent) {
    e.preventDefault()
    const del = card.erasure === 'delete'
    const text = (del ? T.eraseConfirmDelete : T.eraseConfirmAnon).replace('{name}', card.name)
    if (!await ask({ title: T.eraseTitle, text, ok: del ? T.eraseBtnDelete : T.eraseBtnAnon, danger: true })) return
    setErasing(true)
    try {
      const r = await patientCard.erase(a.pid, a.views, confirm)
      if ('url' in r.data) {
        goTo(r.data.url)          // фиши больше нет — в список, переходом
        return
      }
      /* обезличено: фиша осталась — показываем её через тот же путь, что и
         любое действие (свежая фиша + плашка) */
      setDraft(blank(card.id))
      await a.act(() => Promise.resolve({ ...r, data: r.data as PatientCard }))
    } catch (err) {
      onFail(err)
    } finally {
      setErasing(false)
    }
  }

  const row = (label: string, val: string, icon: IconName) => (
    <div className="frow">
      <span>{label}</span>
      <span className="v">{val || '—'}</span>
      <span className="ic"><Icon name={icon} /></span>
    </div>
  )

  return (
    <div ref={cardRef} className="fcard">
      <h3>{T.title}</h3>
      {p.phone ? row(T.rows.phone, p.phone, 'phone') : (
        <div className="frow">
          <span>{T.rows.phone}</span>
          <span className="v notel">{T.noPhone}</span>
          <span className="ic"><Icon name="phone-off" /></span>
        </div>
      )}
      {/* отказ от SMS — одним полем своим маршрутом (как врач): «puteți renunța
          oricând, la recepție» обещает лист на стойке, и галочка — то самое место */}
      <div className="frow dp-smsoff">
        <span>{T.smsRow}</span>
        <label className={`v${p.sms_off ? ' notel' : ''}`} title={T.smsOffTitle}>
          <input type="checkbox" checked={p.sms_off} disabled={a.busy}
            onChange={(e) => { void a.act(() => patientCard.smsOff(a.pid, a.views, e.target.checked)) }} />
          {' '}{p.sms_off ? T.smsOff : T.smsOn}
        </label>
        <span className="ic"><Icon name={p.sms_off ? 'phone-off' : 'chat'} /></span>
      </div>
      {/* согласие на маркетинг: DA/NU ставит подпись листа 195 на экране;
          по бумажному листу — регистратура, тем же полем (отзыв — «NU») */}
      <div className="frow dp-smsoff dp-mkt">
        <span>{T.mktRow}</span>
        {p.mkt.ok === null ? (
          <span className="v" title={T.mktTitle}>
            <span className="dp-muted">{T.mktNone}</span>{' · '}{T.mktAsk}{' '}
            <button type="button" className="dp-link" disabled={a.busy}
              onClick={() => { void a.act(() => patientCard.mkt(a.pid, a.views, true)) }}>{T.mktDa}</button>
            {' / '}
            <button type="button" className="dp-link" disabled={a.busy}
              onClick={() => { void a.act(() => patientCard.mkt(a.pid, a.views, false)) }}>{T.mktNu}</button>
          </span>
        ) : (
          <label className={`v${p.mkt.ok ? '' : ' notel'}`} title={T.mktTitle}>
            <input type="checkbox" checked={p.mkt.ok} disabled={a.busy}
              onChange={(e) => { void a.act(() => patientCard.mkt(a.pid, a.views, e.target.checked)) }} />
            {' '}<b>{p.mkt.ok ? T.mktDa : T.mktNu}</b>
            {p.mkt.at && <small className="dp-muted"> · {(p.mkt.src === 'ecran' ? T.mktEcran : T.mktManual)
              .replace('{at}', p.mkt.at)}</small>}
          </label>
        )}
        <span className="ic"><Icon name={p.mkt.ok === null ? 'clipboard' : p.mkt.ok ? 'chat' : 'phone-off'} /></span>
      </div>
      {row(T.rows.birth, p.birth, 'cal')}
      {row(T.rows.gender, p.gender_label, 'pat')}
      {row(T.rows.idnp, p.idnp, 'id')}
      {row(T.rows.email, p.email, 'mail')}
      {row(T.rows.address, p.address, 'pin')}
      {row(T.rows.insurance, p.insurance, 'shield')}
      {row(T.rows.doctor, p.primary_doctor, 'med')}
      {row(T.rows.since, p.created, 'cal')}
      {p.notes && <div className="dp-notes"><Icon name="note" /> {p.notes}</div>}
      <button type="button" className="dp-pc-btn dp-pc-edit" onClick={() => onEditOpen(!editOpen)}>
        <Icon name="pen" /> {T.edit}
      </button>
      <form className="fform dp-pedit" onSubmit={onSubmit} style={{ display: editOpen ? 'flex' : 'none' }}>
        <input value={form.name} onChange={(e) => set({ name: e.target.value })} placeholder={T.ph.name}
               aria-label={T.ph.name} required aria-invalid={invalid === 'name' || undefined} />
        <input value={form.phone} onChange={(e) => set({ phone: e.target.value })} placeholder={T.ph.phone}
               aria-label={T.ph.phone} disabled={noPhone} />
        <label className="nophone">
          <input type="checkbox" checked={noPhone} onChange={(e) => setNoPhone(e.target.checked)} />
          {' '}{T.noPhone}
        </label>
        <div className="r2">
          <input type="date" value={form.birth_date} onChange={(e) => set({ birth_date: e.target.value })}
                 aria-label={T.rows.birth} aria-invalid={invalid === 'birth_date' || undefined} />
          <select value={form.gender} onChange={(e) => set({ gender: e.target.value })} aria-label={T.rows.gender}>
            <option value="">{T.genderNone}</option>
            <option value="m">M</option>
            <option value="f">F</option>
          </select>
        </div>
        <input value={form.idnp} onChange={(e) => set({ idnp: e.target.value })} placeholder={T.ph.idnp}
               aria-label={T.ph.idnp} maxLength={13} inputMode="numeric" aria-invalid={invalid === 'idnp' || undefined} />
        <input value={form.email} onChange={(e) => set({ email: e.target.value })} placeholder={T.ph.email} aria-label={T.ph.email} />
        <input value={form.address} onChange={(e) => set({ address: e.target.value })} placeholder={T.ph.address} aria-label={T.ph.address} />
        <input value={form.insurance} onChange={(e) => set({ insurance: e.target.value })} placeholder={T.ph.insurance} aria-label={T.ph.insurance} />
        <div className="r2">
          <select value={form.primary_doctor} onChange={(e) => set({ primary_doctor: e.target.value })} aria-label={T.rows.doctor}>
            <option value="">{T.doctorNone}</option>
            {card.options.doctors.map((n) => <option key={n} value={n}>{n}</option>)}
          </select>
          <input value={form.file_no} onChange={(e) => set({ file_no: e.target.value })} placeholder={T.ph.file_no} aria-label={T.ph.file_no} />
        </div>
        <select value={form.lang === 'ru' ? 'ru' : 'ro'} onChange={(e) => set({ lang: e.target.value })} title={T.langTitle} aria-label={T.langTitle}>
          <option value="ro">{T.langRo}</option>
          <option value="ru">{T.langRu}</option>
        </select>
        <textarea ref={notesRef} value={form.notes} onChange={(e) => set({ notes: e.target.value })} rows={2}
                  placeholder={T.ph.notes} aria-label={T.ph.notes} />
        <button disabled={a.busy}><Icon name="save" /> {T.save}</button>
      </form>
      <button type="button" className="dp-pc-btn dp-pc-sec" disabled={a.busy}
              onClick={() => { void a.act(() => patientCard.archive(a.pid, a.views, !card.archived)) }}>
        <Icon name={card.archived ? 'undo' : 'box'} /> {card.archived ? T.unarchive : T.archive}
      </button>
      <AppLink className="dp-pc-btn dp-pc-sec" href={`/admin/patient/${card.id}/export`} title={T.exportTitle}>
        <Icon name="download" /> {T.export}
      </AppLink>
      <AppLink className="dp-pc-btn dp-pc-sec" href={printHref(card.id, 'acord', a.back)} title={T.acordTitle}>
        <Icon name="clipboard" /> {T.acord}
      </AppLink>
      <details className="dp-erase">
        <summary>{T.eraseTitle}</summary>
        <div className="dp-erase-box">
          <p>
            {card.erasure === 'delete'
              ? <>{T.eraseDelete}<b>{T.eraseDeleteB}</b>{T.eraseDeleteTail}</>
              : <>{T.eraseAnon}<b>{T.eraseAnonB}</b>{T.eraseAnonTail}</>}
            {T.irreversible}<b>{T.irreversibleB}</b>.
          </p>
          <form onSubmit={onErase}>
            <input value={confirm} onChange={(e) => setConfirm(e.target.value)} placeholder={T.erasePh}
                   aria-label={T.erasePh} required autoComplete="off" />
            <button disabled={erasing}>{card.erasure === 'delete' ? T.eraseBtnDelete : T.eraseBtnAnon}</button>
          </form>
        </div>
      </details>
    </div>
  )
}
