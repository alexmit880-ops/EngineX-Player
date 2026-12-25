"""Пункт 6: управление с телефона (QR) и Listen Together по локальной сети.

Acceptance: сервер на localhost реально отвечает по HTTP; без токена —
403; с токеном — страница пульта и JSON-состояние; команды пульта
(do/pause/next/volume) доходят до обработчика; гости могут предложить
трек в jam-очередь и проголосовать за пропуск.
"""

import json
import types
import urllib.error
import urllib.request

import main


def _get(url):
    with urllib.request.urlopen(url, timeout=5) as resp:
        return resp.status, resp.read().decode("utf-8"), resp.headers.get_content_type()


def _post(url, payload):
    req = urllib.request.Request(
        url,
        data=json.dumps(payload).encode("utf-8"),
        headers={"Content-Type": "application/json"},
        method="POST",
    )
    with urllib.request.urlopen(req, timeout=5) as resp:
        return resp.status, json.loads(resp.read().decode("utf-8"))


def _server():
    session = main.RemoteSession(token="test-token-123")
    session.set_state(
        {
            "now": {"title": "Song", "artists": "Artist", "video_id": "abc"},
            "playing": True,
            "volume": 70,
        }
    )
    commands = []
    server = main.PhoneRemoteServer(
        session,
        on_command=lambda action, payload: (
            commands.append((action, payload)) or {"ok": True}
        ),
        host="127.0.0.1",
        port=0,
    )
    server.start()
    return session, commands, server


# --- сессия/токены ---


def test_remote_token_generated_and_checked():
    token = main.make_remote_token()
    assert len(token) >= 12
    assert main.remote_authorized(token, token) is True
    assert main.remote_authorized(token, "wrong") is False
    assert main.remote_authorized(token, "") is False
    assert main.remote_authorized("", token) is False


def test_lan_ipv4_addresses_include_loopback():
    addrs = main.lan_ipv4_addresses()
    assert "127.0.0.1" in addrs
    assert all(isinstance(a, str) and a for a in addrs)


def test_extract_youtube_video_id_from_link_and_bare():
    assert main.extract_youtube_video_id("dQw4w9WgXcQ") == "dQw4w9WgXcQ"
    assert (
        main.extract_youtube_video_id(
            "https://www.youtube.com/watch?v=dQw4w9WgXcQ&t=10"
        )
        == "dQw4w9WgXcQ"
    )
    assert (
        main.extract_youtube_video_id("https://youtu.be/dQw4w9WgXcQ") == "dQw4w9WgXcQ"
    )
    assert main.extract_youtube_video_id("мусор без ссылки") == ""


# --- jam-очередь и голосование ---


def test_jam_propose_queue_and_pop_next():
    session = main.RemoteSession(token="t")
    guest = session.join("Маша")
    gid = guest["guest_id"]
    assert session.propose(gid, {"video_id": "vid1", "title": "One"}) is not None
    assert session.propose(gid, {"video_id": ""}) is None  # без id не принимаем
    assert session.propose("unknown-guest", {"video_id": "x"}) is None
    queue = session.jam_queue()
    assert [item["video_id"] for item in queue] == ["vid1"]
    assert queue[0]["added_by"] == "Маша"
    nxt = session.pop_next_jam()
    assert nxt["video_id"] == "vid1"
    assert session.jam_queue() == []


def test_vote_skip_needs_majority_of_guests():
    session = main.RemoteSession(token="t")
    g1 = session.join("A")["guest_id"]
    g2 = session.join("B")["guest_id"]
    g3 = session.join("C")["guest_id"]
    first = session.vote_skip(g1)
    assert first["passed"] is False  # 1 из 3 — мало
    second = session.vote_skip(g2)
    assert second["votes"] == 2
    assert second["passed"] is True  # 2 из 3 — большинство
    # повторный голос того же гостя не накручивает счётчик
    again = session.vote_skip(g1)
    assert again["votes"] == 2
    assert session.vote_skip(g3)["votes"] == 3


def test_session_state_snapshot_merges_host_and_jam():
    session = main.RemoteSession(token="t")
    session.set_state({"now": {"title": "Now"}, "playing": False, "volume": 10})
    guest = session.join("Гость")
    session.propose(guest["guest_id"], {"video_id": "v1"})
    snap = session.state_snapshot()
    assert snap["now"]["title"] == "Now"
    assert snap["guests"] == ["Гость"]
    assert snap["jam"][0]["video_id"] == "v1"


# --- реальный HTTP ---


def test_remote_server_serves_page_only_with_token():
    _session, _commands, server = _server()
    try:
        url = server.url_for()
        assert url.startswith("http://127.0.0.1:")
        assert f"?t=test-token-123" in url

        try:
            _get(server.url_for().split("?")[0])
            raise AssertionError("без токена должен быть 403")
        except urllib.error.HTTPError as exc:
            assert exc.code == 403

        status, body, ctype = _get(url)
        assert status == 200
        assert ctype == "text/html"
        assert "EngineX" in body  # пульт, а не заглушка
    finally:
        server.stop()


def test_remote_page_js_sends_token_to_api():
    # страница без токена в запросах получала 403: состояние вечно «Загрузка…»
    _session, _commands, server = _server()
    try:
        _status, body, _ctype = _get(server.url_for())
        assert "URLSearchParams" in body
        assert "api/state?t=" in body
        assert "api/command?t=" in body
        assert "X-Remote-Token" in body
    finally:
        server.stop()


def test_remote_server_state_and_commands_over_http():
    _session, commands, server = _server()
    try:
        base = server.url_for().split("?")[0]
        status, body, _ctype = _get(base + "/api/state?t=test-token-123")
        assert status == 200
        state = json.loads(body)
        assert state["now"]["title"] == "Song"
        assert state["playing"] is True
        assert state["volume"] == 70

        status, reply = _post(
            base + "/api/command?t=test-token-123",
            {"action": "next"},
        )
        assert status == 200 and reply["ok"] is True
        assert commands == [("next", {})]

        status, reply = _post(
            base + "/api/command?t=test-token-123",
            {"action": "volume", "value": 42},
        )
        assert reply["ok"] is True
        assert commands[-1] == ("volume", {"value": 42})

        try:
            _post(base + "/api/command?t=bad", {"action": "next"})
            raise AssertionError("чужой токен должен быть отклонён")
        except urllib.error.HTTPError as exc:
            assert exc.code == 403
    finally:
        server.stop()


def test_remote_server_jam_flow_over_http():
    session, _commands, server = _server()
    try:
        base = server.url_for().split("?")[0]
        status, reply = _post(
            base + "/api/command?t=test-token-123",
            {"action": "join", "name": "Дима"},
        )
        assert status == 200 and reply["ok"] is True
        gid = reply["guest_id"]

        status, reply = _post(
            base + "/api/command?t=test-token-123",
            {
                "action": "propose",
                "guest_id": gid,
                "url": "https://youtu.be/dQw4w9WgXcQ",
                "title": "Rick",
            },
        )
        assert reply["ok"] is True
        assert session.jam_queue()[0]["video_id"] == "dQw4w9WgXcQ"

        status, reply = _post(
            base + "/api/command?t=test-token-123",
            {"action": "vote_skip", "guest_id": gid},
        )
        assert reply["ok"] is True
        # один гость = он и есть большинство
        assert reply["passed"] is True
    finally:
        server.stop()


# --- библиотека на телефоне: любимое, текущий список, поиск ---


def test_session_library_snapshot_and_search_results():
    session = main.RemoteSession(token="t")
    session.set_library(
        favorites=[{"video_id": "f1", "title": "Fav", "artists": "A"}],
        context=[{"video_id": "c1", "title": "Ctx", "artists": "B"}],
    )
    session.set_search_results([{"video_id": "s1", "title": "Found", "artists": "C"}])
    snap = session.state_snapshot()
    assert snap["favorites"][0]["video_id"] == "f1"
    assert snap["context"][0]["video_id"] == "c1"
    assert snap["search_results"][0]["title"] == "Found"


def test_remote_server_forwards_play_and_search_commands():
    _session, commands, server = _server()
    try:
        base = server.url_for().split("?")[0]
        status, reply = _post(
            base + "/api/command?t=test-token-123",
            {"action": "play", "video_id": "abc123"},
        )
        assert status == 200 and reply["ok"] is True
        status, reply = _post(
            base + "/api/command?t=test-token-123",
            {"action": "search", "query": "daft punk"},
        )
        assert reply["ok"] is True
        assert ("play", {"video_id": "abc123"}) in commands
        assert ("search", {"query": "daft punk"}) in commands
    finally:
        server.stop()


def test_remote_page_has_library_search_and_volume_buttons():
    _session, _commands, server = _server()
    try:
        _status, body, _ctype = _get(server.url_for())
        assert "search" in body.lower()
        assert "favorites" in body.lower() or "любим" in body.lower()
        assert "volume_step" in body  # кнопки громкости, не только ползунок
        assert "oninput" in body
    finally:
        server.stop()


class _FakePlayer:
    def __init__(self):
        self.volume = None

    def set_volume(self, value):
        self.volume = value


def test_handle_remote_command_volume_reaches_player():
    scr = types.SimpleNamespace(
        _volume=80,
        player=_FakePlayer(),
        _lyrics_screen=None,
    )
    for name in ("_set_main_volume", "_handle_remote_command"):
        fn = getattr(main.MusicWidget, name, None)
        assert fn is not None, name
        setattr(scr, name, types.MethodType(fn, scr))
    scr._handle_remote_command("volume", {"value": 42})
    assert scr._volume == 42
    assert scr.player.volume == 42
    scr._handle_remote_command("volume_step", {"delta": -10})
    assert scr._volume == 32
    assert scr.player.volume == 32


# --- QR и диалог ---


def test_render_qr_pixmap_for_remote_url():
    from PyQt6.QtWidgets import QApplication

    _app = QApplication.instance() or QApplication([])
    pixmap = main.render_qr_pixmap("http://192.168.1.5:8765/?t=test-token-123")
    assert pixmap is not None
    assert pixmap.width() > 0 and pixmap.height() > 0


def test_phone_remote_dialog_shows_url_and_guests():
    from PyQt6.QtWidgets import QApplication

    _app = QApplication.instance() or QApplication([])
    session = main.RemoteSession(token="test-token-123")
    session.join("Аня")
    dlg = main.PhoneRemoteDialog(["http://192.168.1.5:8765/?t=test-token-123"], session)
    assert "192.168.1.5" in dlg.lbl_url.text()
    assert "Аня" in dlg.lbl_guests.text()
    assert dlg.btn_stop is not None
    dlg.close()
