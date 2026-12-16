"""Use Windows certificate/TLS services for the Windows update transport."""
import sys


def configure_tls():
    if sys.platform != 'win32':
        return
    from PySide6 import QtNetwork
    # Schannel ships with supported Windows versions and uses their trust
    # store. Avoid discovering an unrelated OpenSSL installation through PATH.
    if 'schannel' in QtNetwork.QSslSocket.availableBackends():
        QtNetwork.QSslSocket.setActiveBackend('schannel')
