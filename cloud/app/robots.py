"""Ни один ответ облака — в выдачу: заголовок `X-Robots-Tag` на каждом ответе, а не `Disallow: /` в robots.txt."""
# robots.txt закрывает обход, а не индекс: адрес со ссылкой с сайта Google проиндексирует голым, запрета не прочтя;
# обёртка — ASGI, не BaseHTTPMiddleware: та переупаковывает ответ
from __future__ import annotations

TXT = "User-agent: *\nAllow: /\n"

_NAME = b"x-robots-tag"
_VALUE = b"noindex, nofollow"


class NoIndex:
    """Дописывает `X-Robots-Tag: noindex, nofollow` к каждому HTTP-ответу
    приложения; свой такой заголовок у маршрута заменяется — значение одно."""

    def __init__(self, app):
        self.app = app

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return

        async def send_tagged(message):
            if message["type"] == "http.response.start":
                headers = [h for h in message.get("headers", []) if h[0].lower() != _NAME]
                headers.append((_NAME, _VALUE))
                message = {**message, "headers": headers}
            await send(message)

        await self.app(scope, receive, send_tagged)
