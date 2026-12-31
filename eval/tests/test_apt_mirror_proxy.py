import base64
import importlib.util
from pathlib import Path
from types import SimpleNamespace

SPEC = importlib.util.spec_from_file_location('apt_mirror_proxy', Path(__file__).resolve().parents[1] / 'apt_mirror_proxy.py')
module = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(module)


def handler(proxy=None):
    responses = []
    value = SimpleNamespace(path='packages.example:443', upstream_proxy=proxy,
                            connection=object(), send_response=lambda *a: responses.append(a),
                            end_headers=lambda: None, send_error=lambda code: responses.append((code,)))
    return value, responses


def test_default_connect_remains_direct(monkeypatch):
    calls = []
    monkeypatch.setattr(module.socket, 'create_connection', lambda address, timeout: calls.append(address) or object())
    monkeypatch.setattr(module.select, 'select', lambda *a: ([], [], []))
    value, responses = handler()
    module.Handler.do_CONNECT(value)
    assert calls == [('packages.example', 443)]
    assert responses[0][0] == 200


def test_upstream_auth_is_used_only_for_host_tunnel(monkeypatch):
    calls = []
    class Connection:
        sock = object()
        def __init__(self, host, port, timeout):
            calls.append((host, port))
        def set_tunnel(self, host, port, headers):
            calls.append((host, port, headers))
        def connect(self):pass
    monkeypatch.setattr(module.http.client, 'HTTPConnection', Connection)
    monkeypatch.setattr(module.select, 'select', lambda *a: ([], [], []))
    value, responses = handler('http://example-user:example-pass@localhost:1234')
    module.Handler.do_CONNECT(value)
    assert calls[0] == ('localhost', 1234)
    assert calls[1][:2] == ('packages.example', 443)
    assert calls[1][2] == {'Proxy-Authorization': 'Basic ' + base64.b64encode(b'example-user:example-pass').decode()}
    assert responses == [(200, 'Connection established')]


def test_failed_tunnel_returns_no_exception_details(monkeypatch):
    def fail(*args, **kwargs):raise OSError('private upstream details')
    monkeypatch.setattr(module.socket, 'create_connection', fail)
    value, responses = handler()
    module.Handler.do_CONNECT(value)
    assert responses == [(502,)]
