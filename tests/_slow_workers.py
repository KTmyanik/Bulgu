"""İşçi havuzu testleri için süreç işlevleri (spawn ile içe aktarılabilmeleri için ayrı modül)."""
import time
from dataclasses import asdict

from bulgu.workers import Result


def _serve(conn, work):
    while True:
        task = conn.recv()
        if task is None:
            return
        work(task)
        conn.send(asdict(Result(task["id"], task["path"], text="tamam")))


def sleeper(conn, limits):
    """İşlemci harcamadan bekler: pille kısılmış ama sağlam bir okuma gibi."""
    _serve(conn, lambda task: time.sleep(float(task["path"])))


def spinner(conn, limits):
    """İşlemciyi durmadan harcar: takılan bir kütüphane gibi."""
    def spin(task):
        end = time.monotonic() + float(task["path"])
        while time.monotonic() < end:
            pass
    _serve(conn, spin)
