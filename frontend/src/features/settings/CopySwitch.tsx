import type { ReactNode } from 'react'
import { AppLink } from '../../components/AppLink'
import { ask } from '../../components/confirm'
import { Icon } from '../../components/Icon'
import { Notice, type ServerNotice } from '../../components/Notice'
import { roForm, type RoForm } from '../../utils/plural'
import { copyReady, IN_ACCOUNT, type CopyState } from './phones'

const T = {
  title: 'Copia pe serverul DentPilot',
  about: 'Programul de aici rămâne cel principal și lucrează și fără internet. Copia este păstrată criptat.',
  account: 'Deschide contul',
  first: 'Se trimite prima copie: {n} din {total} fișe. Puteți lucra în program. Telefoanele se leagă după ce se termină.',
  erasing: 'Copia se șterge de pe server.',
  erased: 'Copia a fost ștearsă de pe server la {zi}, {ora}.',
  checking: 'Se compară cu programul',
  rekey: 'Cheile se schimbă. Telefoanele rămase lucrează mai departe.',
  sent: 'Trimisă la {ora}',
  fresh: 'la zi',
  freshAlone: 'La zi',
  behind: 'Se trimite ce s-a schimbat',
  late: 'așteaptă internetul',
  latePaid: 'așteaptă plata abonamentului',
  same: 'tot atâtea ca în program',
  xray: 'Radiografiile: nu',
  xrayWhy: 'rămân doar în clinică',
  last: 'Ultima trimitere: {zi}, {ora}.',
  lastAuto: 'Se trimite singură când calculatorul are internet.',
  check: 'Verifică copia',
  keys: 'Schimbă cheile',
  keysAsk: 'Schimbați toate cheile? Copia se criptează din nou și se trimite întreagă. Telefoanele rămân legate.',
  stopTitle: 'Oprirea copiei',
  stopText: 'Telefoanele nu mai deschid nimic, iar copia se șterge de pe server. În program nu se schimbă nimic.',
  stop: 'Oprește și șterge copia',
} as const

const FISE: Record<RoForm, string> = { one: 'o fișă', few: '{n} fișe', many: '{n} de fișe' }
const FAILED: Record<RoForm, string> = {
  one: 'O fișă nu s-a putut trimite. Pe telefon rămâne forma ei dinainte. Scrieți-ne: contact@dentpilot.md.',
  few: '{n} fișe nu s-au putut trimite. Pe telefon rămâne forma lor dinainte. Scrieți-ne: contact@dentpilot.md.',
  many: '{n} de fișe nu s-au putut trimite. Pe telefon rămâne forma lor dinainte. Scrieți-ne: contact@dentpilot.md.',
}
const MISSING: Record<string, string> = {
  zi: 'programările din unele zile',
  cereri: 'cererile pacienților',
  bani: 'banii încasați pe zi',
  clinica: 'datele clinicii (medici, servicii, orar)',
  idx: 'numele noi pentru căutare',
  alte: 'unele modificări recente',
}
const MISSED = 'Nu s-au putut trimite: {ce}. Pe telefon rămâne ce s-a trimis înainte. Scrieți-ne: contact@dentpilot.md.'
/** «a, b și c» — одной формой для любого числа видов. */
const missed = (kinds: string[]) => {
  const all = [...new Set(kinds.map((k) => MISSING[k] ?? MISSING.alte))]
  return MISSED.replace('{ce}', all.length > 1 ? `${all.slice(0, -1).join(', ')} și ${all.at(-1)}` : all.join(''))
}
/** «2 418»: тысячи неразрывным пробелом. */
const nr = (n: number) => String(n).replace(/\B(?=(\d{3})+$)/g, '\u00a0')
const count = (n: number, forms: Record<RoForm, string>) => forms[roForm(n)].replace('{n}', nr(n))

const ROW = { display: 'flex', flexWrap: 'wrap', gap: 10, marginTop: 12 } as const
const TILE = { flex: '1 1 180px', padding: '10px 12px', borderRadius: 'var(--r-ctl)', background: 'var(--fill)' } as const

function Tile({ head, sub }: { head: ReactNode; sub: string }) {
  return <div style={TILE}><b>{head}</b><br /><small className="dp-muted">{sub}</small></div>
}

interface Props {
  copy: CopyState
  /** Менять нельзя: из сети, копию ведёт другой компьютер или действие ещё едет. */
  locked: boolean
  readonly: boolean
  /** Почему сервер не дал включить; стоит, пока не включат. */
  refusal: ServerNotice | null
  account: string | null
  onSwitch: (on: boolean) => void
  onCheck: () => void
  onKeys: () => void
}

/** Копия на сервере: переключатель, правда о её состоянии и ключи. */
export function CopySwitch({ copy, locked, readonly, refusal, account, onSwitch, onCheck, onKeys }: Props) {
  const fresh = copy.stare === 'la_zi' && !copy.late
  const late = readonly ? T.latePaid : T.late
  const said = copy.stale ? null : copy.on ? copy.notice : refusal ?? copy.need

  async function keys() {
    if (await ask({ text: T.keysAsk, ok: T.keys })) onKeys()
  }
  const keysButton = (first: boolean) => (
    <button type="button" className={first ? 'dp-btn pri' : 'dp-btn'} style={{ width: 'auto' }} disabled={locked || readonly} onClick={() => { void keys() }}>
      <Icon name="key" /> {T.keys}
    </button>
  )

  return (
    <div className="pcard dp-bk-top" data-copy={copy.stare}>
      {copy.stale && (
        <>
          <Notice n={copy.notice} />
          <div style={{ ...ROW, margin: '0 0 14px' }}>{keysButton(true)}</div>
        </>
      )}
      <label className="dp-sw dp-bk-sw">
        <span>
          <b><Icon name="layers" /> {T.title}</b>
          <br />
          <small className="dp-muted">{T.about}</small>
        </span>
        <input type="checkbox" role="switch" aria-checked={copy.on} aria-label={T.title} checked={copy.on} disabled={locked || (readonly && !copy.on)}
          onChange={() => { if (copy.on) void stopCopy(() => onSwitch(false)); else onSwitch(true) }} />
      </label>
      {said && (
        <div style={{ marginTop: 12 }}>
          <Notice n={said} />
          {account && IN_ACCOUNT.includes(said.code) && (
            <AppLink href={account} target="_blank" rel="noopener">{T.account}</AppLink>
          )}
        </div>
      )}
      {copy.stare === 'se_sterge' && <p className="dp-bk-last" role="status">{T.erasing}</p>}
      {copy.erased && <p className="dp-bk-last">{T.erased.replace('{zi}', copy.erased.zi).replace('{ora}', copy.erased.ora)}</p>}
      {copy.stare === 'prima' && !readonly && (
        <div role="status">
          <p className="dp-bk-last">{T.first.replace('{n}', nr(copy.fise ?? 0)).replace('{total}', nr(copy.total))}</p>
          <progress max={Math.max(1, copy.total)} value={copy.fise ?? 0} aria-label={T.title} style={{ width: '100%', accentColor: 'var(--teal)' }} />
        </div>
      )}
      {copyReady(copy) && (
        <>
          <div style={ROW}>
            <Tile head={copy.at ? T.sent.replace('{ora}', copy.at.ora) : fresh ? T.freshAlone : copy.late ? late : T.behind}
              sub={!copy.at ? '' : fresh ? T.fresh : copy.late ? late : T.behind} />
            <Tile head={copy.fise === null ? T.checking : count(copy.fise, FISE)} sub={copy.fise === copy.total && !copy.late ? T.same : ''} />
            <Tile head={T.xray} sub={T.xrayWhy} />
          </div>
          {copy.rekey && !readonly && <p className="dp-bk-last" role="status">{T.rekey}</p>}
        </>
      )}
      {copy.on && copy.failed > 0 && <div className="banner warn" style={{ margin: '12px 0 0' }} role="status">{count(copy.failed, FAILED)}</div>}
      {copy.on && copy.missing.length > 0 && <div className="banner warn" style={{ margin: '12px 0 0' }} role="status">{missed(copy.missing)}</div>}
      {copy.on && copy.at && (
        <p className="hint">{T.last.replace('{zi}', copy.at.zi).replace('{ora}', copy.at.ora)}{!readonly && ` ${T.lastAuto}`}</p>
      )}
      {copy.on && (
        <div style={ROW}>
          {copyReady(copy) && (
            <button type="button" className="dp-btn" style={{ width: 'auto' }} disabled={locked || readonly} onClick={onCheck}>
              <Icon name="check" /> {T.check}
            </button>
          )}
          {!copy.stale && keysButton(false)}
        </div>
      )}
    </div>
  )
}

/** Выключение — одним вопросом, откуда бы его ни позвали. */
async function stopCopy(go: () => void) {
  if (await ask({ title: T.stopTitle, text: T.stopText, ok: T.stop, danger: true })) go()
}

/** Карточка «Oprirea copiei» внизу экрана. */
export function CopyStop({ locked, onStop }: { locked: boolean; onStop: () => void }) {
  return (
    <div className="pcard dp-bk-top" style={{ display: 'flex', alignItems: 'center', flexWrap: 'wrap', gap: 12 }}>
      <div style={{ flex: '1 1 320px' }}>
        <h3>{T.stopTitle}</h3>
        <p className="hint" style={{ margin: 0 }}>{T.stopText}</p>
      </div>
      <button type="button" className="dp-btn" style={{ width: 'auto', color: 'var(--red-t)' }} disabled={locked} onClick={() => { void stopCopy(onStop) }}>{T.stop}</button>
    </div>
  )
}
