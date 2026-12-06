/** Подсказка-состояние сервера в модели экрана: слова и тон — сервера; стоит, пока есть, — это не `Toast`. */
export interface ServerNotice {
  code: string
  tone: string
  text: string
}

/** Та же подсказка строкой в ряду кнопок (выгрузка только с этого ПК): баннер висел бы у второго ПК весь день. */
export function NoticeInline({ n }: { n?: ServerNotice | null | undefined }) {
  if (!n || !n.text) return null
  return <small className="dp-muted" role="note" data-code={n.code}>{n.text}</small>
}

export function Notice({ n }: { n?: ServerNotice | null | undefined }) {
  if (!n || !n.text) return null
  return (
    <div className={`banner ${n.tone}`} role={n.tone === 'err' ? 'alert' : 'status'}
      data-code={n.code}>
      {n.text}
    </div>
  )
}
