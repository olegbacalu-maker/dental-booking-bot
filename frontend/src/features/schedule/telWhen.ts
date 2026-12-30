import { shift } from '../../utils/date'
import { dayShort } from './when'

/* Время строки «с телефона»: сервер шлёт стену клиники («2026-12-30T10:30»), день словом считает экран. */

export const clockOf = (wall: string): string => wall.slice(11, 16)

/** «azi», «ieri», «mâine», дальше — «joi, 14.01». */
export function dayOf(wall: string, today: string): string {
  const d = wall.slice(0, 10)
  if (d === today) return 'azi'
  if (d === shift(today, -1)) return 'ieri'
  if (d === shift(today, 1)) return 'mâine'
  return dayShort(d)
}

export const whenWall = (wall: string, today: string): string => (wall ? `${dayOf(wall, today)}, ${clockOf(wall)}` : '')
