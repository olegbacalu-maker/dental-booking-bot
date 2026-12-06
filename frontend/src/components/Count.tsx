import { groupThousands, useCountUp } from '../utils/fx'

/** Цифра плитки: истина — `value` (её несёт и `data-count` для проверок); `group` — тысячи на каждом кадре. */
export function Count({ value, live, suffix = '', group = false }:
{ value: number; live: boolean; suffix?: string; group?: boolean }) {
  const shown = useCountUp(value, live)
  return <b data-count={value}>{group ? groupThousands(shown) : shown}{suffix}</b>
}
