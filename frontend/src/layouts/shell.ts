/** Модель оболочки из `data-shell`: права приезжают разрешёнными, скрытый пункт — удобство, а не защита. */

export interface NavItem {
  key: string
  /** Пустая строка — строка без ссылки (пункт-индикатор у того, кому страница закрыта). */
  href: string
  icon: string
  label: string
  /** Индикатор «пакет работает» у SMS: ok | off. */
  dot?: 'ok' | 'off'
  /** Предупреждение вместо точки — треугольник с подсказкой (SMS: осталось мало — правило
   *  «мало SMS» сервера, по штукам: 30 в платном пакете, 10 в пробном). */
  alert?: string
  /** Сколько ждёт человека в разделе (Google Calendar: события к переносу). */
  count?: number
}

export interface Signal {
  shown: boolean
  /** Готовая разметка баннера с сервера; пусто, когда `shown` ложно. */
  html: string
}

export interface ShellModel {
  identity: {
    name: string
    role: string
    role_label: string
    initials: string
    can: { money: boolean; settings: boolean; doctors: boolean; schedule_all: boolean
      /** «Rechemări»: список отзыва — стойка и директор; не прислано — нет. */
      recall?: boolean
      /** Каталог лабораторий: стойка и директор. */
      labs?: boolean
      /** Склад материалов: стойка и директор. */
      stock?: boolean
      /** Шаблоны клиники (консультации и плана): стойка и директор. */
      templates?: boolean
      /** Настройки клиники и справка: директор и, по его выбору, регистратура;
       *  не прислано — как `settings`. */
      clinic?: boolean }
    /** Ключ своего врача, когда журнал сужен до него; пусто — журнал всех или ничей (врач без привязки). */
    doctor: string
  } | null
  /** `logo` — логотип карточки экрана PIN; `logo_topbar` — тот же файл по галочке шапки. */
  clinic: { name: string; mark: string; logo_topbar: string; logo: string }
  runtime: { version: string; tz: string }
  /** «Despre DentPilot» окна Tauri: `data` — настоящая папка клиники, `license_until` — срок лицензии. */
  about: { data: string; license_until: string }
  /** `pin` — вход по PIN-файлу, смена человека без перезагрузки; `backdrop` — фон входа, SVG сервера. */
  entry: { pin: boolean; pin_max: number; backdrop: string }
  nav: { active: string; items: NavItem[]; sync: NavItem[] }
  /** `backup` — копии картотеки не в порядке: копия не удалась или внешняя старше трёх дней; только директору. */
  signals: { license: Signal; tamper: Signal; split: Signal; slot: Signal; setup: Signal; demo: Signal; backup: Signal }
  /** Непрочитанные в колокольчике шапки — число с первого кадра, до опроса `/api/notices`.
   *  Не в `signals`: там только полосы. Не прислано или null — никто не вошёл. */
  notices_unread?: number | null
  frame: {
    /** Заголовок страницы — имя раздела по активному пункту меню: «Pacienți», «Setări». */
    title: string
    /** Метка у заголовка («Beta»), пусто — нет. */
    tag?: string
    sub: string
    /** Навигация раздела, пусто — крошки нет; форма та же, что у `nav.items`: одно понятие — одна форма. */
    crumbs: NavItem[]
    rail: boolean
    /** Плашка ответа после 303 с `?msg=`. */
    msg: string
    /** Знак со словом «DentPilot» — ссылка на сайт; `mark` — SVG сервера; открывать только с target=_blank. */
    site: { href: string; mark: string }
    feedback: { email: string; href: string }
    today: string
  }
}

/** Модель со страницы; `null` — сервер её не положил: экран рисуется один, без каркаса. */
export function readShell(host: HTMLElement): ShellModel | null {
  const raw = host.dataset.shell
  if (!raw) return null
  try {
    return JSON.parse(raw) as ShellModel
  } catch {
    /* не глотаем молча: без модели каркаса не будет, а пустой экран без строки в консоли — худший исход */
    console.error('DentPilot: data-shell не разбирается', raw.slice(0, 200))
    return null
  }
}
