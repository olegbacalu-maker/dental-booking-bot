import { useCallback, useState, type FormEvent } from 'react'
import { Icon } from '../../components/Icon'
import { Toast, type ToastState } from '../../components/Toast'
import { useAskOnLeave } from '../../hooks/useAskOnLeave'
import { defaultNavigate } from '../../hooks/useLoad'
import { useRouteLoad, type RouteLoad } from '../../hooks/useRouteLoad'
import { asApiError } from '../../services/api'
import { isTouched, touched } from '../../utils/touched'
import { clinicSettings, type ClinicForm, type ClinicSave, type ClinicSettings } from './clinicSettings'

/* Подписи ЭТОГО экрана — здесь; коды и тексты ответов, названия статусов — с сервера в конверте,
   клиент их не переводит и не дублирует. */
const T = {
  title: 'Clinica',
  name: 'Nume',
  phone: 'Telefon',
  addrRo: 'Adresa (RO)',
  addrRu: 'Adresa (RU)',
  legal: 'Denumirea juridică',
  legalPh: 'ex. Dent Art SRL',
  idno: 'IDNO',
  idnoPh: '13 cifre',
  save: 'Salvează',
  /* Где что печатается — по коду: имя — сайдбар и все бумаги; телефон
     и адрес — 043/e, оба acord и печать пародонтограммы. */
  hint:
    'Numele apare în bara laterală și pe documentele tipărite. ' +
    'Telefonul și adresa — pe documentele pentru pacient (043/e, acorduri, parodontogramă). ' +
    'Denumirea juridică și IDNO — doar pe documentele semnate de pacient (acord, 043/e); ' +
    'necompletate — rămân un spațiu galben, de completat cu ștampila.',
  /* Единственный текст, которого сервер дать не может: его самого не было. */
  offline: 'Programul nu răspunde. Reîncercați.',
  unsaved: 'Datele clinicii au modificări nesalvate.',
  retry: 'Reîncearcă',
} as const

const EMPTY: ClinicForm = { name: '', phone: '', address: { ro: '', ru: '' }, legal_name: '', idno: '' }

function toForm(d: ClinicSettings): ClinicForm {
  return {
    name: d.name, phone: d.phone, address: { ro: d.address.ro, ru: d.address.ru },
    legal_name: d.legal_name, idno: d.idno,
  }
}

function saveBody(base: ClinicForm, form: ClinicForm): ClinicSave {
  const { address: a0, ...rest0 } = base
  const { address: a1, ...rest1 } = form
  const t = touched(rest0, rest1)
  const a = touched(a0, a1)
  return isTouched(a) ? { ...t.now, address: a.now, was: { ...t.was, address: a.was } } : { ...t.now, was: t.was }
}

interface Props {
  /** Куда уходить при 401. Подменяется в тестах: jsdom не умеет переходов. */
  navigate?: (url: string) => void
}

/** Данные экрана грузит роутер, App.tsx › LOADS. */
export const loadClinicSettings: RouteLoad<ClinicSettings> = (signal) => clinicSettings.load(signal)

export function ClinicSettingsScreen({ navigate = defaultNavigate }: Props) {
  const { state: load, retry, replace, leaveIfSignedOut } = useRouteLoad<ClinicSettings>(navigate)
  /* Правка поверх данных загрузчика: `null` — полей не трогали, и форма
     показывает то, что пришло (или что вернуло сохранение). */
  const [draft, setDraft] = useState<{ base: ClinicForm; form: ClinicForm } | null>(null)
  const [saving, setSaving] = useState(false)
  const [invalid, setInvalid] = useState<string | undefined>(undefined)
  const [toast, setToast] = useState<ToastState | null>(null)

  const closeToast = useCallback(() => setToast(null), [])

  const data = load.status === 'ready' ? load.data : null
  const base = draft?.base ?? (data ? toForm(data) : EMPTY)
  const form = draft?.form ?? base
  useAskOnLeave(isTouched(touched(base, form)) ? T.unsaved : null)

  async function onSubmit(e: FormEvent) {
    e.preventDefault()
    setSaving(true)
    setInvalid(undefined)
    try {
      const r = await clinicSettings.save(saveBody(base, form))
      replace(r.data)
      setDraft(null)
      setToast({ tone: r.tone, text: r.text })
    } catch (e) {
      const err = asApiError(e)
      if (leaveIfSignedOut(err)) return
      if (err.failure.kind === 'validation') setInvalid(err.field)
      setToast({ tone: 'err', text: err.text || T.offline })
    } finally {
      setSaving(false)
    }
  }

  if (load.status === 'leaving') return null

  if (load.status === 'failed') {
    const { error } = load
    return (
      <section className="dp-react-root">
        <h2><Icon name="clinic" /> {T.title}</h2>
        <div className="banner err" role="alert">{error.text || T.offline}</div>
        <p className="dp-actions">
          {error.failure.kind !== 'forbidden' && (
            <button type="button" className="savebtn" onClick={retry}>
              <Icon name="refresh" /> {T.retry}
            </button>
          )}
        </p>
      </section>
    )
  }

  const busy = data === null || saving
  const set = (patch: Partial<ClinicForm>) => setDraft({ base, form: { ...form, ...patch } })

  return (
    <section className="dp-react-root" aria-busy={data === null}>
      <h2><Icon name="clinic" /> {T.title}</h2>
      {data?.template && <div className="banner warn">{data.hint}</div>}
      <form onSubmit={onSubmit}>
        <table className="set">
          <tbody>
            <Row id="dp-name" label={T.name} value={form.name} max={80} first
              invalid={invalid === 'name'} disabled={busy}
              onChange={(v) => set({ name: v })} />
            <Row id="dp-phone" label={T.phone} value={form.phone} max={30}
              invalid={invalid === 'phone'} disabled={busy}
              onChange={(v) => set({ phone: v })} />
            <Row id="dp-addr-ro" label={T.addrRo} value={form.address.ro} max={120}
              invalid={false} disabled={busy}
              onChange={(v) => set({ address: { ...form.address, ro: v } })} />
            <Row id="dp-addr-ru" label={T.addrRu} value={form.address.ru} max={120}
              invalid={false} disabled={busy}
              onChange={(v) => set({ address: { ...form.address, ru: v } })} />
            <Row id="dp-legal" label={T.legal} value={form.legal_name} max={120}
              invalid={false} disabled={busy} placeholder={T.legalPh}
              onChange={(v) => set({ legal_name: v })} />
            <Row id="dp-idno" label={T.idno} value={form.idno} max={13} numeric
              invalid={invalid === 'idno'} disabled={busy} placeholder={T.idnoPh}
              onChange={(v) => set({ idno: v })} />
          </tbody>
        </table>
        <p className="hint">{T.hint}</p>
        <button className="savebtn" disabled={busy}>
          <Icon name="save" /> {T.save}
        </button>
      </form>
      {toast && <Toast tone={toast.tone} text={toast.text} onClose={closeToast} />}
    </section>
  )
}

interface RowProps {
  id: string
  label: string
  value: string
  /** Тот же потолок, что режет сервер (_val_clinic): ввод дальше не идёт. */
  max: number
  invalid: boolean
  disabled: boolean
  onChange: (value: string) => void
  /** Первый ряд задаёт ширину колонки подписей. */
  first?: boolean
  placeholder?: string
  /** Цифровая клавиатура на планшете (IDNO). */
  numeric?: boolean
}

function Row({ id, label, value, max, invalid, disabled, onChange, first, placeholder, numeric }: RowProps) {
  return (
    <tr>
      <th style={first ? { width: 180 } : undefined}>
        <label htmlFor={id}>{label}</label>
      </th>
      <td>
        <input
          id={id}
          type="text"
          value={value}
          maxLength={max}
          disabled={disabled}
          aria-invalid={invalid || undefined}
          placeholder={placeholder}
          inputMode={numeric ? 'numeric' : undefined}
          onChange={(e) => onChange(e.target.value)}
        />
      </td>
    </tr>
  )
}
