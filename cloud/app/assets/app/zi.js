// День: пока только слово о том, лежит ли он на телефоне. Экран дня встаёт на то же место с тем же `mount`.
const { h } = await import(document.body.dataset.ui);

export function mount(root, ctx) {
  const box = h("div", { role: "status" });
  root.append(h("p", { class: "cnt" }, ctx.t.Z1), box);
  const keys = ctx.me.drept.filter((k) => k.startsWith("zi:")), names = new Map((ctx.clinic?.med || []).map((m) => ["zi:" + m.id, m.nume]));
  async function draw() {
    try {
      const got = await Promise.all(keys.map(async (k) => [k, await ctx.card("zi", ctx.today(), k.slice(3))]));
      box.replaceChildren(...got.map(([k, { cod, body }]) => h("article", { class: "card gol" }, h("b", {}, names.get(k) || ""),
        h("p", {}, body?.viz?.length ? String(body.viz.length) : ctx.word(cod || "nu_e", "zi")))));
    } catch { /* экран закрыли замком посреди чтения */ }
  }
  draw();
  return { update: (what) => { if (what.some((s) => s.vid === "zi" || s.vid === "clinica")) draw(); } };
}
