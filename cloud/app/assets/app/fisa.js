// Фиша: пока имя, телефон и слово о состоянии. Экран фиши встаёт на то же место с тем же `mount`.
const { h, link, phone, say } = await import(document.body.dataset.ui);

export function mount(root, ctx) {
  const p = ctx.patient(ctx.arg), t = ctx.t;
  ctx.head({ title: p?.n || t["V3/2"], sub: p?.nr ? say(t.dosar, { n: p.nr }) : "", back: ctx.back });
  const word = h("p", { role: "status" });
  root.append(h("section", { class: "card gol" }, p?.t && h("b", {}, phone(p.t, ctx.clinic?.prefix)), word), p?.t && link(t.V3, "tel:" + p.t, "", "call"));
  const draw = () => ctx.card("fisa", ctx.arg).then(({ cod }) => { word.textContent = ctx.word(cod, "fisa"); }).catch(() => {});
  draw();
  return { update: (what) => { if (what.some((s) => s.vid === "fisa" && s.pr === String(ctx.arg))) draw(); } };
}
