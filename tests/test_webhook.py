"""Pruebas del modo webhook sin credenciales ni red."""
import asyncio
import http.client
import json
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock

import pytest

import bot
from visualbot.webhook import SECRET_HEADER, WEBHOOK_PATH, WebhookBridge

SECRET = 'test-secret-value'
UPDATE = {'update_id': 1, 'message': {
    'message_id': 7, 'date': 1700000000,
    'chat': {'id': -100123, 'type': 'supergroup', 'title': 'G'},
    'text': 'hola'}}


def _bridge(loop=None):
    app = SimpleNamespace(bot=None, update_queue=Mock())
    loop = loop or Mock()
    return WebhookBridge(app, SECRET, loop), app, loop


def test_bridge_rejects_wrong_or_missing_secret():
    bridge, _, _ = _bridge()
    body = json.dumps(UPDATE).encode()
    assert bridge.handle({SECRET_HEADER: 'nope'}, body) == 403
    assert bridge.handle({}, body) == 403


def test_bridge_rejects_bad_json():
    bridge, _, _ = _bridge()
    assert bridge.handle({SECRET_HEADER: SECRET}, b'not json') == 400


def test_bridge_enqueues_valid_update_thread_safely():
    bridge, app, loop = _bridge()
    status = bridge.handle({SECRET_HEADER: SECRET}, json.dumps(UPDATE).encode())
    assert status == 200
    loop.call_soon_threadsafe.assert_called_once()
    func, update = loop.call_soon_threadsafe.call_args.args
    assert func is app.update_queue.put_nowait
    assert update.update_id == 1
    assert update.message.text == 'hola'


def test_bridge_returns_503_when_loop_closed():
    loop = Mock()
    loop.call_soon_threadsafe.side_effect = RuntimeError('Event loop is closed')
    bridge, _, _ = _bridge(loop)
    assert bridge.handle({SECRET_HEADER: SECRET}, json.dumps(UPDATE).encode()) == 503


@pytest.fixture
def webhook_server(monkeypatch):
    monkeypatch.setenv('PORT', '0')
    app = SimpleNamespace(running=True, updater=None)
    server, thread = bot._start_health_server(app)
    yield server, app
    server.shutdown()
    server.server_close()
    thread.join(timeout=5)


def _post(server, path, body, headers):
    conn = http.client.HTTPConnection('127.0.0.1', server.server_port, timeout=3)
    try:
        conn.request('POST', path, body=body, headers=headers)
        resp = conn.getresponse()
        resp.read()
        return resp.status
    finally:
        conn.close()


def test_post_webhook_end_to_end(webhook_server):
    server, _ = webhook_server
    body = json.dumps(UPDATE).encode()
    headers = {'Content-Type': 'application/json', 'Content-Length': str(len(body))}
    # Sin webhook activo aún: 503 para que Telegram reintente.
    assert _post(server, WEBHOOK_PATH, body, {**headers, SECRET_HEADER: SECRET}) == 503

    loop = Mock()
    server.webhook = WebhookBridge(SimpleNamespace(bot=None, update_queue=Mock()), SECRET, loop)
    assert _post(server, WEBHOOK_PATH, body, {**headers, SECRET_HEADER: 'bad'}) == 403
    assert _post(server, WEBHOOK_PATH, body, {**headers, SECRET_HEADER: SECRET}) == 200
    assert _post(server, '/otra-ruta', body, {**headers, SECRET_HEADER: SECRET}) == 404


def test_health_ready_in_webhook_mode(webhook_server):
    server, app = webhook_server
    conn = http.client.HTTPConnection('127.0.0.1', server.server_port, timeout=2)
    try:
        conn.request('GET', '/health')
        assert conn.getresponse().status == 503
        conn.close()
        server.webhook_ready = True
        conn = http.client.HTTPConnection('127.0.0.1', server.server_port, timeout=2)
        conn.request('GET', '/health')
        assert conn.getresponse().status == 200
    finally:
        conn.close()


def test_run_webhook_registers_and_cleans_up(monkeypatch):
    app = Mock()
    app.initialize = AsyncMock()
    app.start = AsyncMock()
    app.stop = AsyncMock()
    app.shutdown = AsyncMock()
    app.post_init = AsyncMock()
    app.post_shutdown = AsyncMock()
    app.bot.set_webhook = AsyncMock(return_value=True)
    server = SimpleNamespace(webhook=None, webhook_ready=False)

    async def scenario():
        task = asyncio.create_task(bot._run_webhook(app, server, 'https://bot.example.com', SECRET))
        for _ in range(100):
            if server.webhook_ready:
                break
            await asyncio.sleep(0.01)
        assert server.webhook_ready is True
        assert isinstance(server.webhook, WebhookBridge)
        task.cancel()
        with pytest.raises(asyncio.CancelledError):
            await task

    asyncio.run(scenario())
    kwargs = app.bot.set_webhook.call_args.kwargs
    assert kwargs['url'] == 'https://bot.example.com' + WEBHOOK_PATH
    assert kwargs['secret_token'] == SECRET
    app.post_init.assert_awaited_once_with(app)
    app.post_shutdown.assert_awaited_once_with(app)
    app.stop.assert_awaited_once()
    app.shutdown.assert_awaited_once()
    assert server.webhook_ready is False and server.webhook is None


def test_main_uses_webhook_when_public_url(monkeypatch):
    monkeypatch.setattr(bot, 'BOT_TOKEN', 'test-token')
    monkeypatch.setattr(bot, 'TMDB_API_KEY', 'test-key')
    monkeypatch.setattr(bot, 'CHAT_ID', -1001234567890)
    monkeypatch.setattr(bot, 'WEBHOOK_MODE', True)
    monkeypatch.setattr(bot, 'PUBLIC_URL', 'https://bot.example.com')
    app = Mock()
    builder = Mock()
    builder.token.return_value.post_init.return_value.post_shutdown.return_value.build.return_value = app
    monkeypatch.setattr(bot, 'ApplicationBuilder', lambda: builder)
    server, thread = Mock(server_port=10000), Mock()
    monkeypatch.setattr(bot, '_start_health_server', lambda _: (server, thread))
    ping = Mock()
    monkeypatch.setattr(bot, '_start_self_ping', ping)
    calls = []

    async def fake_run(app_, server_, url, secret):
        calls.append((url, secret))

    monkeypatch.setattr(bot, '_run_webhook', fake_run)
    bot.main()
    assert calls == [('https://bot.example.com', bot.WEBHOOK_SECRET)]
    app.run_polling.assert_not_called()
    ping.assert_not_called()
    server.shutdown.assert_called_once_with()


def test_run_webhook_retries_initialize_on_network_error(monkeypatch):
    app = Mock()
    app.initialize = AsyncMock(side_effect=[RuntimeError('network down'), None])
    app.start = AsyncMock()
    app.stop = AsyncMock()
    app.shutdown = AsyncMock()
    app.post_init = None
    app.post_shutdown = None
    app.bot.set_webhook = AsyncMock(return_value=True)
    server = SimpleNamespace(webhook=None, webhook_ready=False)
    monkeypatch.setattr(bot, '_wait_or_stop', AsyncMock())

    async def scenario():
        task = asyncio.create_task(bot._run_webhook(app, server, 'https://bot.example.com', SECRET))
        for _ in range(100):
            if server.webhook_ready:
                break
            await asyncio.sleep(0.01)
        assert server.webhook_ready is True
        task.cancel()
        with pytest.raises(asyncio.CancelledError):
            await task

    asyncio.run(scenario())
    assert app.initialize.await_count == 2
    bot._wait_or_stop.assert_awaited_once()
    app.start.assert_awaited_once()
