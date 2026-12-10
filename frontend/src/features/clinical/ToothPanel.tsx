import { useId, useState, type ReactNode } from 'react'
import { Icon } from '../../components/Icon'
import { JAW_RO, bridgeOf, type Odontogram } from './chart'
import { DiagnosticTab } from './panel/DiagnosticTab'
import { PanelTabs, type Tab } from './panel/PanelTabs'
import { SurfacesTab } from './panel/SurfacesTab'
import { TreatmentTab } from './panel/TreatmentTab'
import type { ToothDraft } from './useChart'

/* Модалки нет НАМЕРЕННО: она закрыла бы карту, а смысл экрана — видеть зуб и соседей сразу. Форма
   контролируемая: черновик живёт в useChart, и смена вкладки (она размонтирует) ничего не теряет. */
const T = {
  title: 'Dintele',
  pick: 'Alege un dinte',
  close: 'Închide',
  doctor: 'Medic',
  doctorNone: 'Medic —',
  note: 'Notiță (opțional)',
  noHistory: '— fără înregistrări —',
  save: 'Salvează',
  saveAll: 'Salvează tot ({n})',
  discard: 'Renunță',
  unsaved: 'Modificări nesalvate',
  also1: 'și dintele {t}',
  alsoN: 'și dinții {t}',
  pend1: 'Nesalvat: dintele {t}',
  pendN: 'Nesalvat: dinții {t}',
  saved1: 'Salvat: dintele {t}',
  savedN: 'Salvat: dinții {t}',
} as const

/** «dintele 16» или «dinții 16, 21» — по числу зубов */
const teethWords = (one: string, many: string, t: readonly number[]) =>
  (t.length === 1 ? one : many).replace('{t}', t.join(', '))

interface Props {
  model: Odontogram
  n: number | null
  busy: boolean
  /** Выбранная поверхность — состояние рабочего стола (её выбирают и из сцены). */
  sel: string
  /** Клик по полю крупного зуба или по строке списка: выбрать поверхность; с кистью — покрасить её. */
  onSurface: (n: number, letter: string) => void
  /** Кисть: состояние, которым красят поверхности, и её переключатель. */
  brush: string | null
  onBrush: (k: string | null) => void
  draft: ToothDraft | null
  dirty: boolean
  onEdit: (patch: Partial<ToothDraft>) => void
  /** Все зубы с несохранённой правкой (по возрастанию): подвал пишет их разом. */
  pending: readonly number[]
  /** Запись ВСЕХ черновиков («Salvează tot»). */
  onSave: () => void
  /** Сброс черновика выбранного зуба. */
  onDiscard: () => void
  onDelBridge: (bid: number) => void
  onBridgeFrom?: ((n: number) => void) | undefined
  /** позиция плана с этого зуба: то же, что в меню зуба */
  onPlan?: ((n: number) => void) | undefined
  /** Закрыть панель (пальцем она — шторка поверх карты); мышью кнопки не видно. */
  onClose?: (() => void) | undefined
  /** Зубы, записанные последним нажатием «Salvează», — для строки состояния. */
  saved: readonly number[] | null
  /** Зуб не выбран — что панель держит вместо пустого места: запись прикуса и её форма. */
  idle?: ReactNode
}

export function ToothPanel({
  model, n, busy, sel, onSurface, brush, onBrush, draft: d, dirty, onEdit: edit, pending, onSave, onDiscard, onDelBridge,
  onBridgeFrom, onPlan, onClose, saved, idle,
}: Props) {
  /* вкладка — свойство экрана: держится, пока врач ходит от зуба к зубу */
  const [tab, setTab] = useState<Tab>('sf')
  const id = useId()
  const info = n !== null ? model.teeth[String(n)] : undefined
  const inBr = n !== null ? bridgeOf(model, n) : null
  const hist = n !== null ? (model.history[String(n)] ?? []) : []
  const cur = info && sel in model.surfaces ? sel : 'O'
  /* состояние про весь зуб (коронка, имплант…) — поверхности не красятся */
  const whole = Boolean(d && d.state !== 'ok' && d.state in model.tooth_states)
  /* счётчики: у «Tratament» — позиции, что ещё ждут работы (активные —
     перечислением сервера), у «Istoric» — строки летописи */
  const counts = {
    tr: n !== null ? (model.plan?.[String(n)] ?? []).filter((it) => it.active).length : 0,
    is: hist.length,
  }

  return (
    <div className="dp-card insp dp-tp" aria-label={n !== null ? `${T.title} ${n}` : T.title} data-tab={tab}>
      <div className="dp-tp-head">
        {info && n !== null ? (
          <>
            <b className="dp-tp-num">{n}</b>
            <div className="dp-tp-who">
              <span className="dp-lbl">{T.title} {n}</span>
              <span className="dp-tp-name">{info.name ?? ''}</span>
              <small><span>{JAW_RO[info.jaw]}</span>{info.side && <> · <span>{info.side}</span></>}</small>
            </div>
          </>
        ) : (
          <div className="dp-tp-who dp-tp-none">
            <span className="dp-lbl">{T.title}</span>
            <span className="dp-tp-name">{T.pick}</span>
          </div>
        )}
        {onClose && (n !== null || idle) && (
          <button type="button" className="insp-close" aria-label={T.close} title={T.close} onClick={onClose}><Icon name="close" /></button>
        )}
      </div>

      {info && n !== null && d && (
        <form className="dp-tp-form" onSubmit={(e) => { e.preventDefault(); onSave() }}>
          <PanelTabs tab={tab} onTab={setTab} counts={counts} id={id} />
          <div className="dp-tp-sec dp-tp-body" role="tabpanel" id={`${id}-p`} aria-labelledby={`${id}-t-${tab}`}>
            {tab === 'sf' && (
              <SurfacesTab model={model} n={n} info={info} d={d} sel={cur} brush={brush} busy={busy} whole={whole}
                onSurface={onSurface} onBrush={onBrush} onEdit={edit} />
            )}
            {tab === 'dg' && <DiagnosticTab model={model} n={n} jaw={info.jaw} d={d} busy={busy} whole={whole} onEdit={edit} />}
            {tab === 'tr' && (
              <TreatmentTab model={model} n={n} milk={info.milk} busy={busy} inBr={inBr}
                onPlan={onPlan} onBridgeFrom={onBridgeFrom} onDelBridge={onDelBridge} />
            )}
            {tab === 'nt' && (
              <>
                <label className="dp-lbl" htmlFor={`dp-doc-${n}`}>{T.doctor}</label>
                <select id={`dp-doc-${n}`} className="dp-fld" value={d.doctor} onChange={(e) => edit({ doctor: e.target.value })}>
                  <option value="">{T.doctorNone}</option>
                  {model.doctors.map((doc) => <option key={doc} value={doc}>{doc}</option>)}
                </select>
                <label className="dp-lbl" htmlFor={`dp-note-${n}`}>{T.note}</label>
                <textarea id={`dp-note-${n}`} className="dp-fld" rows={4} maxLength={120} value={d.note}
                  onChange={(e) => edit({ note: e.target.value })} />
              </>
            )}
            {tab === 'is' && (
              <div className="thist dp-tp-log">
                {hist.length
                  ? hist.map((h, i) => <div key={i} className="th-r"><span>{h.at}</span>{h.text}</div>)
                  : <p className="hint dp-m0">{T.noHistory}</p>}
              </div>
            )}
          </div>
          <Foot n={n} busy={busy} dirty={dirty} pending={pending} saved={saved} onDiscard={onDiscard} />
        </form>
      )}
      {n === null && (idle ? <div className="dp-tp-idle">{idle}</div> : <div className="dp-tp-empty"><Icon name="tooth" /></div>)}
      {/* зуб не выбран (шторку закрыли), а черновики есть — записать их можно и так */}
      {n === null && pending.length > 0 && (
        <Foot n={n} busy={busy} dirty={false} pending={pending} saved={saved} onDiscard={onDiscard} onSave={onSave} />
      )}
    </div>
  )
}

/* Одна кнопка пишет черновики ВСЕХ зубов. Без черновиков выключена: сервер пишет строку летописи
   на КАЖДУЮ запись, и пустое пересохранение оставляло бы «Dinte N: …» ни о чём. */
function Foot({ n, busy, dirty, pending, saved, onDiscard, onSave }: {
  n: number | null
  busy: boolean
  dirty: boolean
  pending: readonly number[]
  saved: readonly number[] | null
  onDiscard: () => void
  onSave?: () => void
}) {
  const others = pending.filter((x) => x !== n)
  return (
    <div className="dp-tp-sec dp-tp-foot">
      <button className="dp-btn pri" type={onSave ? 'button' : 'submit'} disabled={busy || !pending.length} onClick={onSave}>
        <Icon name="save" /> {pending.length > 1 ? T.saveAll.replace('{n}', String(pending.length)) : T.save}
      </button>
      <div className="dp-tp-status" aria-live="polite">
        {dirty && (
          <>
            <span className="dp-draft">{T.unsaved}</span>
            <button type="button" className="dp-link" onClick={onDiscard}>{T.discard}</button>
          </>
        )}
        {others.length > 0 && (
          <span className="dp-draft dp-tp-also">{dirty ? teethWords(T.also1, T.alsoN, others) : teethWords(T.pend1, T.pendN, others)}</span>
        )}
        {!pending.length && saved?.length ? <span className="dp-saved">{teethWords(T.saved1, T.savedN, saved)}</span> : null}
      </div>
    </div>
  )
}
