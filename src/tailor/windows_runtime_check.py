"""Explicit release diagnostic for native Qt/TLS deployment, without user UI."""
import json
import os
from pathlib import Path
import sys
from urllib.parse import urlsplit

from PySide6 import QtCore, QtNetwork, QtWidgets
from tailor.version import VERSION, BUILD


def run(directory):
    directory = Path(directory); directory.mkdir(parents=True, exist_ok=True)
    app = QtWidgets.QApplication.instance() or QtWidgets.QApplication(sys.argv[:1])
    from tailor.windows_network import configure_tls
    configure_tls()
    payload = {'version':VERSION,'build':BUILD,'frozen':bool(getattr(sys,'frozen',False)),
        'qt':QtCore.qVersion(),'platform':app.platformName(),
        'tls_backends':QtNetwork.QSslSocket.availableBackends(),
        'tls_active_backend':QtNetwork.QSslSocket.activeBackend(),
        'tls_supported':QtNetwork.QSslSocket.supportsSsl(),
        'screen':{'logical_dpi':app.primaryScreen().logicalDotsPerInch(),
                  'device_pixel_ratio':app.primaryScreen().devicePixelRatio(),
                  'geometry':app.primaryScreen().geometry().getRect()}}
    if endpoint := os.environ.get('CURVE_RUNTIME_ENDPOINT'):
        payload.update(probe_loopback(endpoint))
    (directory/'runtime.json').write_text(json.dumps(payload,ensure_ascii=False,indent=2),encoding='utf-8')
    tls_passed = payload.get('tls_request_passed', payload['tls_supported'])
    return 0 if tls_passed and app.platformName()=='windows' else 1


def probe_loopback(endpoint):
    parsed = urlsplit(endpoint)
    if parsed.scheme != 'https' or parsed.hostname not in ('127.0.0.1', 'localhost', '::1'):
        raise ValueError('The runtime TLS endpoint must be a local HTTPS address.')
    manager = QtNetwork.QNetworkAccessManager()
    request = QtNetwork.QNetworkRequest(QtCore.QUrl(endpoint))
    if os.environ.get('CURVE_RUNTIME_CA'):
        certificates = QtNetwork.QSslCertificate.fromPath(os.environ['CURVE_RUNTIME_CA'])
        assert certificates
        ssl = request.sslConfiguration()
        ssl.setCaCertificates(certificates)
        request.setSslConfiguration(ssl)
    request.setRawHeader(b'User-Agent', ('CurvePlot/' + VERSION).encode())
    request.setTransferTimeout(10000)
    request.setAttribute(QtNetwork.QNetworkRequest.RedirectPolicyAttribute,
                         QtNetwork.QNetworkRequest.SameOriginRedirectPolicy)
    loop = QtCore.QEventLoop()
    reply = manager.get(request)
    reply.setReadBufferSize(1024 * 1024 + 1)
    ssl_errors = []
    reply.sslErrors.connect(lambda errors: ssl_errors.extend(e.errorString() for e in errors))
    reply.finished.connect(loop.quit)
    deadline = QtCore.QTimer()
    deadline.setSingleShot(True)
    deadline.timeout.connect(reply.abort)
    deadline.start(12000)
    loop.exec()
    deadline.stop()
    code = reply.attribute(QtNetwork.QNetworkRequest.HttpStatusCodeAttribute)
    payload = {'endpoint_scope':'loopback-test','ssl_errors':ssl_errors,
        'http_status':code,'network_error':reply.error().name,
        'tls_protocol':reply.sslConfiguration().sessionProtocol().name,
        'proxy_types':[p.type().name for p in QtNetwork.QNetworkProxyFactory.systemProxyForQuery(
            QtNetwork.QNetworkProxyQuery(QtCore.QUrl(endpoint)))]}
    payload['tls_request_passed'] = bool(code == 200 and not ssl_errors
        and reply.error() == QtNetwork.QNetworkReply.NoError)
    reply.deleteLater()
    QtCore.QCoreApplication.sendPostedEvents(None, QtCore.QEvent.DeferredDelete)
    return payload
