/** Геометрия графиков без библиотек — exe живёт без интернета: здесь только числа, разметка и цвета — у компонентов. */

/** Точки спарклайна в координатах viewBox (наружу — `width='100%'`): ряд чисел → `<polyline>`. */
export function sparkPoints(series: number[], h = 26): string {
  if (!series.length) return ''
  const w = 100, pad = 3
  // по своему максимуму, не по общей шкале: на общей одна плитка — линия под потолком, другая — по полу;
  // ряд нулей — ровная линия по полу, а не пустое место
  const top = Math.max(...series) || 1
  const step = w / Math.max(series.length - 1, 1)
  return series
    .map((v, i) => `${(i * step).toFixed(1)},${(h - pad - (h - 2 * pad) * (v / top)).toFixed(1)}`)
    .join(' ')
}
