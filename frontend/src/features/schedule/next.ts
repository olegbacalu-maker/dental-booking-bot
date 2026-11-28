import { api } from '../../services/api'
import type { PickRow } from './PatientPick'

/* Подсказки окна визита, которые оно спрашивает само при открытии: блок
   следующего визита у завершённой записи и текст напоминания для WhatsApp у
   будущей. В блоке живого канала их нет: дни-цели считаются от «сегодня», а
   тело канала обязано быть неподвижным при неизменных данных. */

/** Слово сервера с тоном (`msg_view`): экран печатает `text` и красит по `tone`. */
export interface Word {
  code: string
  tone: string
  text: string
}

export interface NextTarget {
  weeks: number
  date: string
  /** подпись под кнопкой — «sâ 12.12» */
  label: string
}

/** Ближайшая будущая активная запись пациента. `mine` — видна ли она в журнале вошедшего. */
export interface NextBooked {
  id: number
  date: string
  when: string
  doctor: string
  mine: boolean
}

export interface NextModel {
  doctor: { dk: string; name: string }
  dur: number
  service: string
  person: PickRow
  targets: NextTarget[]
  booked: NextBooked | null
  /** почему быстрых кнопок нет (врач в отпуске, чужой журнал); `null` — есть */
  blocked: Word | null
}

/** Место для окна записи. `note` — строка над формой кусками: `b` — выделить. */
export interface NextPlace {
  date: string
  time: string
  found: boolean
  shifted: boolean
  note: { t: string; b: boolean }[]
}

/** Что окно визита отдаёт экрану по нажатию кнопки блока. */
export interface NextAsk {
  id: number
  model: NextModel
  place: NextPlace
}

export interface WaText {
  text: string
  lang: string
}

/** «Сообщение уйдёт без адреса клиники» — слово сервера В КАРТОЧКЕ визита (`visits.call_fields`), а не в
 *  ответе о тексте: окно знает его в момент открытия и рисует строку с первого кадра. Придя кадром
 *  позже, строка подращивала окно под рукой. Ключа нет — адрес есть или кнопки у записи нет. */
export interface WaHint {
  wa_warn?: string
}

const sig = (signal?: AbortSignal) => (signal ? { signal } : {})

export const next = {
  model: (id: number, signal?: AbortSignal) =>
    api.get<NextModel>(`/schedule/appointments/${id}/next`, sig(signal)),

  /** `weeks` = 0 — «altă dată…»: места сервер не ищет. */
  place: (id: number, weeks: number) =>
    api.get<NextPlace>(`/schedule/appointments/${id}/next/place?weeks=${weeks}`),

  wa: (id: number, signal?: AbortSignal) =>
    api.get<WaText>(`/schedule/appointments/${id}/wa`, sig(signal)),
}

/** Скопировать текст в буфер; `false` — не вышло, и сказать об этом обязан зовущий.
 *
 *  `navigator.clipboard` есть только на `127.0.0.1` и https. Второй компьютер
 *  клиники открывает программу по адресу сети (`http://192.168…`), и там его
 *  нет вовсе — отсюда запасной путь: скрытое поле и `execCommand('copy')`.
 *  ⚠️ Поле ставится ВНУТРЬ `host`: под открытым модальным окном всё, что вне
 *  него, инертно — поле в `body` не получило бы фокус, и копировалась бы пустота. */
export async function copyText(text: string, host: HTMLElement = document.body): Promise<boolean> {
  if (navigator.clipboard) {
    try {
      await navigator.clipboard.writeText(text)
      return true
    } catch {
      /* отказ браузера (нет фокуса, запрет) — пробуем запасной путь */
    }
  }
  const area = document.createElement('textarea')
  area.value = text
  area.readOnly = true
  area.setAttribute('aria-hidden', 'true')
  area.style.cssText = 'position:fixed;top:0;left:0;width:1px;height:1px;opacity:0;pointer-events:none'
  const back = document.activeElement instanceof HTMLElement ? document.activeElement : null
  host.append(area)
  try {
    area.focus()
    area.select()
    return typeof document.execCommand === 'function' && document.execCommand('copy')
  } catch {
    return false
  } finally {
    area.remove()
    back?.focus()
  }
}
