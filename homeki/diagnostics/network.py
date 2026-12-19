"""Echte Netzdiagnose mit kurzen Zeitlimits.

- Lokal: TCP-Verbindung zum Router (Ports 53, 80, 443). Auch eine abgewiesene
  Verbindung zählt als erreichbar, denn der Router hat geantwortet.
- DNS: Auflösung der Hostnamen der Testziele über den System-Resolver.
- Extern: TCP-Verbindung zu jedem Testziel, über die aufgelösten Adressen und,
  falls konfiguriert, zusätzlich über eine feste IP (unabhängig von DNS).

Alle Prüfungen laufen parallel. Ein einzelnes fehlgeschlagenes Ziel bedeutet
keinen Internetausfall; die Bewertung erfolgt in diagnostics.base.summarize.
Es werden keine Shell-Befehle ausgeführt.
"""

from __future__ import annotations

import logging
import socket
import time
from collections.abc import Callable, Sequence
from concurrent.futures import ThreadPoolExecutor, wait
from dataclasses import dataclass

from homeki.config import DiagTarget
from homeki.diagnostics.base import DiagnosticsResult

log = logging.getLogger(__name__)

Sockaddr = tuple[int, tuple]  # (Adressfamilie, sockaddr)
Resolver = Callable[[str, int], list[Sockaddr]]
Prober = Callable[[int, tuple, float], bool]

ROUTER_PORTS = (53, 80, 443)


def system_resolve(host: str, port: int) -> list[Sockaddr]:
    infos = socket.getaddrinfo(host, port, type=socket.SOCK_STREAM)
    # IPv4 zuerst: Viele Heimnetze haben kein funktionierendes IPv6.
    infos.sort(key=lambda i: 0 if i[0] == socket.AF_INET else 1)
    return [(fam, addr) for fam, _t, _p, _c, addr in infos]


def tcp_probe(family: int, sockaddr: tuple, timeout_s: float) -> bool:
    sock = socket.socket(family, socket.SOCK_STREAM)
    sock.settimeout(timeout_s)
    try:
        sock.connect(sockaddr)
        return True
    except ConnectionRefusedError:
        return True  # Gegenstelle hat geantwortet
    except OSError:
        return False
    finally:
        sock.close()


def _family(ip: str) -> int:
    return socket.AF_INET6 if ":" in ip else socket.AF_INET


@dataclass(frozen=True)
class _TargetOutcome:
    resolved: bool | None  # None: kein Hostname konfiguriert
    reachable: bool | None  # None: nicht prüfbar (DNS fehlt, keine feste IP)


class NetworkDiagnostics:
    simulated = False

    def __init__(
        self,
        router: str,
        targets: Sequence[DiagTarget],
        timeout_s: float = 2.0,
        resolve: Resolver = system_resolve,
        probe: Prober = tcp_probe,
        upstream: str | None = None,
    ) -> None:
        self.router = router
        self.upstream = upstream
        self.targets = tuple(targets)
        self.timeout_s = timeout_s
        self._resolve = resolve
        self._probe = probe

    def _check_host(self, ip: str) -> bool:
        fam = _family(ip)
        for port in ROUTER_PORTS:
            addr = (ip, port) if fam == socket.AF_INET else (ip, port, 0, 0)
            if self._probe(fam, addr, min(1.0, self.timeout_s)):
                return True
        return False

    def _check_target(self, t: DiagTarget) -> _TargetOutcome:
        resolved: bool | None = None
        addrs: list[Sockaddr] = []
        if t.host:
            try:
                addrs = self._resolve(t.host, t.port)
                resolved = bool(addrs)
            except OSError:
                resolved = False
        if t.ip:
            fam = _family(t.ip)
            addrs.append((fam, (t.ip, t.port) if fam == socket.AF_INET else (t.ip, t.port, 0, 0)))
        if not addrs:
            return _TargetOutcome(resolved, None)
        for fam, addr in addrs[:4]:
            if self._probe(fam, addr, self.timeout_s):
                return _TargetOutcome(resolved, True)
        return _TargetOutcome(resolved, False)

    def run(self) -> DiagnosticsResult:
        started = time.monotonic()
        pool = ThreadPoolExecutor(max_workers=2 + len(self.targets), thread_name_prefix="diag")
        try:
            local_f = pool.submit(self._check_host, self.router)
            upstream_f = pool.submit(self._check_host, self.upstream) if self.upstream else None
            target_fs = {t.name: pool.submit(self._check_target, t) for t in self.targets}
            # Gesamtlimit: DNS-Auflösung selbst hat kein Zeitlimit, deshalb hier begrenzen.
            deadline = self.timeout_s * 3 + 1
            pending = [local_f, *target_fs.values()] + ([upstream_f] if upstream_f else [])
            wait(pending, timeout=deadline)
        finally:
            pool.shutdown(wait=False, cancel_futures=True)

        def ok(f) -> bool:
            return bool(f.done() and not f.exception() and f.result())

        local_ok = ok(local_f)
        upstream_ok = ok(upstream_f) if upstream_f else None
        outcomes: dict[str, _TargetOutcome] = {}
        for name, f in target_fs.items():
            if f.done() and not f.exception():
                outcomes[name] = f.result()
            else:
                outcomes[name] = _TargetOutcome(False, None)

        with_host = [o for o in outcomes.values() if o.resolved is not None]
        dns_ok = any(o.resolved for o in with_host) if with_host else True
        log.info(
            "diagnose lokal=%s zugang=%s dns=%s ziele=%d erreichbar=%d dauer_ms=%.0f",
            local_ok,
            upstream_ok,
            dns_ok,
            len(outcomes),
            sum(1 for o in outcomes.values() if o.reachable),
            (time.monotonic() - started) * 1000,
        )
        return DiagnosticsResult(
            local_ok=local_ok,
            dns_ok=dns_ok,
            targets={name: o.reachable for name, o in outcomes.items()},
            upstream_ok=upstream_ok,
        )
