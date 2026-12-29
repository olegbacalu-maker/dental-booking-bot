// Заявки пациентов: место экрана. Пока `ready` — false, пункта в «Mai mult» нет.
export const ready = false;

export function mount(root, ctx) {
  ctx.head({ title: ctx.t.M1, back: ctx.back });
}
