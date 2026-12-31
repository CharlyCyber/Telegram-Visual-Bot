"""Recepción de actualizaciones de Telegram por webhook.

En modo webhook el bot no mantiene ninguna conexión de long polling: Telegram
envía cada actualización por HTTPS al servicio. Así el servicio puede dormirse
(Render Free) cuando no hay actividad y despertarse con el siguiente mensaje,
sin necesidad de pings externos que consuman horas gratuitas.
"""
import hmac
import json
import logging

from telegram import Update

logger = logging.getLogger(__name__)

WEBHOOK_PATH = "/telegram-webhook"
SECRET_HEADER = "X-Telegram-Bot-Api-Secret-Token"
MAX_BODY_BYTES = 1_000_000


class WebhookBridge:
    """Valida peticiones de Telegram y encola las actualizaciones en la app."""

    def __init__(self, application, secret: str, loop):
        self.application = application
        self.secret = secret
        self.loop = loop

    def handle(self, headers, body: bytes) -> int:
        """Devuelve el código HTTP a responder a Telegram."""
        provided = headers.get(SECRET_HEADER) or ""
        if not hmac.compare_digest(provided.encode("utf-8"), self.secret.encode("utf-8")):
            logger.warning("Webhook rechazado: secreto no válido")
            return 403
        try:
            data = json.loads(body.decode("utf-8"))
            update = Update.de_json(data, self.application.bot)
        except (ValueError, TypeError, KeyError):
            logger.warning("Webhook rechazado: cuerpo JSON no válido")
            return 400
        if update is None:
            return 400
        try:
            # El servidor HTTP corre en otro hilo: la cola asyncio se toca desde su bucle.
            self.loop.call_soon_threadsafe(self.application.update_queue.put_nowait, update)
        except RuntimeError:
            # Bucle cerrado (apagado en curso): que Telegram reintente más tarde.
            return 503
        return 200
