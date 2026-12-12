import { AppLink } from '../../components/AppLink'
import { Icon, iconName } from '../../components/Icon'
import { dm } from '../../utils/date'
import { roCount } from '../../utils/plural'
import type { VisitDoc, VisitFacts, VisitLab } from './day'

/* Факты в карточке визита дня врача: список стоит абсолютно, полоса — в строках имени и услуги; высоту блока
   не растят, лишние строки — в «+N» (`dashFx.fitFacts`). */

const T = {
  newP: 'Pacient nou',
  nth: (n: number) => `vizita a ${n}-a`,
  last: 'ultima',
  next: 'următoarea',
  noNext: 'fără programare următoare',
  noAnam: 'Anamneză necompletată',
  denies: 'Neagă afecțiunile din chestionar',
  filledOn: 'completat',
  noRisk: 'fără riscuri',
  noshow: { one: '{n} neprezentare', few: '{n} neprezentări', many: '{n} de neprezentări' },
  inYear: 'în 12 luni',
  noshowOn: 'Nu a venit',
  lab: 'Laborator',
  labState: { vine: 'vine abia pe', neprimita: 'neprimită', gata: 'gata, de ridicat' },
  labDue: 'termen',
  labNr: 'Comanda nr.',
  noPlan: 'fără plan activ',
  inWork: 'în lucru',
  toSign: 'De semnat',
  docState: { none: 'nesemnat', stale: 'plan modificat după semnare' },
  docName: { acord195: 'Acord 195', acord_plan: 'Acord plan', chestionar: 'Chestionar' } as Record<string, string>,
  signHere: 'semnează pe ecran',
  openDocs: 'deschide Documente',
} as const

const docName = (d: VisitDoc) => T.docName[d.key] ?? d.key

/** Фиша на бланке: один — его окно «Semnează» или выделенная строка (решает фиша), два и больше — вкладка. */
export function docHref(pid: number, docs: VisitDoc[]): string {
  const one = docs.length === 1 ? docs[0] : undefined
  return `/admin/patient/${pid}?tab=docs${one ? `&form=${encodeURIComponent(one.key)}` : ''}`
}

/* ссылка внутри кликабельного блока: щелчок не всплывает к окну визита, `draggable=false` — иначе браузер тащил бы
   ссылку вместо блока */
const stay = { draggable: false, onClick: (e: React.MouseEvent) => e.stopPropagation() }

/** Карандаш после имени: неподписанные бланки видны на любой ступени карточки, кроме `bare`. */
export function DocPen({ docs, pid }: { docs: VisitDoc[]; pid: number }) {
  const one = docs.length === 1 ? docs[0] : undefined
  const what = `${T.toSign}: ${docs.map(docName).join(', ')} — ${one?.sign ? T.signHere : T.openDocs}`
  return (
    <AppLink className="vf-pen" href={docHref(pid, docs)} title={what} aria-label={what} {...stay}>
      <Icon name="pen" />
    </AppLink>
  )
}

/** Давность словами: дни между прошлым визитом и днём экрана. */
export function ago(days: number): string {
  if (days <= 0) return 'azi'
  if (days === 1) return 'ieri'
  if (days < 14) return `acum ${days} zile`
  if (days < 60) return `acum ${Math.round(days / 7)} săpt.`
  if (days < 365) {
    const m = Math.round(days / 30)
    return m <= 1 ? 'acum o lună' : `acum ${m} luni`
  }
  const y = Math.floor(days / 365)
  return y === 1 ? 'acum un an' : `acum ${y}${y >= 20 ? ' de' : ''} ani`
}

/** Дни между ISO-датами — от полудня, как `utils/date.shift`: полночь восточнее UTC уехала бы на сутки. */
function daysBetween(from: string, to: string): number {
  const t = (iso: string) => new Date(`${iso}T12:00:00`).getTime()
  return Math.round((t(to) - t(from)) / 86_400_000)
}

/** Дата визита: «12.08» в году экрана, «12.08.2025» — в другом. */
function shortDay(iso: string, date: string): string {
  return iso.slice(0, 4) === date.slice(0, 4) ? dm(iso) : `${dm(iso)}.${iso.slice(0, 4)}`
}

/** Дата опроса анамнеза — всегда с годом: опросник бывает старше года. */
const dmy = (iso: string) => `${dm(iso)}.${iso.slice(0, 4)}`

/** Позиции плана по процедуре: «45 46 Obturație compozit»; «în lucru» — у
 *  группы, где хоть одна позиция в работе. */
function planGroups(x: VisitFacts) {
  const by = new Map<string, { teeth: number[]; work: boolean }>()
  for (const p of x.plan) {
    const g = by.get(p.proc) ?? { teeth: [], work: false }
    if (p.tooth !== null && !g.teeth.includes(p.tooth)) g.teeth.push(p.tooth)
    g.work ||= p.work
    by.set(p.proc, g)
  }
  return [...by.entries()]
}

/** Неявки за 12 месяцев: в полосе — без «în 12 luni»; подсказка полная — её же берёт «+N». */
function noshowRow(x: VisitFacts, date: string, strip: boolean) {
  if (!x.noshow.length) return null
  const n = roCount(x.noshow.length, T.noshow)
  const full = `${n} ${T.inYear}`
  const on = `${T.noshowOn}: ${x.noshow.map((d) => shortDay(d, date)).join(', ')}`
  return (
    <span className="vf-chip amber vf-ns" title={`${full} · ${on}`}>
      <Icon name="ban" />{strip ? n : full}
    </span>
  )
}

/** Строка на заказ; срок у «neprimită» — только в списке, подсказка полная — её же берёт «+N». */
function labRow(o: VisitLab, date: string, strip: boolean) {
  const due = o.due ? shortDay(o.due, date) : ''
  const text = `${T.lab}: ${o.state === 'vine' ? `${T.labState.vine} ${due}` : T.labState[o.state]}`
  const tail = o.state === 'neprimita' && due ? ` · ${T.labDue} ${due}` : ''
  const about = [`${T.labNr} ${o.nr}`, o.work, o.lab].filter(Boolean).join(' · ')
  return (
    <span key={o.nr} className="vf-chip amber vf-lab" title={`${text}${tail} · ${about}`}>
      <Icon name="box" />{text}{!strip && tail}
    </span>
  )
}

/** Предупреждения: риски, неявки, лаборатория, затем серое состояние анамнеза. */
function riskRows(x: VisitFacts, date: string, strip: boolean) {
  return (
    <>
      {x.risks.map((r, i) => (
        <span key={i} className={`vf-chip ${r.tone}`} title={r.title}>
          {r.icon ? <Icon name={iconName(r.icon)} /> : null}{r.text}
        </span>
      ))}
      {noshowRow(x, date, strip)}
      {x.lab.map((o) => labRow(o, date, strip))}
      {!x.anam && <span className="vf-chip grey">{T.noAnam}</span>}
      {x.anam && !x.risks.length && x.denies && (
        <>
          <span className="vf-chip grey" title={`${T.denies} · ${T.filledOn} ${dmy(x.denies)}`}>{T.denies}</span>
          {!strip && <span className="vf-muted" title={`${T.filledOn} ${dmy(x.denies)}`}>{T.filledOn} {dmy(x.denies)}</span>}
        </>
      )}
      {!strip && x.anam && !x.risks.length && !x.denies && <span className="vf-muted">{T.noRisk}</span>}
    </>
  )
}

/** Строка на бланк после предупреждений; в полосе — одна «De semnat: …». */
function docRows(x: VisitFacts, pid: number | null, strip: boolean) {
  if (!x.docs.length) return null
  if (strip) {
    const names = `${T.toSign}: ${x.docs.map(docName).join(', ')}`
    return <span className="vf-last vf-dsl" title={names}><Icon name="pen" />{names}</span>
  }
  return x.docs.map((d) => {
    const text = `${docName(d)} · ${T.docState[d.state]}`
    const row = <><Icon name="pen" />{docName(d)} <i>· {T.docState[d.state]}</i></>
    return pid === null
      ? <span key={d.key} className="vf-last vf-doc" title={text}>{row}</span>
      : <AppLink key={d.key} className="vf-last vf-doc" href={docHref(pid, [d])} title={text} {...stay}>{row}</AppLink>
  })
}

function planRows(x: VisitFacts, strip: boolean) {
  const groups = planGroups(x)
  if (!groups.length) return strip ? null : <span className="vf-muted">{T.noPlan}</span>
  return groups.map(([proc, g]) => (
    <span key={proc} className="vf-pl" title={g.work ? `${proc} · ${T.inWork}` : proc}>
      {g.teeth.map((n) => <span key={n} className={`vf-tn${g.work ? ' work' : ''}`}>{n}</span>)}
      <span className="vf-proc">{proc}</span>
    </span>
  ))
}

function histRows(x: VisitFacts, date: string, strip: boolean) {
  const last = x.last[0]
  return (
    <>
      {x.nth <= 1
        ? <span className="vf-chip green"><Icon name="user" />{T.newP}</span>
        : <span className="vf-nth">{T.nth(x.nth)}</span>}
      {last && (
        <span className="vf-last">
          {T.last} {shortDay(last.date, date)} <i>· {ago(daysBetween(last.date, date))}</i>
        </span>
      )}
      {!strip && last && <span className="vf-last vf-what" title={last.what}>{last.what}</span>}
    </>
  )
}

/** Следующая запись после этого визита; в полосе — только дата и час, без услуги и без «fără …». */
function nextRow(x: VisitFacts, date: string, strip: boolean) {
  const n = x.next
  if (!n) return strip ? null : <span className="vf-muted vf-nx"><Icon name="cal" />{T.noNext}</span>
  const when = `${T.next} ${shortDay(n.date, date)} ${n.time}`
  return (
    <span className="vf-last vf-nx" title={n.what ? `${when} · ${n.what}` : when}>
      <Icon name="cal" />{when}{!strip && n.what && <i> · {n.what}</i>}
    </span>
  )
}

/** Ранние визиты — до «ultima»: последней строкой карточки, в полосе их нет. */
function earlyRows(x: VisitFacts, date: string) {
  return x.last.slice(1).map((v, i) => {
    const day = shortDay(v.date, date)
    return (
      <span key={i} className="vf-last vf-lo vf-early" title={v.what ? `${day} · ${v.what}` : day}>
        {day}{v.what && <i> · {v.what}</i>}
      </span>
    )
  })
}

/** Строки записи, а не фиши: комментарий и телефон — после фактов фиши, до ранних визитов. */
function lineRows(comment: string, phone: string) {
  return (
    <>
      {comment && <span className="vf-last vf-lo" title={comment}><Icon name="chat" />{comment}</span>}
      {phone && <span className="vf-last vf-lo vf-ph"><Icon name="phone" />{phone}</span>}
    </>
  )
}

/** Строки по важности одним списком (риски, неявки, лаборатория, бланки, план, визиты, следующая, запись, ранние); `date` — день экрана. */
export function FactCols({ x, date, pid = null, comment = '', phone = '' }: {
  x: VisitFacts; date: string; pid?: number | null; comment?: string; phone?: string
}) {
  return (
    <span className="vf">
      <span className="vf-col vf-flow">
        {riskRows(x, date, false)}
        {docRows(x, pid, false)}
        {planRows(x, false)}
        {histRows(x, date, false)}
        {nextRow(x, date, false)}
        {lineRows(comment, phone)}
        {earlyRows(x, date)}
        <span className="vf-more" />
      </span>
    </span>
  )
}

/** Узкая карточка: предупреждения — в строке имени, остальное — в строке услуги; видна, когда блок `vf-strip`. */
export function FactStrip({ x, date, line, comment = '', phone = '' }: {
  x: VisitFacts; date: string; line: 'name' | 'service'; comment?: string; phone?: string
}) {
  /* без рисков и пояснений строке имени нечего нести: пустая полоса оставила бы черту за именем */
  if (line === 'name' && x.anam && !x.risks.length && !x.denies && !x.noshow.length && !x.lab.length) return null
  return (
    <span className="vf-sl">
      {line === 'name'
        ? riskRows(x, date, true)
        : <>{docRows(x, null, true)}{planRows(x, true)}{histRows(x, date, true)}{nextRow(x, date, true)}
          {lineRows(comment, phone)}</>}
      <span className="vf-more" />
    </span>
  )
}
