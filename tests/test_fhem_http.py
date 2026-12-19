"""FHEMWEB-Adapter (nur lesend) mit simuliertem HTTP-Transport."""

from __future__ import annotations

import json
import urllib.parse

import pytest

from homeki.core.assistant import Assistant
from homeki.diagnostics.base import DiagnosticsResult
from homeki.diagnostics.simulated import SimulatedDiagnostics
from homeki.fhem.base import FhemError, FhemTimeout
from homeki.fhem.http import FhemReadOnly, HttpFhem, HttpReply
from homeki.qwen.simulated import SimulatedQwen

URL = "http://fhem.test:8083/fhem"


def _jsonlist(name: str, state: str) -> bytes:
    return json.dumps(
        {
            "Arg": name,
            "Results": [{"Name": name, "Internals": {"STATE": state}, "Readings": {"state": {"Value": state}}}],
            "totalResultsReturned": 1,
        }
    ).encode()


class FakeFhemWeb:
    def __init__(self, state="off", token="csrf_1", reject_first_cmd=False, status=200, raise_exc=None):
        self.state = state
        self.token = token
        self.reject_first_cmd = reject_first_cmd
        self.status = status
        self.raise_exc = raise_exc
        self.requests: list[dict[str, str]] = []
        self.headers_seen: list[dict[str, str]] = []

    def __call__(self, url, headers, timeout_s):
        if self.raise_exc:
            raise self.raise_exc
        assert url.startswith(URL + "?")
        params = dict(urllib.parse.parse_qsl(url.split("?", 1)[1]))
        self.requests.append(params)
        self.headers_seen.append(headers)
        if self.status != 200:
            return HttpReply(self.status, {}, b"")
        if "cmd" not in params:
            return HttpReply(200, {"x-fhem-csrftoken": self.token}, b"")
        if self.reject_first_cmd:
            self.reject_first_cmd = False
            self.token = "csrf_2"
            return HttpReply(400, {}, b"")
        if params.get("fwcsrf") != self.token:
            return HttpReply(400, {}, b"")
        name = params["cmd"].split(" ", 1)[1]
        return HttpReply(200, {}, _jsonlist(name, self.state))


def test_liest_zustand_mit_csrf_token():
    web = FakeFhemWeb(state="on")
    fhem = HttpFhem(URL, transport=web)
    assert fhem.read_state("Highboard") == "on"
    assert web.requests[0] == {"XHR": "1"}
    assert web.requests[1] == {"cmd": "jsonlist2 Highboard", "XHR": "1", "fwcsrf": "csrf_1"}
    # Token wird wiederverwendet
    fhem.read_state("Highboard")
    assert len(web.requests) == 3


def test_abgelaufenes_token_wird_einmal_erneuert():
    web = FakeFhemWeb(reject_first_cmd=True)
    fhem = HttpFhem(URL, transport=web)
    assert fhem.read_state("Highboard") == "off"
    assert [r.get("fwcsrf") for r in web.requests if "cmd" in r] == ["csrf_1", "csrf_2"]


def test_unbekannter_zustand():
    fhem = HttpFhem(URL, transport=FakeFhemWeb(state="???"))
    assert fhem.read_state("Highboard") == "unbekannt"


@pytest.mark.parametrize("name", ["Highboard on", "Highboard;set x on", "a b", "", "x\nset"])
def test_ungueltige_geraetenamen_ohne_anfrage(name):
    web = FakeFhemWeb()
    with pytest.raises(FhemError):
        HttpFhem(URL, transport=web).read_state(name)
    assert web.requests == []


def test_schreiben_ist_gesperrt_ohne_anfrage():
    web = FakeFhemWeb()
    fhem = HttpFhem(URL, transport=web)
    assert fhem.can_write("Highboard", "on") is False
    with pytest.raises(FhemReadOnly):
        fhem.set_state("Highboard", "on")
    assert web.requests == []


def test_anmeldung_verlangt():
    with pytest.raises(FhemError, match="Anmeldung"):
        HttpFhem(URL, transport=FakeFhemWeb(status=401)).read_state("Highboard")


def test_basic_auth_header():
    web = FakeFhemWeb()
    HttpFhem(URL, username="u", password="p", transport=web).read_state("Highboard")
    assert web.headers_seen[0]["Authorization"] == "Basic dTpw"


def test_timeout_wird_weitergereicht():
    with pytest.raises(FhemTimeout):
        HttpFhem(URL, transport=FakeFhemWeb(raise_exc=FhemTimeout("x"))).read_state("Highboard")


def test_assistent_im_lesemodus(cfg):
    web = FakeFhemWeb(state="on")
    qwen = SimulatedQwen(available=True)
    a = Assistant(cfg, HttpFhem(URL, transport=web), SimulatedDiagnostics(DiagnosticsResult(True, True, {})), qwen)

    r = a.handle("Schalte das Licht im Wohnzimmer ein")
    assert r.kind == "reject"
    assert "nicht freigegeben" in r.text
    assert web.requests == []  # nicht einmal ein Token geholt

    r = a.handle("Ist das Licht im Wohnzimmer an?")
    assert r.kind == "status"
    assert not r.simulated
    assert "eingeschaltet" in r.text
    assert qwen.calls == []


def test_assistent_fhem_nicht_erreichbar(cfg):
    fhem = HttpFhem(URL, transport=FakeFhemWeb(raise_exc=FhemError("weg")))
    a = Assistant(cfg, fhem, SimulatedDiagnostics(DiagnosticsResult(True, True, {})), SimulatedQwen())
    r = a.handle("Ist das Licht im Wohnzimmer an?")
    assert r.kind == "error"
    assert "FHEM antwortet nicht" in r.text


# ---------------------------------------------------------------- Schreiben (live)


class FakeFhemWebWrite(FakeFhemWeb):
    """Wie FakeFhemWeb, versteht zusätzlich `set <name> <state>`."""

    def __init__(self, *a, set_reply=None, set_timeout=False, apply_after_reads=0, **kw):
        super().__init__(*a, **kw)
        self.set_reply = set_reply
        self.set_timeout = set_timeout
        self.apply_after_reads = apply_after_reads
        self._pending = None

    def __call__(self, url, headers, timeout_s):
        params = dict(urllib.parse.parse_qsl(url.split("?", 1)[1]))
        cmd = params.get("cmd", "")
        if cmd.startswith("set "):
            self.requests.append(params)
            if self.set_timeout:
                raise FhemTimeout("x")
            if self.set_reply is not None:
                return self.set_reply
            if params.get("fwcsrf") != self.token:
                return HttpReply(400, {}, b"")
            self._pending = cmd.split()[2]
            if self.apply_after_reads == 0:
                self.state, self._pending = self._pending, None
            return HttpReply(200, {}, b"")
        if cmd.startswith("jsonlist2") and self._pending:
            if self.apply_after_reads <= 0:
                self.state, self._pending = self._pending, None
            self.apply_after_reads -= 1
        return super().__call__(url, headers, timeout_s)

    @property
    def sets(self):
        return [r["cmd"] for r in self.requests if r.get("cmd", "").startswith("set ")]


def _live(cfg, web, sleeps=None, confirm_timeout_s=0.0):
    from dataclasses import replace

    cfg = replace(cfg, fhem=replace(cfg.fhem, confirm_timeout_s=confirm_timeout_s))
    fhem = HttpFhem(URL, transport=web, allowed_writes=[("SIM_Licht_Wohnzimmer", "on"), ("SIM_Licht_Wohnzimmer", "off")])
    sleeps = sleeps if sleeps is not None else []
    return Assistant(
        cfg,
        fhem,
        SimulatedDiagnostics(DiagnosticsResult(True, True, {})),
        SimulatedQwen(available=True),
        sleep=sleeps.append,
        confirm_interval_s=0.0,
    )


def test_freigegebenes_schalten_genau_ein_set_und_bestaetigung(cfg):
    web = FakeFhemWebWrite(state="off")
    r = _live(cfg, web).handle("Schalte das Licht im Wohnzimmer ein")
    assert r.kind == "action", r.text
    assert not r.simulated
    assert web.sets == ["set SIM_Licht_Wohnzimmer on"]
    set_req = next(q for q in web.requests if q.get("cmd", "").startswith("set "))
    assert set_req["fwcsrf"] == "csrf_1"


def test_nicht_freigegebenes_geraet_wird_nicht_geschaltet(cfg):
    web = FakeFhemWebWrite()
    r = _live(cfg, web).handle("Schalte das Licht in der Küche ein")
    assert r.kind == "reject"
    assert web.requests == []


def test_adapter_verweigert_nicht_freigegebenes_paar():
    web = FakeFhemWebWrite()
    fhem = HttpFhem(URL, transport=web, allowed_writes=[("Highboard", "off")])
    with pytest.raises(FhemReadOnly):
        fhem.set_state("Highboard", "on")
    with pytest.raises(FhemReadOnly):
        fhem.set_state("Highboard", "toggle")
    assert web.requests == []


def test_unzulaessige_freigaben_werden_ignoriert():
    fhem = HttpFhem(URL, transport=FakeFhemWebWrite(), allowed_writes=[("High board", "on"), ("Highboard", "toggle")])
    assert fhem.allowed_writes == frozenset()


def test_timeout_beim_schalten_kein_zweiter_versuch(cfg):
    web = FakeFhemWebWrite(set_timeout=True)
    r = _live(cfg, web).handle("Schalte das Licht im Wohnzimmer ein")
    assert r.kind == "unclear"
    assert "ist jetzt" not in r.text
    assert len(web.sets) == 1


def test_csrf_ablehnung_beim_schalten_kein_zweiter_versuch(cfg):
    web = FakeFhemWebWrite(set_reply=HttpReply(400, {}, b""))
    r = _live(cfg, web).handle("Schalte das Licht im Wohnzimmer ein")
    assert r.kind == "unclear"
    assert len(web.sets) == 1


def test_fhem_fehlermeldung_beim_schalten(cfg):
    web = FakeFhemWebWrite(set_reply=HttpReply(200, {}, b"Unknown argument on"))
    r = _live(cfg, web).handle("Schalte das Licht im Wohnzimmer ein")
    assert r.kind == "unclear"
    assert len(web.sets) == 1


def test_verzoegerte_bestaetigung_wird_abgewartet(cfg):
    web = FakeFhemWebWrite(state="off", apply_after_reads=2)
    sleeps: list[float] = []
    r = _live(cfg, web, sleeps=sleeps, confirm_timeout_s=5.0).handle("Schalte das Licht im Wohnzimmer ein")
    assert r.kind == "action", r.text
    assert len(web.sets) == 1
    assert len(sleeps) == 2  # zweimal gewartet, beim dritten Lesen bestätigt


def test_ohne_bestaetigung_innerhalb_zeitlimit_unklar(cfg):
    web = FakeFhemWebWrite(state="off", apply_after_reads=1000)
    r = _live(cfg, web, confirm_timeout_s=0.0).handle("Schalte das Licht im Wohnzimmer ein")
    assert r.kind == "unclear"
    assert len(web.sets) == 1
