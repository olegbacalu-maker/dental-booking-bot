// Новая запись: место экрана. Поручения отсюда появятся вместе с ним.
export function mount(root, ctx) {
  ctx.head({ title: ctx.t.N1, sub: ctx.arg?.nume || "" });
}
