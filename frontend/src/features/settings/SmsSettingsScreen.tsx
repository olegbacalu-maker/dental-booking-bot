import { useCallback, useState, type FormEvent, type ReactNode } from 'react'
import { AppLink } from '../../components/AppLink'
import { ask } from '../../components/confirm'
import { Icon } from '../../components/Icon'
import { LoadFailed } from '../../components/LoadFailed'
import { Toast, type ToastState } from '../../components/Toast'
import { useAskOnLeave } from '../../hooks/useAskOnLeave'
import { defaultNavigate } from '../../hooks/useLoad'
import { useRouteLoad, type RouteLoad } from '../../hooks/useRouteLoad'
import { asApiError, type ApiResult } from '../../services/api'
import { roCount } from '../../utils/plural'
import {
  settings, type SmsData, type SmsLinkForm, type SmsNote, type SmsOrder, type SmsPreview, type SmsSettingsForm,
  type SmsVariant,
} from './settings'

/* Setări › SMS (docs/dentpilot-2/sms.md › «Экраны»): переключатели — любой вошедший, «Comandă» и тест — директор
   (`can_order`). Тексты клиника не правит, сегменты считает сервер; изменение сохраняется сразу. */
const T = {
  placesTitle: 'Locuri eliberate',
  placesHint: 'Cine a fost mutat pe un loc eliberat și ce s-a întâmplat cu fiecare loc — lista este a tuturor tarifelor.',
  placesGo: 'Deschide lista',
  title: 'SMS pentru pacienți',
  sub: 'memento-uri despre vizita programată, trimise în numele clinicii',
  offline: 'Programul nu răspunde. Reîncercați.',
  unsaved: 'Pe pagină sunt date completate, dar netrimise.',
  unavailable: 'Memento-urile SMS sunt disponibile doar în programul activat cu licență.',
  notOffered: 'Modulul SMS nu este disponibil acum pentru clinica dvs.',
  offBasic: 'Modulul SMS este oprit: el face parte din DentPilot Plus și Premium.',
  toPlus: 'Îl porniți plătind varianta Plus sau Premium în Setări › Licența („Plătește acum”) sau scriindu-ne:',
  offManual: 'Modulul SMS este oprit.',
  resume: 'Pentru reluare, contactați-ne:',
  stateTitle: 'Starea pachetului',
  balance: 'SMS rămase',
  from: 'expeditor',
  queued: 'în așteptare',
  today: 'trimise azi',
  delivered: 'livrate azi',
  failed: 'nereușite azi',
  lastAt: 'ultima verificare',
  check: 'Verifică acum',
  eventsTitle: 'Ce memento-uri se trimit',
  dayBefore: 'Cu o zi înainte',
  dayBeforeHint: 'în ultima zi lucrătoare dinaintea vizitei, de la ora',
  sameDay: 'În ziua vizitei',
  sameDayHint: 'cu',
  hours1: 'o oră înainte',
  hoursN: '{n} ore înainte',
  variant: 'textul',
  phoneLine: 'adaugă rândul „Anulare: {phone}" cu telefonul clinicii',
  phoneLineNoPhone: 'rândul cu telefonul clinicii — completați telefonul în Setări › Clinica',
  recallTitle: 'Rechemări',
  recall: 'Buton „SMS” în lista Rechemări',
  recallHint: 'recepția trimite, la apăsare, o singură reamintire a controlului periodic pentru fiecare termen; '
    + 'textul conține doar denumirea și telefonul clinicii',
  recallNoPhone: 'butonul apare după ce completați telefonul clinicii în Setări › Clinica',
  recallAuto: 'Trimite SMS automat când pacientul ajunge în listă',
  recallAutoHint: 'programul trimite singur, între 08:00 și 21:00, cel mult {n} SMS pe zi — cei mai întârziați primii; '
    + 'restul rămân pentru butonul SMS și pentru telefon. La început este oprită: la o clinică cu istoric lung ar pleca zeci de SMS în prima zi.',
  previewRo: 'română',
  previewRu: 'русский',
  segments1: '1 SMS',
  segmentsN: '{n} SMS pe memento',
  /* Честно о числе SMS (w2-look § 1): русский с «Anulare» и «Detaliat» — уже два */
  previewHint: 'Textele sunt stabilite de DentPilot, fără date despre tratament. Standard, Scurt, Oficial și Cald '
    + 'încap într-un SMS în română; în rusă — un SMS fără rândul „Anulare”, 2 SMS cu el. Detaliat și textul cu '
    + 'link — 2 SMS. Câte SMS costă fiecare text scrie deasupra lui. Limba — din fișa pacientului. Text propriu — '
    + 'la cerere, scrieți-ne.',
  variantParts: '{label} ({n} SMS)',
  // страница визита на телефоне пациента — у всех тарифов
  pageTitle: 'Vizita pe telefonul pacientului',
  page: 'Pacientul își vede vizita pe telefon',
  pageHint: 'O pagină cu ziua, ora și telefonul clinicii.',
  way: 'Arată butonul „Cum ajung”',
  wayHint: 'Deschide pe hartă adresa clinicii. Butonul apare când fișa clinicii este publicată în aplicația DentPilot.',
  // ссылка на визит без вопроса (Plus)
  visit: 'Pune în SMS linkul spre pagina vizitei',
  visitHint: 'Pacientul vede ziua, ora și telefonul clinicii. Prin acest link nu poate răspunde.',
  visitOff: 'Porniți întâi „Pacientul își vede vizita pe telefon”.',
  visitLocked: 'cu link — text separat',
  // ответ пациента ссылкой (Premium) — сразу под «Cu o zi înainte»
  link: 'Pacientul răspunde prin link (Vin / Nu pot veni / Întârzii)',
  premium: 'Premium',
  linkHint: 'În memento apare un link scurt. Răspunsul se vede în jurnal și în fereastra vizitei: „Confirmat · pacient”, '
    + '„Nu poate veni · pacient” sau „Întârzie ~20 min”. Programul nu anulează nimic singur — recepția sună pacientul.',
  linkOnly: 'Fără linkul din SMS pacientul nu poate răspunde nici pe pagina vizitei: butoanele apar acolo numai după acest SMS.',
  linkWarn: 'SMS-ul cu link este lung — {n} SMS din pachet pentru fiecare memento (în loc de 1).',
  linkLocked: 'cu link — textul {variant}',
  plusOff: 'Disponibil în Premium',
  plusHint: 'Pacientul confirmă, anunță că nu poate veni sau că întârzie, fără să sune la clinică.',
  notify: 'Anunță pe ecran răspunsurile pacienților',
  notifyHint: 'Plăcuță jos în dreapta, pentru recepție și director (medicul — doar pentru pacienții lui): '
    + '„Vin” dispare singură, „Nu poate veni” și „Întârzie” rămân până le închideți. Răspunsurile din timpul nopții nu '
    + 'apar dimineața ca plăcuțe — sunt în fereastra vizitei.',
  // подарки Premium в «Starea pachetului» (облако: `gifts`, `name_year: free`)
  giftSms: '{n} SMS incluse la prima plată Premium',
  giftSmsDay: 'adăugate pe {day}',
  giftName: 'Numele expeditorului (până la 11 caractere) inclus (Premium anual)',
  giftNameWho: '{name}, fără plata anului numelui',
  senderFree: 'inclus în Premium anual',
  forecastTitle: 'Consum estimat',
  forecast: '~{month} SMS pe lună ({visits} vizite cu telefon în ultimele 30 de zile)',
  forecastLeft: ' · restul ajunge pentru ~{days}',
  // число дней — румынской формой: 1 zi, 2–19 zile, 20 de zile
  days1: '{n} zi',
  daysFew: '{n} zile',
  daysMany: '{n} de zile',
  forecastNone: 'Încă nu sunt vizite pentru estimare.',
  // разбивка по событиям: SMS на визит у каждого напоминания (`forecast.parts`)
  forecastEv: '{event} — {visits} × {n} SMS = {sum}',
  forecastOff: '{event} — oprit',
  forecastLink: 'textul cu link',
  forecastPlaces: 'Estimarea este fără SMS despre locuri eliberate.',
  orderTitle: 'Comandă',
  orderHint: 'Nota de plată o plătiți cu cardul sau prin transfer bancar; după plată SMS-urile se adaugă automat.',
  packBtn: '{units} SMS — {price} MDL',
  packConfirm: 'Comandați {units} SMS pentru {price} MDL? Primiți nota de plată: o plătiți cu cardul, '
    + 'pe pagina de plată, sau prin transfer bancar. Nota vine și pe e-mail.',
  packNone: 'Pachetele nu sunt încă disponibile.',
  // Ожидающая нота: способы оплаты картой — фразой условий § 4.3, той же, что на странице оплаты и
  // в письме (cloud mail.CARD_WAYS / CARD_SAFE; согласие держит cloud/tests/test_sms_cabinet.py)
  note: 'Nota de plată {ref}',
  notePack: 'pachet {units} SMS',
  noteName: 'numele de expeditor, un an',
  noteWaiting: 'în așteptare',
  notePay: 'Plătește cu cardul',
  notePayHint: 'Plata cu cardul se face pe pagina securizată a băncii maib: card Visa sau Mastercard, '
    + 'Google Pay sau Apple Pay. Datele cardului nu ajung la DentPilot.',
  noteTransfer: 'Prin transfer bancar: datele și referința sunt în e-mailul cu nota de plată.',
  noteTransferOr: 'Sau prin transfer bancar: datele și referința sunt în e-mailul cu nota de plată.',
  noteAfterPack: 'După confirmarea plății SMS-urile se adaugă automat.',
  noteAfterName: 'După confirmarea plății anul numelui se înregistrează automat.',
  senderTitle: 'Numele expeditorului',
  senderNone: 'SMS-urile pleacă de la numele „DentPilot" cu denumirea clinicii în text. Puteți cere numele propriu (până la 11 caractere latine).',
  senderRequested: 'cerere trimisă — descărcați cererea completată în contul clinicii (cloud.dentpilot.md/cont), semnați-o și încărcați-o acolo',
  senderSubmitted: 'la operatori: 1–2 zile lucrătoare',
  senderActive: 'activ',
  senderRejected: 'respins',
  senderUntil: 'plătit până la {date}',
  senderOver: 'anul plătit s-a încheiat{date}; acum SMS-urile pleacă de la „{from}”',
  senderPh: 'Numele (ex. ZambetDent)',
  senderBtn: 'Cere numele',
  senderRule: 'Maximum {max} caractere: litere latine, cifre, spațiu, punct sau cratimă.',
  senderBadChar: 'Caracterul „{ch}” nu este permis: doar litere latine fără diacritice, cifre, spațiu, punct sau cratimă.',
  senderNoLetter: 'Numele trebuie să conțină cel puțin o literă.',
  senderNameBtn: 'Comandă numele — {price} MDL / an',
  senderNameConfirm: 'Comandați numele propriu de expeditor pentru un an ({price} MDL)? Primiți nota de plată: '
    + 'o plătiți cu cardul, pe pagina de plată, sau prin transfer bancar. Nota vine și pe e-mail.',
  testTitle: 'SMS de test',
  testHint: 'Pe numărul dvs. mobil, din pachetul clinicii.',
  testPh: 'Telefon mobil',
  testBtn: 'Trimite',
  directorOnly: 'Comanda și testul — doar directorul.',
} as const

/** Откуда пациент открывает страницу визита: единственное место экрана, где это названо. У Basic нет только SMS. */
const PAGE_FROM = {
  sms: 'Se deschide din SMS, din mesajul pentru WhatsApp sau cu codul QR de pe talonul tipărit.',
  basic: 'Se deschide din mesajul pentru WhatsApp sau cu codul QR de pe talonul tipărit.',
} as const

const SENDER: Record<string, string> = {
  requested: T.senderRequested, submitted: T.senderSubmitted, active: T.senderActive, rejected: T.senderRejected,
}

/* Правило имени отправителя — двойник `SENDER_RE` сервера лицензий: поле показывает его до заявки,
   решает по-прежнему сервер. Поле режет лишнее само, поэтому предел назван словами рядом. */
const SENDER_MAX = 11
const SENDER_BAD = /[^A-Za-z0-9 .-]/

function senderProblem(name: string): string {
  const bad = SENDER_BAD.exec(name)
  if (bad) return T.senderBadChar.replace('{ch}', bad[0])
  if (name.trim() && !/[A-Za-z]/.test(name)) return T.senderNoLetter
  return ''
}

/* Модуль выключен в облаке — не ошибка, а состояние с путём назад: Basic ведёт к оплате Plus, тумблер облака —
   к нам; незнакомый код остаётся красной строкой `why` (причины — `sms_loop.WHY`). */
const CALM: Record<string, { head: string; path: string }> = {
  sms_basic: { head: T.offBasic, path: T.toPlus },
  sms_off: { head: T.offManual, path: T.resume },
}

interface Props {
  navigate?: (url: string) => void
}

/** Подпись варианта в списке: дороже одной SMS — числом рядом («Detaliat (2 SMS)»). */
function variantLabel(v: SmsVariant): string {
  return v.parts && v.parts > 1 ? T.variantParts.replace('{label}', v.label).replace('{n}', String(v.parts)) : v.label
}

/** Правка ключа `link`: шлётся целиком — без `page`, `way` и `plus` сервер вернул бы им умолчания. */
function withLink(f: SmsSettingsForm, patch: Partial<SmsLinkForm>): SmsSettingsForm {
  return { ...f, link: { confirm: false, notify: true, page: true, way: false, plus: false, ...f.link, ...patch } }
}

/** Данные экрана грузит роутер, App.tsx › LOADS. */
export const loadSmsSettings: RouteLoad<SmsData> = (signal) => settings.sms(signal)

export function SmsSettingsScreen({ navigate = defaultNavigate }: Props) {
  const { state, retry, replace, leaveIfSignedOut } = useRouteLoad<SmsData>(navigate)
  const [toast, setToast] = useState<ToastState | null>(null)
  const [busy, setBusy] = useState(false)
  const [sender, setSender] = useState('')
  const [phone, setPhone] = useState('')
  const [order, setOrder] = useState<SmsOrder | null>(null)
  const closeToast = useCallback(() => setToast(null), [])
  useAskOnLeave(sender.trim() || phone.trim() ? T.unsaved : null)

  function fail(e: unknown) {
    const err = asApiError(e)
    if (leaveIfSignedOut(err)) return
    setToast({ tone: 'err', text: err.text || T.offline })
  }
  const said = (r: ApiResult<unknown>) => { if (r.text) setToast({ tone: r.tone, text: r.text }) }

  async function run<T>(fn: () => Promise<ApiResult<T>>, after?: (r: ApiResult<T>) => void) {
    setBusy(true)
    try {
      const r = await fn()
      after?.(r)
      said(r)
    } catch (err) {
      fail(err)
    } finally {
      setBusy(false)
    }
  }

  const data: SmsData | null = state.status === 'ready' ? state.data : null

  /* Переключатель сохраняется сразу: ответ — свежие данные с предпросмотрами. */
  function save(patch: (f: SmsSettingsForm) => SmsSettingsForm, accept?: number) {
    if (!data) return
    void run(() => settings.smsSave(patch(data.settings), accept), (r) => replace(r.data))
  }

  /* «Mută automat» включается только через окно «Am citit și accept»: согласие уходит номером
     редакции, сервер без него галочку не примет. Выключить — сразу. */
  async function setAuto(on: boolean) {
    if (!data) return
    if (!on) { save((f) => withLink(f, { offer_auto: false })); return }
    const ed = data.offer_edition ?? 1
    const yes = await ask({
      title: P.accTitle, text: P.accText, items: [...P.accItems], note: data.offer_stats ?? '',
      agree: P.accAgree, foot: P.accFoot.replace('{ed}', String(ed)), ok: P.accOk, wide: true,
    })
    if (yes) save((f) => withLink(f, { offer_auto: true }), ed)
  }

  /* Ответ заказа несёт свежие данные экрана (`screen`): нота уже в счёте сервера. */
  function ordered(r: ApiResult<SmsOrder>) {
    setOrder(r.data)
    if (r.data.screen) replace(r.data.screen)
  }

  async function orderPack(units: number, price: number) {
    const text = T.packConfirm.replace('{units}', String(units)).replace('{price}', String(price))
    if (!await ask({ text, ok: T.orderTitle })) return
    void run(() => settings.smsOrder(units), ordered)
  }

  async function orderName(price: number) {
    if (!await ask({ text: T.senderNameConfirm.replace('{price}', String(price)), ok: T.orderTitle })) return
    void run(() => settings.smsOrderName(), ordered)
  }

  function requestSender(e: FormEvent) {
    e.preventDefault()
    if (!sender.trim() || senderProblem(sender)) return
    void run(() => settings.smsSender(sender), (r) => { replace(r.data); setSender('') })
  }

  function sendTest(e: FormEvent) {
    e.preventDefault()
    void run(() => settings.smsTest(phone), () => setPhone(''))
  }

  if (state.status === 'leaving') return null
  if (state.status === 'failed') {
    return (
      <section className="dp-react-root">
        <h2><Icon name="chat" /> {T.title}</h2>
        <LoadFailed error={state.error} onRetry={retry} />
      </section>
    )
  }

  const s = data?.settings
  const acc = data?.account ?? null
  /* Ожидающие ноты: список сервера — блок стоит, пока нота ждёт оплаты, и уходит сам. Нет `notes` —
     только нота последнего заказа, до ухода с экрана. */
  const notes: SmsNote[] = acc?.notes ?? (order ? [order] : [])
  const calm: { head: string; path: string } | undefined =
    data && data.offered && Object.hasOwn(CALM, data.blocked) ? CALM[data.blocked] : undefined
  const senderBad = senderProblem(sender)
  const gifts = acc?.gifts ?? null
  const giftSms = Boolean(gifts && gifts.bonus_units > 0 && gifts.bonus_day)
  /* имя в Premium: облако говорит состоянием года (`free`) и сроком в подарках — любое из двух */
  const nameFree = acc?.name_year === 'free' || Boolean(gifts?.name_free)
  const over = Boolean(acc?.sender_over) && !nameFree
  const link = data?.link
  const lf = s?.link
  const seg = (n: number) => (n <= 1 ? T.segments1 : T.segmentsN.replace('{n}', String(n)))
  /* Текст со ссылкой — свой предпросмотр сервера (`previews.link`, адрес-образец): выбранный вариант
     при включённой ссылке не действует */
  const linkOn = Boolean(data?.link?.on)
  const visitOn = Boolean(data?.visit?.on)
  const page = lf?.page !== false
  const basic = data?.blocked === 'sms_basic'
  const preview = (event: string, variant: string) => {
    const linked = event === data?.link?.event
    const p: Record<string, SmsPreview> | undefined = linkOn && linked
      ? (data?.previews.link as unknown as Record<string, SmsPreview> | undefined)
      : visitOn && linked ? data?.visit?.preview : data?.previews[event]?.[variant]
    if (!p) return null
    return (
      <div className="dp-sms-preview">
        {(['ro', 'ru'] as const).map((lang) => p[lang] ? (
          <div key={lang} className="dp-sms-pv">
            <small className="dp-muted">{lang === 'ro' ? T.previewRo : T.previewRu} · {seg(p[lang].segments)}</small>
            <pre>{p[lang].text}</pre>
          </div>
        ) : null)}
      </div>
    )
  }


  /* ------------------------------------------------------------------ части экрана: тела карточек */
  const banners = (
    <>
      {data && !data.available && <div className="banner warn" role="status">{T.unavailable}</div>}
      {data && data.available && !data.offered && (
        <div className="banner warn" role="status">{T.notOffered}{data.why ? ` (${data.why})` : ''}</div>
      )}
      {data && calm && (
        <div className="banner warn" role="status">
          <b>{calm.head}</b> {calm.path} {data.support.phone} · {data.support.email}
        </div>
      )}
      {data && data.offered && !data.enabled && data.why && !calm && (
        <div className="banner err" role="alert">{data.why}</div>
      )}
      {data?.low && (
        <div className="banner warn" role="status">
          <b>{data.low.title}.</b> {data.low.text}
        </div>
      )}
    </>
  )

  const stateBody = data?.offered && acc ? (
    <>
      <div className="pl-stats dp-sms-state">
        <div className="pl-stat"><b>{acc.balance}</b><small>{T.balance}</small></div>
        <div className="pl-stat dp-sms-txt"><b>{acc.from || '—'}</b><small>{T.from}</small></div>
        <div className="pl-stat"><b>{data.counts.queued}</b><small>{T.queued}</small></div>
        <div className="pl-stat"><b>{data.counts.today}</b><small>{T.today}</small></div>
        <div className="pl-stat"><b>{data.counts.delivered}</b><small>{T.delivered}</small></div>
        <div className="pl-stat"><b>{data.counts.failed}</b><small>{T.failed}</small></div>
      </div>
      <p className="hint">
        {T.lastAt}: {data.last.when || '—'}
        {data.last.error_text ? ` · ${data.last.error_text}` : ''}
        {' '}
        <button type="button" className="dp-link" disabled={busy}
          onClick={() => void run(() => settings.smsRefresh(), (r) => replace(r.data))}>
          <Icon name="refresh" /> {T.check}
        </button>
      </p>
      {(giftSms || nameFree) && (
        <div className="dp-sms-incl">
          {giftSms && (
            <div><Icon name="check" /><span><b>{T.giftSms.replace('{n}', String(gifts?.bonus_units))}</b>
              {' '}<small>· {T.giftSmsDay.replace('{day}', gifts?.bonus_day ?? '')}</small></span></div>
          )}
          {nameFree && (
            <div><Icon name="check" /><span><b>{T.giftName}</b>
              {acc.sender ? <>{' '}<small>· {T.giftNameWho.replace('{name}', acc.sender)}</small></> : null}</span></div>
          )}
        </div>
      )}
    </>
  ) : null

  const memBody = data && s && data.available ? (
    <>
      <div className="dp-sms-events">
        <div className="dp-sms-ev">
          <label>
            <input type="checkbox" checked={s.day_before.on} disabled={busy}
              onChange={(e) => save((f) => ({ ...f, day_before: { ...f.day_before, on: e.target.checked } }))} />
            {' '}<b>{T.dayBefore}</b>
          </label>
          <span className="dp-muted">{T.dayBeforeHint}</span>
          <select value={s.day_before.hour} disabled={busy} aria-label={T.dayBefore + ' — ora'}
            onChange={(e) => save((f) => ({ ...f, day_before: { ...f.day_before, hour: Number(e.target.value) } }))}>
            {data.options.hours.map((h) => <option key={h} value={h}>{String(h).padStart(2, '0')}:00</option>)}
          </select>
          <span className="dp-muted">{T.variant}</span>
          <select value={linkOn && link ? link.variant : s.day_before.variant} disabled={busy || linkOn || visitOn}
            aria-label={T.dayBefore + ' — textul'}
            onChange={(e) => save((f) => ({ ...f, day_before: { ...f.day_before, variant: e.target.value } }))}>
            {data.options.variants.map((v) => <option key={v.key} value={v.key}>{variantLabel(v)}</option>)}
          </select>
          {linkOn && link && (
            <span className="dp-sms-lockv">
              {T.linkLocked.replace('{variant}',
                data.options.variants.find((v) => v.key === link.variant)?.label ?? link.variant)}
            </span>
          )}
          {visitOn && <span className="dp-sms-lockv">{T.visitLocked}</span>}
        </div>
        {link && lf && (link.allowed ? (
          <div className="dp-sms-link">
            <label>
              <input type="checkbox" checked={lf.confirm} disabled={busy}
                onChange={(e) => save((f) => withLink(f, { confirm: e.target.checked }))} />
              {' '}<b>{T.link}</b> <span className="dp-sms-tag">{T.premium}</span>
            </label>
            <p className="hint">{T.linkHint}</p>
            <div className="dp-sms-warn"><Icon name="excl" /><span>{T.linkOnly} {T.linkWarn.replace('{n}', String(link.parts))}</span></div>
            <div className={`dp-sms-sub${lf.confirm ? '' : ' off'}`}>
              <label>
                <input type="checkbox" checked={lf.confirm && lf.notify} disabled={busy || !lf.confirm}
                  onChange={(e) => save((f) => withLink(f, { notify: e.target.checked }))} />
                {' '}{T.notify}
              </label>
              {lf.confirm && <p className="hint">{T.notifyHint}</p>}
            </div>
          </div>
        ) : (
          <div className="dp-sms-link">
            {!basic && data.visit && (
              <>
                <label>
                  <input type="checkbox" checked={page && Boolean(lf.plus)} disabled={busy || !page}
                    onChange={(e) => save((f) => withLink(f, { plus: e.target.checked }))} />
                  {' '}<b>{T.visit}</b>
                </label>
                <p className="hint">{page ? T.visitHint : T.visitOff}</p>
                {page && <div className="dp-sms-warn"><Icon name="excl" /><span>{T.linkWarn.replace('{n}', String(data.visit.parts))}</span></div>}
              </>
            )}
            <label className="dp-sms-no">
              <input type="checkbox" checked={false} disabled />
              {' '}{T.link} <span className="chip mute"><Icon name="lock" /> {T.plusOff}</span>
            </label>
            <p className="hint">{T.plusHint}</p>
          </div>
        ))}
        {s.day_before.on && preview('day_before', s.day_before.variant)}
        <div className="dp-sms-ev">
          <label>
            <input type="checkbox" checked={s.same_day.on} disabled={busy}
              onChange={(e) => save((f) => ({ ...f, same_day: { ...f.same_day, on: e.target.checked } }))} />
            {' '}<b>{T.sameDay}</b>
          </label>
          <span className="dp-muted">{T.sameDayHint}</span>
          <select value={s.same_day.hours} disabled={busy} aria-label={T.sameDay + ' — cu câte ore înainte'}
            onChange={(e) => save((f) => ({ ...f, same_day: { ...f.same_day, hours: Number(e.target.value) } }))}>
            {data.options.leads.map((h) => (
              <option key={h} value={h}>{h === 1 ? T.hours1 : T.hoursN.replace('{n}', String(h))}</option>
            ))}
          </select>
          <span className="dp-muted">{T.variant}</span>
          <select value={s.same_day.variant} disabled={busy} aria-label={T.sameDay + ' — textul'}
            onChange={(e) => save((f) => ({ ...f, same_day: { ...f.same_day, variant: e.target.value } }))}>
            {data.options.variants.map((v) => <option key={v.key} value={v.key}>{variantLabel(v)}</option>)}
          </select>
        </div>
        {s.same_day.on && preview('same_day', s.same_day.variant)}
        <div className="dp-sms-ev">
          <label>
            <input type="checkbox" checked={s.phone_line} disabled={busy || !data.clinic.phone}
              onChange={(e) => save((f) => ({ ...f, phone_line: e.target.checked }))} />
            {' '}{data.clinic.phone ? T.phoneLine.replace('{phone}', data.clinic.phone) : T.phoneLineNoPhone}
          </label>
        </div>
      </div>
      <p className="hint">{T.previewHint}</p>
    </>
  ) : null

  const pageBody = data && lf && data.available && data.visit ? (
    <div className="dp-sms-events">
      <div className="dp-sms-ev">
        <label>
          <input type="checkbox" checked={page} disabled={busy}
            onChange={(e) => save((f) => withLink(f, { page: e.target.checked }))} />
          {' '}<b>{T.page}</b>
        </label>
      </div>
      <p className="hint">{T.pageHint} {basic ? PAGE_FROM.basic : PAGE_FROM.sms}</p>
      <div className="dp-sms-link">
        <label>
          <input type="checkbox" checked={page && Boolean(lf.way)} disabled={busy || !page}
            onChange={(e) => save((f) => withLink(f, { way: e.target.checked }))} />
          {' '}{T.way}
        </label>
        <p className="hint">{T.wayHint}</p>
      </div>
    </div>
  ) : null

  const recallBody = data && s && data.available ? (
    <div className="dp-sms-events">
      <div className="dp-sms-ev">
        <label>
          <input type="checkbox" checked={s.recall.on} disabled={busy}
            onChange={(e) => save((f) => ({ ...f, recall: { ...f.recall, on: e.target.checked } }))} />
          {' '}<b>{T.recall}</b>
        </label>
        <span className="dp-muted">{T.variant}</span>
        <select value={s.recall.variant} disabled={busy} aria-label={T.recall + ' — textul'}
          onChange={(e) => save((f) => ({ ...f, recall: { ...f.recall, variant: e.target.value } }))}>
          {data.options.recall_variants.map((v) => <option key={v.key} value={v.key}>{v.label}</option>)}
        </select>
      </div>
      <p className="hint">{data.clinic.phone ? T.recallHint : T.recallNoPhone}</p>
      <div className="dp-sms-ev">
        <label>
          <input type="checkbox" checked={s.recall.on && s.recall.auto} disabled={busy || !s.recall.on}
            onChange={(e) => save((f) => ({ ...f, recall: { ...f.recall, auto: e.target.checked } }))} />
          {' '}{T.recallAuto}
        </label>
      </div>
      <p className="hint">{T.recallAutoHint.replace('{n}', String(data.options.recall_auto_daily))}</p>
      {s.recall.on && preview('recall', s.recall.variant)}
    </div>
  ) : null

  const forecastBody = data && s && data.available ? (
    <>
      <p className="hint">
        {data.forecast.visits > 0
          ? T.forecast.replace('{month}', String(data.forecast.month)).replace('{visits}', String(data.forecast.visits))
            + (data.forecast.days_left !== null && acc ? T.forecastLeft.replace('{days}', roCount(data.forecast.days_left,
              { one: T.days1, few: T.daysFew, many: T.daysMany })) : '')
          : T.forecastNone}
      </p>
      {s.link?.offer && link?.allowed && <p className="hint">{T.forecastPlaces}</p>}
      {data.forecast.visits > 0 && data.forecast.parts && (
        <ul className="dp-sms-fc">
          {([['day_before', T.dayBefore], ['same_day', T.sameDay]] as const).map(([ev, name]) => {
            const n = data.forecast.parts?.[ev] ?? 0
            const v = data.forecast.visits
            if (!n) return <li key={ev}>{T.forecastOff.replace('{event}', name)}</li>
            const chosen = ev === 'day_before' ? s.day_before.variant : s.same_day.variant
            const why = (linkOn || visitOn) && ev === link?.event ? T.forecastLink
              : data.options.variants.find((x) => x.key === chosen)?.label ?? ''
            return (
              <li key={ev}>
                {T.forecastEv.replace('{event}', name).replace('{visits}', String(v)).replace('{n}', String(n))
                  .replace('{sum}', String(v * n))}{why ? ` (${why})` : ''}
              </li>
            )
          })}
        </ul>
      )}
    </>
  ) : null

  const senderBody = data?.offered && acc ? (
    <>
      {acc.sender_state === 'none' || !acc.sender ? (
        <p className="hint">{T.senderNone}</p>
      ) : (
        <p className="hint">
          <b>{acc.sender}</b> — {over
            ? T.senderOver.replace('{date}', acc.sender_day ? ` la ${acc.sender_day}` : '').replace('{from}', acc.from || 'DentPilot')
            : SENDER[acc.sender_state] ?? acc.sender_state}
          {acc.sender_note ? ` (${acc.sender_note})` : ''}
          {acc.sender_day && !nameFree && !over ? ` · ${T.senderUntil.replace('{date}', acc.sender_day)}` : ''}
          {nameFree ? ` · ${T.senderFree}` : ''}
        </p>
      )}
      {data.can_order && (acc.sender_state === 'none' || acc.sender_state === 'rejected') && (
        <form className="add dp-sms-name" onSubmit={requestSender}>
          <input value={sender} placeholder={T.senderPh} aria-label={T.senderPh} maxLength={SENDER_MAX} required
            style={{ width: 220 }} disabled={busy} aria-invalid={senderBad ? true : undefined}
            aria-describedby="dp-sms-name-rule"
            onChange={(e) => setSender(e.target.value.slice(0, SENDER_MAX))} />
          <button disabled={busy || !sender.trim() || senderBad !== ''}>{T.senderBtn}</button>
          <small id="dp-sms-name-rule" className="dp-sms-rule">
            {T.senderRule.replace('{max}', String(SENDER_MAX))}
            {sender ? ` ${sender.length} / ${SENDER_MAX}` : ''}
          </small>
          {senderBad && <small className="dp-sms-rule bad" role="alert">{senderBad}</small>}
        </form>
      )}
      {data.can_order && acc.sender_state !== 'none' && acc.name_price > 0 && !nameFree && (
        <p className="dp-actions">
          <button type="button" className="savebtn" disabled={busy} onClick={() => void orderName(acc.name_price)}>
            <Icon name="card" /> {T.senderNameBtn.replace('{price}', String(acc.name_price))}
          </button>
        </p>
      )}
    </>
  ) : null

  const packsBody = data?.offered && acc && data.can_order ? (
    <>
      <p className="hint">{T.orderHint}</p>
      {acc.packs.length ? (
        <p className="dp-actions dp-sms-packs">
          {acc.packs.map((p) => (
            <button key={p.units} type="button" className="savebtn" disabled={busy}
              onClick={() => void orderPack(p.units, p.price)}>
              <Icon name="cash" /> {T.packBtn.replace('{units}', String(p.units)).replace('{price}', String(p.price))}
            </button>
          ))}
        </p>
      ) : <p className="hint">{T.packNone}</p>}
      {notes.map((n) => (
        <div key={n.reference} className="dp-sms-note">
          <div className="banner warn" role="status">
            <b>{T.note.replace('{ref}', n.reference)}</b>
            {' — '}{n.kind === 'sms_name' ? T.noteName : T.notePack.replace('{units}', String(n.units ?? ''))}
            {': '}<b>{n.amount} MDL</b>{' · '}{T.noteWaiting}
          </div>
          {n.pay_url ? (
            <>
              <p className="dp-actions">
                <AppLink className="pl-btn primary" href={n.pay_url} target="_blank" rel="noopener">
                  <Icon name="card" /> {T.notePay}
                </AppLink>
              </p>
              <p className="hint">{T.notePayHint}</p>
            </>
          ) : null}
          <p className="hint">
            {n.pay_url ? T.noteTransferOr : T.noteTransfer}{' '}
            {n.kind === 'sms_name' ? T.noteAfterName : T.noteAfterPack}
          </p>
        </div>
      ))}
    </>
  ) : null

  const testBody = data?.offered && acc && data.can_order ? (
    <>
      <p className="hint">{T.testHint}</p>
      <form className="add" onSubmit={sendTest}>
        <input value={phone} placeholder={T.testPh} aria-label={T.testPh} inputMode="tel" required
          style={{ width: 200 }} disabled={busy} onChange={(e) => setPhone(e.target.value)} />
        <button disabled={busy}>{T.testBtn}</button>
      </form>
    </>
  ) : null

  /* у Basic мест нет: остаётся строка-дверь в список «Locuri eliberate» */
  const placesNew = Boolean(data && s && data.available && link && data.blocked !== 'sms_basic')
  const placesBody = placesNew && data && s && link ? (
    <Places prem={link.allowed} s={s} data={data} busy={busy}
      onLink={(patch) => save((f) => withLink(f, patch))} onAuto={(on) => void setAuto(on)} />
  ) : (
    <p className="hint dp-m0">{T.placesHint} <AppLink className="dk-lnk" href="/admin/locuri">{T.placesGo} ›</AppLink></p>
  )

  const card = (key: string, title: string, body: ReactNode) => body ? (
    <div key={key} className="fcard rg-card dp-sms-card" data-block={key}>
      <div className="rg-card-h"><b>{title}</b></div>
      {body}
    </div>
  ) : null
  const sub = (title: string, body: ReactNode) => body ? (
    <div className="dp-sms-subsec"><div className="dp-sms-subh">{title}</div>{body}</div>
  ) : null

  const head = (
    <div className="fcard rg-head dp-sms-head">
      <div className="rg-ttl"><b><Icon name="chat" /> {T.title}</b><small>{T.sub}</small></div>
    </div>
  )
  const stateCard = card('state', T.stateTitle, stateBody && <>{stateBody}{sub(T.forecastTitle, forecastBody)}</>)
  /* у регистратуры карточки «Comandă» нет: строка «doar directorul» встаёт под именем отправителя */
  const orderCard = data?.offered && acc && data.can_order
    ? card('order', T.orderTitle, <>{packsBody}{sub(T.testTitle, testBody)}</>) : null
  const senderCard = card('sender', T.senderTitle, senderBody && <>{senderBody}
    {!data?.can_order && <p className="hint dp-m0">{T.directorOnly}</p>}</>)
  const pageCard = card('page', T.pageTitle, pageBody)
  const memCard = card('mem', T.eventsTitle, memBody)
  const recallCard = card('recall', T.recallTitle, recallBody)
  const placesCard = card('places', T.placesTitle, placesBody)

  return (
    <section className="dp-react-root rg rg-set dp-sms-b" aria-busy={data === null}>
      {head}
      {banners}
      <div className="dp-sms-cols">
        <div className="dp-sms-main">{pageCard}{memCard}{recallCard}{placesCard}</div>
        <div className="dp-sms-side">{stateCard}{orderCard}{senderCard}</div>
      </div>
      {toast && <Toast tone={toast.tone} text={toast.text} onClose={closeToast} />}
    </section>
  )
}

/* ---------------------------------------------------------------- блок «Locuri eliberate» */
const P = {
  offer: 'SMS când se eliberează un loc (Vrea mai devreme)',
  hint: 'Pacienții cu bifa „Vrea mai devreme” primesc un SMS cu link când se eliberează un loc mai devreme la '
    + 'medicul lor: câte trei, la 10 minute după eliberare, doar în orele clinicii și dacă până la loc sunt cel puțin '
    + '3 ore. Fiecare ofertă — 1 SMS din pachet (în rusă — 2).',
  auto: 'Mută automat',
  autoHint: 'Fără bifă: pacientul cere locul, recepția apasă „Mută”. Cu bifă: programul îl mută singur, dacă până la '
    + 'loc e cel puțin o oră.',
  dirOnly: 'Doar directorul poate porni mutarea automată.',
  adv: 'Avansat:',
  advSum: 'lanț {chain} · max {daily} SMS/zi',
  chain: 'Oferă prin SMS și locul eliberat de pacientul mutat:',
  chains: ['Nu', 'O dată', 'De 2 ori', 'De 3 ori'],
  daily: 'Maximum SMS despre locuri pe zi:',
  go: 'Locuri eliberate și Mutări',
  stopSms: 'SMS-urile despre locuri sunt oprite temporar de DentPilot. Locurile apar la recepție, ca până acum.',
  stopAuto: 'Mutarea automată este oprită temporar de DentPilot. Cererile pacienților ajung la recepție, ca fără bifă.',
  pvOffer: 'SMS despre loc',
  pvMoved: 'Programare mutată',
  // окно «Am citit și accept» — текст редакции 1 (review › w2b-texts § 4); меняется текст — растёт редакция сервера
  accTitle: 'Mutare automată pe locurile eliberate',
  accText: 'Cu bifa „Mută automat”, programul mută singur programarea pacientului care apasă „Vreau acest loc” în '
    + 'linkul din SMS — recepția nu mai confirmă. Citiți cele cinci situații de mai jos înainte de a porni.',
  accItems: [
    'Linkul poate fi apăsat de altă persoană decât pacientul (de exemplu, cine are telefonul lui). Programul nu știe '
      + 'cine a apăsat și mută programarea.',
    'Pacientul poate apăsa „Vreau acest loc” din greșeală. Programarea se mută în câteva secunde; după aceea '
      + 'pacientul o poate schimba doar sunând la clinică.',
    'SMS-ul despre mutare poate să nu ajungă (telefon închis, număr schimbat, rețea). Pacientul poate veni la ora '
      + 'veche. Starea SMS-ului se vede în „Mutări”.',
    'Programul nu mută singur dacă până la loc rămâne mai puțin de o oră, dacă pachetul SMS s-a terminat sau dacă '
      + 'DentPilot a oprit temporar mutarea automată. Atunci cererea rămâne la recepție, ca fără bifă.',
    'Răspunderea pentru programări rămâne a clinicii. Verificați zilnic „Mutări” din „Locuri eliberate”: fiecare '
      + 'mutare făcută de program este marcată „automat”.',
  ],
  accAgree: 'Am citit și accept',
  accFoot: 'Se oprește oricând: scoateți bifa „Mută automat”. Textul: ediția {ed}.',
  accOk: 'Pornește mutarea automată',
} as const

/** Предпросмотр SMS мест: язык → текст (`previews.offer`, `previews.changed` — без вариантов). */
type LangPreview = Record<string, SmsPreview>

function Places({ prem, s, data, busy, onLink, onAuto }: {
  prem: boolean; s: SmsSettingsForm; data: SmsData; busy: boolean
  onLink: (patch: Partial<SmsLinkForm>) => void
  /** «Mută automat»: включение — через окно «Am citit și accept». */
  onAuto: (on: boolean) => void
}) {
  const lk = s.link ?? { confirm: false, notify: true }
  const on = prem && Boolean(lk.offer)
  const chain = lk.offer_chain ?? 1
  const daily = lk.offer_daily ?? 12
  const [lo, hi] = data.options.offer_daily ?? [1, 50]
  const deepest = data.options.offer_chain ?? P.chains.length - 1
  const places = data.can_places !== false
  const boss = data.can_auto !== false
  const dis = !prem || busy || !places
  const stop = data.offer_stop
  const previews = data.previews as unknown as Record<string, LangPreview | undefined>
  /* потолок в день — числом: сохраняется, когда поле покинули (или Enter), а не на каждую цифру */
  function commitDaily(raw: string) {
    const n = Number(raw)
    if (!Number.isInteger(n) || n < lo || n > hi || n === daily) return false
    onLink({ offer_daily: n })
    return true
  }
  const pv = (label: string, p: LangPreview | undefined) => p ? (
    <div className="dp-sms-preview">
      {(['ro', 'ru'] as const).map((lang) => p[lang] ? (
        <div key={lang} className="dp-sms-pv">
          <small className="dp-muted">{label} · {lang === 'ro' ? T.previewRo : T.previewRu} · {p[lang].segments} SMS</small>
          <pre>{p[lang].text}</pre>
        </div>
      ) : null)}
    </div>
  ) : null
  return (
    <div className="dp-sms-events dp-sms-pl">
      <div className={`dp-sms-link${prem ? '' : ' off'}`}>
        <label>
          <input type="checkbox" checked={on} disabled={dis}
            onChange={(e) => onLink(e.target.checked ? { offer: true } : { offer: false, offer_auto: false })} />
          {' '}<b>{P.offer}</b>{' '}
          {prem ? <span className="dp-sms-tag">{T.premium}</span>
            : <span className="chip mute"><Icon name="lock" /> {T.plusOff}</span>}
        </label>
        <p className="hint">{P.hint}</p>
        {on && stop?.sms && <div className="dp-sms-stop"><Icon name="excl" /><span>{P.stopSms}</span></div>}
        <div className={`dp-sms-sub${on ? '' : ' off'}`}>
          <label>
            <input type="checkbox" checked={on && Boolean(lk.offer_auto)} disabled={!on || busy || !boss}
              onChange={(e) => onAuto(e.target.checked)} />
            {' '}<b>{P.auto}</b>
          </label>
          <p className="hint">{P.autoHint}</p>
          {prem && !boss && <div className="dp-sms-dironly"><Icon name="lock" />{P.dirOnly}</div>}
          {on && stop?.auto && <div className="dp-sms-stop"><Icon name="excl" /><span>{P.stopAuto}</span></div>}
        </div>
        {prem && (
          <details className="dp-sms-adv">
            <summary><Icon name="chev-r" /><b>{P.adv}</b> {P.advSum.replace('{chain}', String(chain))
              .replace('{daily}', String(daily))}</summary>
            <div className="dp-sms-advb">
              <span>{P.chain}</span>
              <span className="dp-sms-seg" role="group" aria-label={P.chain}>
                {P.chains.slice(0, deepest + 1).map((c, i) => (
                  <button key={c} type="button" className={i === chain ? 'on' : ''} aria-pressed={i === chain}
                    disabled={dis} onClick={() => { if (i !== chain) onLink({ offer_chain: i }) }}>{c}</button>
                ))}
              </span>
              <span>{P.daily}</span>
              <span>
                <input key={daily} className="dp-sms-num" type="number" min={lo} max={hi} defaultValue={daily}
                  disabled={dis} aria-label={P.daily}
                  onKeyDown={(e) => { if (e.key === 'Enter') e.currentTarget.blur() }}
                  onBlur={(e) => { if (!commitDaily(e.currentTarget.value)) e.currentTarget.value = String(daily) }} />
              </span>
            </div>
          </details>
        )}
      </div>
      {on && pv(P.pvOffer, previews.offer)}
      {on && pv(P.pvMoved, previews.changed)}
      <p className="hint dp-sms-go"><AppLink className="dk-lnk" href="/admin/locuri">{P.go} ›</AppLink></p>
    </div>
  )
}
