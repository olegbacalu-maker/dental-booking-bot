// Вставляется в КАЖДЫЙ документ WebView программы до его скриптов (контракт § 3); `window.dpShell` получает
// только адрес движка, порт и отправителя сообщения проверяет оболочка (webview.rs).
(function () {
  if (location.protocol !== 'http:' || location.hostname !== '127.0.0.1') return;
  var wv = window.chrome && window.chrome.webview;
  if (!wv || window.dpShell) return;
  var post = wv.postMessage.bind(wv);
  var api = Object.freeze({
    v: 1,
    version: '__DP_SHELL_VERSION__',
    // команда оболочке ('win/zoomin', 'ctx', …) — сообщением, без перехода: `beforeunload` страницы спит;
    // форма — запрос IPC Tauri с чужим ключом: Tauri его молча отбрасывает (webview.rs)
    send: function (path) {
      post(JSON.stringify({ cmd: 'dpShell', callback: 0, error: 0, payload: { path: String(path) },
                            __TAURI_INVOKE_KEY__: 'dpShell' }));
    }
  });
  Object.defineProperty(window, 'dpShell', { value: api, writable: false, configurable: false, enumerable: true });
})();
