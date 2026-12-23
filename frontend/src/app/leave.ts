/** Уход со страницы обновляет запись её адреса в кэше: «назад» с листа печати или лицензии браузер берёт HTML оттуда,
 *  не спросив сервер, а там бывает страница прежней версии — переход роутером её не перезаписывает. */
export function freshenOnLeave(): void {
  window.addEventListener('pagehide', () => {
    void fetch(window.location.href, { credentials: 'same-origin', cache: 'reload', redirect: 'manual', keepalive: true })
      .catch(() => { /* движок уже гаснет: обновлять нечего */ })
  })
}
