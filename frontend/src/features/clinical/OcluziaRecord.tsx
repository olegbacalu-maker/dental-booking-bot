import { AppLink } from '../../components/AppLink'
import { Icon } from '../../components/Icon'
import type { ApiError } from '../../types/api'
import type { TouchedBody } from '../../utils/touched'
import type { OdontogramOcluzie } from './chart'

/* Прикус только для чтения: форме нужны словари фиши, а GET фиши — открытие («Fișa deschisă» по
   закону 195), тянуть его ради формы здесь нельзя. Никаких слов о норме: пусто — «не записано». */

/** Запись прикуса из панели; отказ возвращается — форма подсвечивает поле. */
export type OclSave = (fields: TouchedBody) => Promise<ApiError | null>

const T = {
  title: 'Ocluzia',
  none: 'neînregistrată',
  edit: 'Editează în fișă',
  add: 'Completează în fișă',
} as const

export function OcluziaRecord({ pid, oc }: { pid: number; oc: OdontogramOcluzie }) {
  return (
    <div className="fcard dp-ocl-rec" id="ocluzia">
      <h3>{T.title} {!oc.recorded && <span className="pill grey">{T.none}</span>}</h3>
      {oc.recorded && oc.summary && <p className="ocsum">{oc.summary}</p>}
      <AppLink className="dp-ocl-go" href={`/admin/patient/${pid}?tab=odonto`}>
        <Icon name="pen" /> {oc.recorded ? T.edit : T.add}
      </AppLink>
    </div>
  )
}
