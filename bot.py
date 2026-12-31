"""Punto de entrada. La lógica está organizada en el paquete visualbot."""
import asyncio
import logging
import signal

from telegram import Update
from telegram.ext import (ApplicationBuilder, CommandHandler, MessageHandler,
                          filters, ConversationHandler)
from visualbot.config import (BOT_TOKEN, TMDB_API_KEY, CHAT_ID, SELECCIONANDO, SELECCIONANDO_TEMPORADA,
                              PUBLIC_URL, WEBHOOK_MODE, WEBHOOK_SECRET)
from visualbot.logging_setup import configure_logging
from visualbot.network import initialize_http, shutdown_http
from visualbot.errors import handle_error
from visualbot.handlers import start, cancel, handle_message, select_option, select_season, diagnostico
from visualbot.health import _start_health_server, _start_self_ping
from visualbot.webhook import WEBHOOK_PATH, WebhookBridge
# Compatibilidad con los imports públicos anteriores.
from visualbot.spam import is_spam_message
from visualbot.formatting import (esc, get_genre_emojis, get_keyword_emojis,
                                  get_synopsis_with_emojis, get_dynamic_closing)
from visualbot.providers import (search_tmdb_and_show_options, search_tvmaze,
                                 search_omdb, publish_tmdb_item)

configure_logging()
logger = logging.getLogger(__name__)


async def _wait_or_stop(stop: asyncio.Event, seconds: float) -> None:
    try:
        await asyncio.wait_for(stop.wait(), timeout=seconds)
    except asyncio.TimeoutError:
        pass


async def _run_webhook(app, server, base_url: str, secret: str) -> None:
    """Ejecuta la app recibiendo actualizaciones por webhook hasta SIGTERM/SIGINT.

    Cada paso de arranque reintenta si Telegram no responde: el proceso no debe
    morir por un fallo de red transitorio.
    """
    loop = asyncio.get_running_loop()
    stop = asyncio.Event()
    for sig in (signal.SIGTERM, signal.SIGINT):
        try:
            loop.add_signal_handler(sig, stop.set)
        except (NotImplementedError, RuntimeError):
            pass

    initialized = started = False
    try:
        while not stop.is_set():
            try:
                await app.initialize()
                initialized = True
                break
            except Exception as exc:  # noqa: BLE001
                logger.warning("No se pudo inicializar el bot (%s); reintento en 10 s", exc)
                await _wait_or_stop(stop, 10)
        if initialized:
            if app.post_init:
                await app.post_init(app)
            await app.start()
            started = True
        while initialized and not stop.is_set():
            try:
                await app.bot.set_webhook(
                    url=base_url + WEBHOOK_PATH,
                    secret_token=secret,
                    allowed_updates=Update.ALL_TYPES,
                )
                break
            except Exception as exc:  # noqa: BLE001
                logger.warning("No se pudo registrar el webhook (%s); reintento en 10 s", exc)
                await _wait_or_stop(stop, 10)
        if started and not stop.is_set():
            server.webhook = WebhookBridge(app, secret, loop)
            server.webhook_ready = True
            logger.info("Webhook activo en %s%s", base_url, WEBHOOK_PATH)
            await stop.wait()
    finally:
        server.webhook_ready = False
        server.webhook = None
        # El webhook NO se borra al apagar: Telegram conserva las actualizaciones
        # pendientes mientras el servicio está dormido o reiniciándose.
        if started:
            await app.stop()
        if initialized:
            await app.shutdown()
            if app.post_shutdown:
                await app.post_shutdown(app)


def main() -> None:
    """Inicia el bot."""
    if not all([BOT_TOKEN, TMDB_API_KEY, CHAT_ID]):
        logger.critical(
            "Faltan variables de entorno críticas (BOT_TOKEN, TMDB_API_KEY, GROUP_CHAT_ID). El bot no puede iniciar."
        )
        raise SystemExit(1)

    app = (ApplicationBuilder().token(BOT_TOKEN)
           .post_init(initialize_http).post_shutdown(shutdown_http).build())
    app.add_error_handler(handle_error)

    conv_handler = ConversationHandler(
        entry_points=[
            CommandHandler('start', start),
            MessageHandler(filters.TEXT & ~filters.COMMAND, handle_message)
        ],
        states={
            SELECCIONANDO:
            [MessageHandler(filters.Regex(r'^\d+$'), select_option)],
            SELECCIONANDO_TEMPORADA:
            [MessageHandler(filters.TEXT & ~filters.COMMAND, select_season)]
        },
        fallbacks=[
            CommandHandler('start', start),
            CommandHandler('cancel', cancel)
        ])

    app.add_handler(CommandHandler('diagnostico', diagnostico))
    app.add_handler(conv_handler)

    server, health_thread = _start_health_server(app)
    ping_stop, ping_thread = None, None
    try:
        if WEBHOOK_MODE:
            logger.info("Iniciando bot en modo webhook (%s)", PUBLIC_URL)
            asyncio.run(_run_webhook(app, server, PUBLIC_URL, WEBHOOK_SECRET))
        else:
            ping_stop, ping_thread = _start_self_ping(server.server_port)
            logger.info("Iniciando bot con reconexión automática (long polling)...")
            # Reintentar también durante el arranque si Telegram no está disponible.
            app.run_polling(bootstrap_retries=-1)
    finally:
        if ping_stop is not None:
            ping_stop.set()
        if ping_thread is not None:
            ping_thread.join(timeout=2)
        server.shutdown()
        server.server_close()
        health_thread.join(timeout=5)


if __name__ == '__main__':
    main()
