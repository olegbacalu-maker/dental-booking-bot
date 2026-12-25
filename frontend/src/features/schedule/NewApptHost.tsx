import { useCallback, useEffect, useRef, useState } from 'react'
import { useLocation } from 'react-router'
import { useLingering } from '../../utils/motion'
import { Toast, type ToastState } from '../../components/Toast'
import { defaultNavigate } from '../../hooks/useLoad'
import { asApiError, loginUrl } from '../../services/api'
import { AppLink } from '../../components/AppLink'
import { ask } from '../../components/confirm'
import { cereriApi, type CerereVisit, type CerereWindow } from '../cereri/cereri'
import { AddDialog } from './AddDialog'
import { day, type DayForm, type NewAppt } from './day'
import { showDoctor } from './docPick'
import type { PickRow } from './PatientPick'
import { dayShort } from './when'

/* Запись вне дня журнала — окно поверх экрана, без перехода: смена адреса на фише перезапустила бы загрузчик
   и записала лишнее «открыл фишу». День формы решает сервер. */

const T = {
  see: 'Vezi în jurnal ›',
  offline: 'Programul nu răspunde. Reîncercați.',
  req: 'Din cerere:',
  reqFile: (name: string, n: string) => `Telefonul din cerere este deja în fișa: ${name} · dosar ${n}`,
  moreAsk: (text: string) => `${text} Adăugați încă una?`,
  more: 'Adaugă încă una',
  reqFoot: 'După salvare, cererea se închide.',
} as const

const ANYONE = 'anyone'

/** Отказ «по этой заявке визит уже есть» — сам визит; прочее — `null`. */
function stands(e: unknown): CerereVisit | null {
  const f = asApiError(e).failure
  return f.kind === 'conflict' && f.code === 'cerere_visit' ? (f.data as { visit?: CerereVisit } | undefined)?.visit ?? null : null
}
type Who = PickRow | string

interface Props {
  open: boolean
  onClose: () => void
  /** Кого записывают: окно открывается с этой фишей; нет — поле имени пустое. */
  person?: PickRow | null
  /** Номер заявки пациента: окно открывается тем, что в ней сказано, и закрывает её удачей. */
  cerere?: string | null
  /** Заявку успели изменить на другом компьютере: экрану под окном — перечитать список. */
  onStale?: () => void
  /** Запись поставлена: экрану под окном — перечитать своё. */
  onBooked?: () => void
  /** Уход на вход при 401 — документом; подменяется в проверках. */
  navigate?: (url: string) => void
}

/** Окно записи и плашка его ответа. Плашка живёт ДОЛЬШЕ окна: окно закрыто
 *  удачей, а «Programare adăugată» ещё висит. */
export function NewApptHost({ open, onClose, person, cerere, onBooked, onStale, navigate = defaultNavigate }: Props) {
  const [toast, setToast] = useState<ToastState | null>(null)
  const closeToast = useCallback(() => setToast(null), [])
  /* окно гаснет за ступень после закрытия: хозяин держит его ещё ступень */
  const { shown, leaving } = useLingering<Who>(open ? person ?? cerere ?? ANYONE : null)
  const row = typeof shown === 'object' && shown ? shown : undefined
  return (
    <>
      {/* стили окон записи живут под `.dp-react-root`, а оболочка монтирует окно вне экрана:
          без своего контейнера минуты и длительность рисуются голыми кнопками */}
      {shown
        ? (
          <div className="dp-react-root">
            <NewApptWindow key={row ? row.id : String(shown)} open={!leaving} person={row}
              cid={row || shown === ANYONE ? '' : String(shown)}
              onClose={onClose} onDone={setToast} onBooked={onBooked} onStale={onStale} navigate={navigate} />
          </div>
        )
        : null}
      {toast ? <Toast {...toast} onClose={closeToast} /> : null}
    </>
  )
}

interface WindowProps {
  /** `false` — окно уже закрыто и гаснет: узел стоит ещё ступень */
  open: boolean
  person: PickRow | undefined
  /** Номер заявки; пусто — обычная запись. */
  cid: string
  onClose: () => void
  onDone: (t: ToastState) => void
  onBooked: (() => void) | undefined
  onStale: (() => void) | undefined
  navigate: (url: string) => void
}

/** Смонтировано, пока окно открыто: каждое открытие — запись с чистого листа,
 *  как у окна дня журнала. */
function NewApptWindow({ open, person, cid, onClose, onDone, onBooked, onStale, navigate }: WindowProps) {
  /* фиша под окном — первая строка «Recenți»; в поле её не кладём: записывают другого */
  const under = Number(/^\/admin\/patient\/(\d+)/.exec(useLocation().pathname)?.[1]) || undefined
  const here = person?.id ?? under
  const [got, setGot] = useState<{ date: string; form: DayForm; req: CerereWindow | null } | null>(null)
  /* правка заявки, которую видит человек: сменилась на другом компьютере — новая берётся после слова об этом */
  const [rev, setRev] = useState(0)
  const [busy, setBusy] = useState(false)

  /* хозяин отдаёт новую функцию каждым рендером: из зависимостей загрузки она перечитала бы окно под рукой */
  const onStaleRef = useRef(onStale)
  useEffect(() => { onStaleRef.current = onStale }, [onStale])

  useEffect(() => {
    const ctl = new AbortController()
    const load = async () => {
      const req = cid ? (await cereriApi.window(cid, ctl.signal)).data : null
      return { req, r: await day.opening(ctl.signal, req?.preset.date) }
    }
    load().then(
      ({ req, r }) => {
        if (ctl.signal.aborted) return
        if (r.data.form) {
          setRev(req?.cerere.rev ?? 0)
          setGot({ date: r.data.date, form: r.data.form, req })
          return
        }
        /* у «Toți medicii» форма есть всегда (`_day_model`); нет — ответ не тот */
        onDone({ tone: 'err', text: T.offline })
        onClose()
      },
      (e: unknown) => {
        if (ctl.signal.aborted) return
        const err = asApiError(e)
        if (err.failure.kind === 'unauthenticated') {
          navigate(loginUrl())
          return
        }
        onDone({ tone: 'err', text: err.text || T.offline })
        onClose()
        if (cid) onStaleRef.current?.()
      },
    )
    return () => ctl.abort()
  }, [cid, onClose, onDone, navigate])

  /** Запись из заявки; визит по ней уже стоит — вопрос с его днём и часом, `null` — человек передумал. */
  const fromRequest = async (body: NewAppt) => {
    let visit: CerereVisit | null = null
    for (;;) {
      try {
        return await day.record({ ...body, cerere: { id: cid, rev, ...(visit ? { visit: visit.id } : {}) } })
      } catch (e) {
        visit = stands(e)
        if (!visit) throw e
        if (!await ask({ text: T.moreAsk(visit.text), ok: T.more })) return null
      }
    }
  }

  const add = async (body: NewAppt, fail: (text: string, code?: string, data?: unknown) => void): Promise<boolean> => {
    setBusy(true)
    try {
      const r = cid ? await fromRequest(body) : await day.record(body)
      if (!r) return false
      /* слово и тон — сервера: `ok_past` и `ok_other` предупреждают и висят */
      onDone({ tone: r.tone, text: r.text, link: { href: `/admin/all?date=${body.date}`, label: T.see,
        onOpen: () => showDoctor(body.doctor, got?.form.doctors ?? []) } })
      onBooked?.()
      return true
    } catch (e) {
      const err = asApiError(e)
      if (err.failure.kind === 'unauthenticated') navigate(loginUrl())
      else {
        const code = 'code' in err.failure ? err.failure.code : ''
        fail(err.text || T.offline, code, 'data' in err.failure ? err.failure.data : undefined)
        if (cid && code.startsWith('cerere_')) {
          onStale?.()
          // заявка ещё открыта — следующее нажатие запишет её; закрыта — сервер откажет тем же словом
          cereriApi.window(cid).then((x) => setRev(x.data.cerere.rev), () => undefined)
        }
      }
      return false
    } finally {
      setBusy(false)
    }
  }

  if (!got) return null
  const req = got.req
  if (!req) {
    return <AddDialog open={open} form={got.form} date={got.date} of="" busy={busy} onClose={onClose} onAdd={add}
                      person={person} here={here} />
  }
  const c = req.cerere
  const one = c.in_fisa.length === 1 ? c.in_fisa[0] : undefined
  /* номер дела — тот, что в списке заявок: без своего номера фишу называет её id */
  const people = req.people.map((p) => ({ ...p, file_no: c.in_fisa.find((x) => x.id === p.id)?.file_no ?? p.file_no }))
  const want = [dayShort(c.zi), c.parte_text && c.ore ? `${c.parte_text} (${c.ore})` : c.parte_text].filter(Boolean).join(' · ')
  return <AddDialog open={open} form={got.form} date={got.date} of="" busy={busy} onClose={onClose} onAdd={add}
                    preset={{ ...req.preset, name: c.nume, phone: c.tel }}
                    person={one?.same && !one.archived ? req.people[0] : undefined}
                    people={one ? undefined : people}
                    note={req.visit ? <span className="dp-req-visit">{req.visit.text}{' '}
                      <AppLink href={req.visit.href}>{T.see}</AppLink></span> : undefined}
                    band={want ? `${T.req} ${want}` : undefined}
                    about={one ? T.reqFile(one.name, one.file_no) : undefined} foot={T.reqFoot} />
}
