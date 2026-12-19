"""Echte Diagnose mit eingeschleustem Resolver und TCP-Prüfung (ohne Netzwerk)."""

from __future__ import annotations

import socket
import time

import pytest

from homeki.config import ConfigError, DiagTarget, parse_config
from homeki.diagnostics.base import DiagnosticsResult, summarize
from homeki.diagnostics.network import NetworkDiagnostics

ROUTER = "192.0.2.254"
A = DiagTarget("a.test", host="a.test", ip=None)
B = DiagTarget("b.test", host="b.test", ip=None)
DNS = {"a.test": "203.0.113.10", "b.test": "203.0.113.20"}


def make(up: set[str], dns_ok=True, targets=(A, B), router_up=True, slow=None):
    probes: list[tuple] = []

    def resolve(host, port):
        if not dns_ok or host not in DNS:
            raise socket.gaierror("keine Auflösung")
        return [(socket.AF_INET, (DNS[host], port))]

    def probe(family, addr, timeout_s):
        probes.append(addr)
        if slow and addr[0] == slow:
            time.sleep(timeout_s)
            return False
        if addr[0] == ROUTER:
            return router_up
        return addr[0] in up

    diag = NetworkDiagnostics(ROUTER, targets, timeout_s=0.2, resolve=resolve, probe=probe)
    return diag, probes


def test_alles_erreichbar():
    diag, _ = make({"203.0.113.10", "203.0.113.20"})
    r = diag.run()
    assert r == DiagnosticsResult(True, True, {"a.test": True, "b.test": True})
    assert summarize(r)[0] == "ok"


def test_einzelnes_ziel_ausgefallen_ist_kein_internetausfall():
    diag, _ = make({"203.0.113.10"})
    status, text = summarize(diag.run())
    assert status == "eingeschraenkt"
    assert "erreichbar" in text and "b.test" in text


def test_dns_ausfall_ohne_ip_ziel_bleibt_offen():
    diag, probes = make(set(), dns_ok=False)
    r = diag.run()
    assert r.dns_ok is False
    assert r.targets == {"a.test": None, "b.test": None}
    status, text = summarize(r)
    assert status == "dns"
    assert "nicht prüfen" in text
    assert all(p[0] == ROUTER for p in probes)


def test_dns_ausfall_mit_ip_ziel_unterscheidet():
    c = DiagTarget("c.ip", host=None, ip="198.51.100.1")
    diag, _ = make({"198.51.100.1"}, dns_ok=False, targets=(A, c))
    status, text = summarize(diag.run())
    assert status == "dns"
    assert "per IP-Adresse erreichbar" in text


def test_router_weg_internet_weg():
    diag, _ = make(set(), router_up=False)
    assert summarize(diag.run())[0] == "lokal"


def test_router_antwortet_nicht_aber_internet_geht():
    diag, _ = make({"203.0.113.10", "203.0.113.20"}, router_up=False)
    status, text = summarize(diag.run())
    assert status == "eingeschraenkt"
    assert "Internet ist erreichbar" in text


def test_nicht_aufloesbares_einzelziel_wird_genannt():
    x = DiagTarget("x.invalid", host="x.invalid", ip=None)
    diag, _ = make({"203.0.113.10"}, targets=(A, x))
    status, text = summarize(diag.run())
    assert status == "eingeschraenkt"
    assert "x.invalid" in text


def test_pruefungen_laufen_parallel():
    diag, _ = make({"203.0.113.10"}, slow="203.0.113.20")
    started = time.monotonic()
    diag.run()
    # Router-Prüfung und beide Ziele parallel: deutlich unter der Summe der Zeitlimits
    assert time.monotonic() - started < 0.6


def test_konfiguration_real_braucht_router_und_ziele():
    with pytest.raises(ConfigError, match="router"):
        parse_config({"diagnostics": {"mode": "real", "targets": [{"name": "a", "host": "a.de"}]}})
    with pytest.raises(ConfigError, match="host oder ip"):
        parse_config({"diagnostics": {"mode": "real", "router": "192.0.2.254", "targets": [{"name": "a"}]}})
    with pytest.raises(ConfigError, match="Hostname"):
        parse_config(
            {"diagnostics": {"mode": "real", "router": "192.0.2.254", "targets": [{"name": "a", "host": "a.de; rm"}]}}
        )
    with pytest.raises(ConfigError, match="IP"):
        parse_config({"diagnostics": {"mode": "real", "router": "router.local", "targets": [{"name": "a", "host": "a.de"}]}})


def test_konfiguration_fhem_readonly_braucht_url():
    with pytest.raises(ConfigError, match="fhem.url"):
        parse_config({"fhem": {"mode": "readonly"}})
    with pytest.raises(ConfigError, match="fhem.url"):
        parse_config({"fhem": {"mode": "readonly", "url": "http://x/fhem?cmd=set"}})
    cfg = parse_config({"fhem": {"mode": "readonly", "url": "http://192.0.2.31:8083/fhem/"}})
    assert cfg.fhem.url == "http://192.0.2.31:8083/fhem"


UPSTREAM = "192.0.2.254"


def test_zugangsrouter_getrennt_geprueft():
    def probe(family, addr, timeout_s):
        return addr[0] == "192.0.2.1"  # nur lokales Gateway antwortet

    diag = NetworkDiagnostics(
        "192.0.2.1", (A,), timeout_s=0.2, resolve=lambda h, p: [(socket.AF_INET, (DNS[h], p))],
        probe=probe, upstream=UPSTREAM,
    )
    r = diag.run()
    assert r.local_ok is True and r.upstream_ok is False
    status, text = summarize(r)
    assert status == "zugang"
    assert "Internet-Router" in text


def test_ohne_upstream_bleibt_none():
    diag, _ = make({"203.0.113.10"})
    assert diag.run().upstream_ok is None
