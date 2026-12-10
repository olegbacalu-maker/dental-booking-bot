import type { IconName } from '../../../components/icons'
import type { ViewName } from './scene'

/* Значок ракурса — один словарь на обе сцены: `Odontogram3D` и `Perio3D`. */
export const VIEW_ICON: Record<ViewName, IconName> = {
  frontal: 'arch-front', sus: 'arch-up', jos: 'arch-down', dreapta: 'arch-right', stanga: 'arch-left',
}
