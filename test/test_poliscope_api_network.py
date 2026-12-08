# coding=utf-8
"""Tests for the QGIS-network-based request layer and PoliscopeAPI.check_key().

Runs without QGIS: if the qgis modules are missing, minimal stubs are
installed. QgsBlockingNetworkRequest is replaced by a fake in both cases,
so no real network access happens.
"""
import importlib.util
import os
import sys
import types
import unittest
from unittest import mock

_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))

# Qt NetworkError values used by the plugin (QNetworkReply.NetworkError)
QT_ERR = dict(
    NoError=0, ConnectionRefusedError=1, RemoteHostClosedError=2,
    HostNotFoundError=3, TimeoutError=4, OperationCanceledError=5,
    SslHandshakeFailedError=6, ProxyConnectionRefusedError=101,
    ProxyConnectionClosedError=102, ProxyNotFoundError=103,
    ProxyTimeoutError=104, ProxyAuthenticationRequiredError=105,
    UnknownProxyError=199,
)


def _install_stubs():
    if importlib.util.find_spec("qgis") is not None:
        return
    qgis = types.ModuleType("qgis")
    core = types.ModuleType("qgis.core")
    pyqt = types.ModuleType("qgis.PyQt")
    qtcore = types.ModuleType("qgis.PyQt.QtCore")
    qtnet = types.ModuleType("qgis.PyQt.QtNetwork")

    class Qgis:
        Info, Warning = 0, 1

    class QgsMessageLog:
        @staticmethod
        def logMessage(*a, **k):
            pass

    class _Any:
        def __init__(self, *a, **k):
            pass

    core.Qgis = Qgis
    core.QgsMessageLog = QgsMessageLog
    core.QgsNetworkAccessManager = _Any
    core.QgsBlockingNetworkRequest = _Any

    class QUrl:
        FullyEncoded, TolerantMode = 0, 1

        def __init__(self, s=""):
            self.s, self.q = s, ""

        def setQuery(self, q, mode=None):
            self.q = q

    class QUrlQuery:
        def __init__(self):
            self.items = []

        def addQueryItem(self, k, v):
            self.items.append((k, v))

        def toString(self, fmt=None):
            return "&".join(f"{k}={v}" for k, v in self.items)

    class QByteArray(bytes):
        pass

    qtcore.QUrl, qtcore.QUrlQuery, qtcore.QByteArray = QUrl, QUrlQuery, QByteArray

    class QNetworkRequest:
        HttpStatusCodeAttribute, ContentTypeHeader = 0, 1

        def __init__(self, url=None):
            self.url, self.headers = url, {}

        def setRawHeader(self, k, v):
            self.headers[k] = v

        def rawHeader(self, k):
            return self.headers.get(k, b"")

        def setHeader(self, k, v):
            self.headers[k] = v

    class QNetworkReply:
        pass

    for name, val in QT_ERR.items():
        setattr(QNetworkReply, name, val)
    qtnet.QNetworkRequest, qtnet.QNetworkReply = QNetworkRequest, QNetworkReply

    sys.modules.update({
        "qgis": qgis, "qgis.core": core, "qgis.PyQt": pyqt,
        "qgis.PyQt.QtCore": qtcore, "qgis.PyQt.QtNetwork": qtnet})


_install_stubs()
_spec = importlib.util.spec_from_file_location(
    "poliscopeAPI_under_test", os.path.join(_ROOT, "api", "poliscopeAPI.py"))
api_mod = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(api_mod)


class FakeReply:
    def __init__(self, status=None, content=b"", error=0, error_string=""):
        self._status, self._content = status, content
        self._error, self._error_string = error, error_string

    def attribute(self, _code):
        return self._status

    def content(self):
        return self._content

    def error(self):
        return self._error

    def errorString(self):
        return self._error_string


def fake_blocking(reply, calls=None):
    """Return a QgsBlockingNetworkRequest replacement yielding `reply`."""
    class Fake:
        def get(self, request, force=False, feedback=None):
            if calls is not None:
                calls.append(("GET", request))
            return 0

        def post(self, request, data, feedback=None):
            if calls is not None:
                calls.append(("POST", request))
            return 0

        def deleteResource(self, request, feedback=None):
            if calls is not None:
                calls.append(("DELETE", request))
            return 0

        def reply(self):
            return reply

        def errorMessage(self):
            return "blocking error"
    return Fake


class CheckKeyTest(unittest.TestCase):
    def _check(self, reply):
        with mock.patch.object(api_mod, "QgsBlockingNetworkRequest", fake_blocking(reply)):
            return api_mod.PoliscopeAPI("key").check_key()

    def test_ok(self):
        self.assertEqual(self._check(FakeReply(200, b'{"data": []}')), "ok")

    def test_invalid(self):
        for status in (401, 403):
            self.assertEqual(self._check(FakeReply(status, b"{}", 204)), "invalid")

    def test_tls(self):
        self.assertEqual(
            self._check(FakeReply(None, b"", QT_ERR["SslHandshakeFailedError"], "ssl")), "tls")

    def test_proxy_errors(self):
        for name in ("ProxyConnectionRefusedError", "ProxyNotFoundError",
                     "ProxyTimeoutError", "ProxyAuthenticationRequiredError"):
            with self.subTest(name):
                self.assertEqual(self._check(FakeReply(None, b"", QT_ERR[name])), "proxy")

    def test_proxy_http_407(self):
        self.assertEqual(
            self._check(FakeReply(407, b"", QT_ERR["ProxyAuthenticationRequiredError"])), "proxy")
        self.assertEqual(self._check(FakeReply(407, b"", 0)), "proxy")

    def test_unreachable(self):
        for reply in (
            FakeReply(None, b"", QT_ERR["TimeoutError"]),
            FakeReply(None, b"", QT_ERR["HostNotFoundError"]),
            FakeReply(None, b"", QT_ERR["ConnectionRefusedError"]),
            FakeReply(500, b"oops", 0),
            FakeReply(503, b"", 0),
        ):
            self.assertEqual(self._check(reply), "unreachable")

    def test_logs_qt_code_status_and_text(self):
        reply = FakeReply(None, b"", QT_ERR["ProxyTimeoutError"], "proxy timed out")
        with mock.patch.object(api_mod, "QgsBlockingNetworkRequest", fake_blocking(reply)), \
                mock.patch.object(api_mod.QgsMessageLog, "logMessage") as log:
            api_mod.PoliscopeAPI("key").check_key()
        msg, tag = log.call_args[0][0], log.call_args[0][1]
        self.assertEqual(tag, "Poliscope")
        self.assertIn(f"Qt-Fehlercode={QT_ERR['ProxyTimeoutError']}", msg)
        self.assertIn("HTTP-Status=0", msg)
        self.assertIn("proxy timed out", msg)


class RequestTest(unittest.TestCase):
    def test_headers_and_get(self):
        calls = []
        reply = FakeReply(200, b'{"data": {"x": 1}}')
        with mock.patch.object(api_mod, "QgsBlockingNetworkRequest", fake_blocking(reply, calls)):
            resp = api_mod.PoliscopeAPI("secret")._request("GET", "/x", params={"a": 1})
        method, request = calls[0]
        self.assertEqual(method, "GET")
        self.assertEqual(bytes(request.rawHeader(b"Authorization")), b"Bearer secret")
        self.assertEqual(bytes(request.rawHeader(b"x-client")), b"qgis-plugin")
        self.assertEqual(resp.json(), {"data": {"x": 1}})
        self.assertEqual(resp.status_code, 200)

    def test_post_delete_and_binary(self):
        calls = []
        payload = bytes(range(256))
        with mock.patch.object(api_mod, "QgsBlockingNetworkRequest",
                               fake_blocking(FakeReply(204, payload), calls)):
            api = api_mod.PoliscopeAPI("k")
            self.assertTrue(api.mark_focusregion_visited("1"))
            self.assertTrue(api.remove_bookmarked_meeting("2"))
            self.assertEqual(api._request("GET", "/files/1/content").content, payload)
        self.assertEqual([c[0] for c in calls[:2]], ["POST", "DELETE"])

    def test_public_method_returns_none_on_error(self):
        with mock.patch.object(api_mod, "QgsBlockingNetworkRequest",
                               fake_blocking(FakeReply(None, b"", QT_ERR["TimeoutError"]))):
            self.assertEqual(api_mod.PoliscopeAPI("k").get_focusregions(), (None, None))

    def test_health_envelope(self):
        body = b'{"data": {"minCompatibleClientVersions": {"qgis-plugin": "2.1.0"}}, "meta": {}}'
        with mock.patch.object(api_mod, "QgsBlockingNetworkRequest",
                               fake_blocking(FakeReply(200, body))):
            self.assertEqual(api_mod.PoliscopeAPI("k").get_qgis_plugin_version(), "2.1.0")

    def test_connection_error_logs_qt_details(self):
        reply = FakeReply(None, b"", QT_ERR["ProxyConnectionRefusedError"], "refused by proxy")
        with mock.patch.object(api_mod, "QgsBlockingNetworkRequest", fake_blocking(reply)), \
                mock.patch.object(api_mod.QgsMessageLog, "logMessage") as log:
            api_mod.PoliscopeAPI("k").search("Windpark")
        messages = [c[0][0] for c in log.call_args_list]
        self.assertTrue(any(
            "GET /search" in m and f"Qt-Fehlercode={QT_ERR['ProxyConnectionRefusedError']}" in m
            and "refused by proxy" in m for m in messages), messages)
        self.assertTrue(all(c[0][1] == "Poliscope" for c in log.call_args_list))

    def test_silent_call_does_not_log(self):
        reply = FakeReply(None, b"", QT_ERR["HostNotFoundError"], "no host")
        with mock.patch.object(api_mod, "QgsBlockingNetworkRequest", fake_blocking(reply)), \
                mock.patch.object(api_mod.QgsMessageLog, "logMessage") as log:
            self.assertEqual(api_mod.PoliscopeAPI("k").list_entities(silent=True), (None, None))
        log.assert_not_called()

    def test_success_does_not_log(self):
        with mock.patch.object(api_mod, "QgsBlockingNetworkRequest",
                               fake_blocking(FakeReply(204, b""))), \
                mock.patch.object(api_mod.QgsMessageLog, "logMessage") as log:
            self.assertTrue(api_mod.PoliscopeAPI("k").add_bookmarked_meeting("1"))
        log.assert_not_called()


if __name__ == "__main__":
    unittest.main()
