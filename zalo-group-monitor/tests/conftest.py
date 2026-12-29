"""Fixture và hàm dùng chung cho các test chạy server HTTP thật trên cổng ngẫu nhiên."""
import threading
import urllib.error
import urllib.request

import pytest

import ingest_server


@pytest.fixture
def server(tmp_path):
    app, srv, stop = ingest_server.serve(db_path=tmp_path / "s.db", port=0, reminders=False, ai=False)
    thread = threading.Thread(target=srv.serve_forever, daemon=True)
    thread.start()
    yield app, f"http://127.0.0.1:{srv.server_port}"
    srv.shutdown()
    srv.server_close()


def req(url, method="GET", headers=None, body=None):
    request = urllib.request.Request(url, data=body, headers=headers or {}, method=method)
    try:
        with urllib.request.urlopen(request, timeout=5) as r:
            return r.status, r.headers, r.read()
    except urllib.error.HTTPError as err:
        return err.code, err.headers, err.read()
