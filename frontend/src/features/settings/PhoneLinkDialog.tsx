import { useEffect, useRef, useState } from 'react'
import { showDialog, useDialogLeave } from '../../components/dialog'
import { Icon } from '../../components/Icon'
import { Notice } from '../../components/Notice'
import { asApiError, type ApiResult } from '../../services/api'
import type { ApiError } from '../../types/api'
import { phonesApi, type PhonesData, type PhoneWindow } from './phones'

const T = {
  title: 'Adaugă un telefon',
  whose: 'Al cui este telefonul?',
  only: 'Pe acest telefon se pot doar rezerva ore. Contul clinicii, plățile și numele pacienților nu apar pe el.',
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
const BIG = { fontWeight: 700, letterSpacing: '.12em', fontVariantNumeric: 'tabular-nums', textAlign: 'center', margin: 0 } as const

interface Props {
  data: PhonesData
  /** Ответ, после которого список другой: телефон подключён или отказ записан. */
  onDone: (r: ApiResult<PhonesData>) => void
  onClose: () => void
  /** Вход истёк — экран уводит на вход; `true` — ушёл. */
  onSignedOut: (e: ApiError) => boolean
}

/** Окно подключения: чей телефон, код, сравнение цифр. Шаги ведёт программа, окно их только показывает. */
export function PhoneLinkDialog({ data, onDone, onClose, onSignedOut }: Props) {
  const ref = useRef<HTMLDialogElement>(null)
  const { leave } = useDialogLeave(ref, onClose)
  const [uid, setUid] = useState(data.people[0]?.id ?? '')
  const [win, setWin] = useState<PhoneWindow | null>(null)
  const [err, setErr] = useState('')
  const [busy, setBusy] = useState(false)
  const box = useRef<HTMLDivElement>(null)
  useEffect(() => { showDialog(ref.current) }, [])
  const who = data.people.find((p) => p.id === uid)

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
      setWin((await phonesApi.start(uid)).data.window)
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
    <dialog ref={ref} className="rg-dlg" onCancel={(e) => { e.preventDefault(); shut() }} aria-label={T.title}>
      <div className="dlg-head"><span><Icon name="phone" /> {T.title}</span>
        <button type="button" className="rg-x" onClick={shut} aria-label={T.close}><Icon name="close" /></button></div>
      <div className="rg-dlg-b" ref={box} tabIndex={-1} style={{ outline: 'none' }}>
        {!win && (
          <>
            <label className="rg-f"><span className="rg-fl">{T.whose}</span>
              <select className="dp-fld" value={uid} disabled={busy} onChange={(e) => setUid(e.target.value)}>
                {data.people.map((p) => (
                  <option key={p.id} value={p.id}>{p.name === p.role_label ? p.name : `${p.name} · ${p.role_label}`}</option>
                ))}
              </select>
            </label>
            {who && !who.open && <p className="hint dp-m0">{data.staff_note}</p>}
            {who?.open && who.role !== 'director' && <p className="hint dp-m0">{T.only}</p>}
          </>
        )}
        {win?.state === 'code' && (
          <>
            <p className="dp-m0">{T.scan}</p>
            <img src={win.qr} alt={T.qr} width={216} height={216} style={{ alignSelf: 'center' }} />
            <p style={{ ...BIG, fontSize: 28 }} data-k="code">{win.code.slice(0, 4)} {win.code.slice(4)}</p>
            <p className="hint dp-m0" style={{ textAlign: 'center' }}>{T.left.replace('{n}', String(Math.max(1, Math.ceil(win.left / 60))))}</p>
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
            {win.role !== 'director' && <p className="hint dp-m0">{T.only}</p>}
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
            {!win && <button type="button" className="dp-btn pri" disabled={busy || !who?.open} onClick={() => { void start() }}><Icon name="qr" /> {T.title}</button>}
            {win && !live && <button type="button" className="dp-btn pri" disabled={busy} onClick={() => { void start() }}><Icon name="refresh" /> {T.again}</button>}
          </>
        )}
      </div>
    </dialog>
  )
}
