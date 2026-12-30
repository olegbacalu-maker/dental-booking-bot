import { useEffect, useRef, useState } from 'react'
import { showDialog, useDialogLeave } from '../../components/dialog'
import { Icon } from '../../components/Icon'
import { Notice } from '../../components/Notice'
import { asApiError, type ApiResult } from '../../services/api'
import type { ApiError } from '../../types/api'
import { hasPhone, isOff, phonesApi, type PhonePerson, type PhonesData, type PhoneWindow } from './phones'

const T = {
  title: 'Leagă un telefon',
  whose: 'Al cui este telefonul?',
  sees: 'Ce va vedea {n}',
  before: 'Înainte de a lega telefonul',
  has: 'are deja un telefon',
  last: 'ocupă ultimul loc din {max}',
  full: 'Locurile sunt ocupate: opriți întâi accesul cuiva.',
  many: 'Această persoană are deja trei telefoane. Opriți întâi unul.',
  show: 'Arată codul QR',
  noCamera: 'Fără cameră: deschideți zi.dentpilot.md pe telefon și scrieți codul.',
  scan: 'Scanați codul QR cu telefonul sau scrieți codul pe telefon. Codul este pentru un singur telefon.',
  left: 'valabil încă {n} min',
  ios: 'Pe iPhone: puneți întâi DentPilot pe ecranul principal, deschideți-l de acolo și scrieți codul în aplicație.',
  android: 'Deocamdată se pot lega doar telefoane Android.',
  expired: 'Codul a expirat.',
  again: 'Cod nou',
  same: 'Priviți ecranul telefonului pe care îl țineți în mână. Apar aceleași cifre?',
  phone: 'Telefonul',
  owner: 'Al cui este',
  works: 'Va lucra ca',
  careful: 'Confirmați numai dacă ați comparat cifrele chiar pe acest telefon, nu dintr-o poză sau la telefon.',
  no: 'Refuză',
  yes: 'Da, sunt aceleași',
  cancel: 'Renunță',
  close: 'Închide',
  qr: 'Cod QR',
  offline: 'Programul nu răspunde. Reîncercați.',
} as const

const EVERY_MS = 1000
const PER_PERSON = 3
const BIG = { fontWeight: 700, letterSpacing: '.12em', fontVariantNumeric: 'tabular-nums', textAlign: 'center', margin: 0 } as const

const GRID = { display: 'grid', gridTemplateColumns: 'repeat(auto-fit, minmax(240px, 1fr))', gap: 10 } as const
const CARD = { display: 'flex', alignItems: 'center', gap: 10, padding: '10px 12px', border: '1px solid', borderRadius: 'var(--r-ctl)', cursor: 'pointer' } as const
const LIST = { listStyle: 'none', margin: 0, padding: 0 } as const
const LINE = { display: 'flex', alignItems: 'center', gap: 8, padding: '3px 0' } as const

interface Props {
  data: PhonesData
  /** Ответ, после которого список другой: телефон подключён или отказ записан. */
  onDone: (r: ApiResult<PhonesData>) => void
  onClose: () => void
  /** Вход истёк — экран уводит на вход; `true` — ушёл. */
  onSignedOut: (e: ApiError) => boolean
}

/** Что мешает подключить телефон этому человеку; пусто — ничего. */
function blocked(p: PhonePerson, d: PhonesData): string {
  if (!p.gata) return p.why
  if (p.phones.filter((t) => !isOff(t)).length >= PER_PERSON) return T.many
  return !hasPhone(p) && d.n >= d.max ? T.full : ''
}

/** Окно подключения: чей телефон, код, сравнение цифр. Шаги ведёт программа, окно их только показывает. */
export function PhoneLinkDialog({ data, onDone, onClose, onSignedOut }: Props) {
  const ref = useRef<HTMLDialogElement>(null)
  const { leave } = useDialogLeave(ref, onClose)
  const [uid, setUid] = useState(data.people.find((p) => !blocked(p, data))?.uid ?? '')
  const [checked, setChecked] = useState<number[]>([])
  const [win, setWin] = useState<PhoneWindow | null>(null)
  const [err, setErr] = useState('')
  const [busy, setBusy] = useState(false)
  const box = useRef<HTMLDivElement>(null)
  useEffect(() => { showDialog(ref.current) }, [])
  const who = data.people.find((p) => p.uid === uid)
  const agreed = who !== undefined && who.ack.every((_, i) => checked.includes(i))

  const id = win?.id
  const live = win?.state === 'code' || win?.state === 'compare'
  /* пока решение едет на сервер, не спрашивать: окна там уже нет, и ответ читался бы как «код истёк» */
  useEffect(() => {
    if (!id || !live || busy) return
    const ctl = new AbortController()
    let timer = 0
    const next = () => { timer = window.setTimeout(look, EVERY_MS) }
    function look() {
      phonesApi.window(ctl.signal).then((r) => {
        if (ctl.signal.aborted) return
        if (r.data.window?.id === id) setWin(r.data.window)
        else setWin((w) => w && { ...w, state: 'expired', cod: '', code: '', qr: '' })
        next()
      }, (e: unknown) => {
        if (ctl.signal.aborted || onSignedOut(asApiError(e))) return
        next()
      })
    }
    next()
    return () => {
      ctl.abort()
      window.clearTimeout(timer)
    }
  }, [id, live, busy, onSignedOut])

  const state = win?.state
  /* фокус на тексте, не на «Da»: Enter по привычке цифр не сравнивает */
  useEffect(() => { if (state === 'compare') box.current?.focus() }, [state])

  async function start() {
    setBusy(true)
    setErr('')
    try {
      setWin((await phonesApi.start(uid, data.ack)).data.window)
    } catch (e) {
      const bad = asApiError(e)
      if (!onSignedOut(bad)) setErr(bad.text || T.offline)
    } finally {
      setBusy(false)
    }
  }

  async function end(yes: boolean) {
    if (!win) return
    setBusy(true)
    setErr('')
    try {
      onDone(await phonesApi.end(win.id, yes))
      leave()
    } catch (e) {
      const bad = asApiError(e)
      if (!onSignedOut(bad)) setErr(bad.text || T.offline)
    } finally {
      setBusy(false)
    }
  }

  /** Закрыли крестиком или Esc: код сгорает сразу, а не через срок. */
  function shut() {
    if (win && live) phonesApi.end(win.id, false).catch(() => { /* программа сожжёт код сама: окно её больше не спрашивает */ })
    leave()
  }

  const row = (name: string, value: string) => (
    <div style={{ display: 'flex', gap: 10 }}><span className="rg-fl" style={{ flex: '0 0 110px' }}>{name}</span><b>{value}</b></div>
  )

  return (
    <dialog ref={ref} className={win ? 'rg-dlg' : 'rg-dlg wide'} onCancel={(e) => { e.preventDefault(); shut() }} aria-label={T.title}>
      <div className="dlg-head"><span><Icon name="phone" /> {T.title}</span>
        <button type="button" className="rg-x" onClick={shut} aria-label={T.close}><Icon name="close" /></button></div>
      <div className="rg-dlg-b" ref={box} tabIndex={-1} style={{ outline: 'none' }}>
        {!win && (
          <>
            <b id="dp-phone-whose">{T.whose}</b>
            <div role="radiogroup" aria-labelledby="dp-phone-whose" style={GRID}>
              {data.people.map((p) => {
                const no = blocked(p, data)
                const place = hasPhone(p) ? T.has : data.n === data.max - 1 ? T.last.replace('{max}', String(data.max)) : p.sees
                return (
                  <label key={p.uid} style={{ ...CARD, borderColor: p.uid === uid ? 'var(--teal)' : 'var(--line)', opacity: no ? 0.7 : 1 }}>
                    <input type="radio" name="dp-phone-who" value={p.uid} aria-label={p.name} checked={p.uid === uid} disabled={busy || no !== ''}
                      onChange={() => { setUid(p.uid); setChecked([]) }} />
                    <span><b>{p.name}</b><br /><small className="dp-muted">{p.role_label.toLowerCase()} · {no || place}</small></span>
                  </label>
                )
              })}
            </div>
            {who && (
              <>
                <b>{T.sees.replace('{n}', who.name)}</b>
                <div style={GRID}>
                  <ul style={LIST}>{who.vede.map((t) => <li key={t} style={LINE}><Icon name="check" /> {t}</li>)}</ul>
                  <ul style={LIST} className="dp-muted">{who.nu_vede.map((t) => <li key={t} style={LINE}><Icon name="close" /> {t}</li>)}</ul>
                </div>
                <b>{T.before}</b>
                <div>
                  {who.ack.map((t, i) => (
                    <label key={t} className="dp-check" style={{ padding: '4px 0', fontSize: 'var(--fs-body)' }}>
                      <input type="checkbox" checked={checked.includes(i)} disabled={busy}
                        onChange={(e) => setChecked((c) => (e.target.checked ? [...c, i] : c.filter((x) => x !== i)))} /> {t}
                    </label>
                  ))}
                </div>
              </>
            )}
          </>
        )}
        {win?.state === 'code' && (
          <>
            <p className="dp-m0">{T.scan}</p>
            <img src={win.qr} alt={T.qr} width={216} height={216} style={{ alignSelf: 'center' }} />
            <p style={{ ...BIG, fontSize: 28 }} data-k="code">{win.code.slice(0, 4)} {win.code.slice(4)}</p>
            <p className="hint dp-m0" style={{ textAlign: 'center' }}>{T.left.replace('{n}', String(Math.max(1, Math.ceil(win.left / 60))))}</p>
            <p className="hint dp-m0">{T.noCamera}</p>
            <p className="hint dp-m0">{win.ios ? T.ios : T.android}</p>
          </>
        )}
        {win?.state === 'compare' && (
          <>
            <p className="dp-m0">{T.same}</p>
            <p style={{ ...BIG, fontSize: 40 }} data-k="cod">{win.cod.slice(0, 3)} {win.cod.slice(3)}</p>
            <div>
              {row(T.phone, win.label)}
              {row(T.owner, win.name)}
              {win.role_label !== win.name && row(T.works, win.role_label)}
            </div>
            <div className="banner warn">{T.careful}</div>
          </>
        )}
        {win?.state === 'expired' && <p className="dp-m0" role="status">{T.expired}</p>}
        <Notice n={win?.notice} />
        {err && <div className="banner err" role="alert">{err}</div>}
      </div>
      <div className="rg-dlg-f">
        {win?.state === 'compare' ? (
          <>
            <button type="button" className="dp-btn" disabled={busy} onClick={() => { void end(false) }}>{T.no}</button>
            <button type="button" className="dp-btn pri" disabled={busy} onClick={() => { void end(true) }}><Icon name="check" /> {T.yes}</button>
          </>
        ) : (
          <>
            <button type="button" className="dp-btn" onClick={shut}>{T.cancel}</button>
            {!win && <button type="button" className="dp-btn pri" disabled={busy || !agreed} onClick={() => { void start() }}><Icon name="qr" /> {T.show}</button>}
            {win && !live && <button type="button" className="dp-btn pri" disabled={busy} onClick={() => { void start() }}><Icon name="refresh" /> {T.again}</button>}
          </>
        )}
      </div>
    </dialog>
  )
}
