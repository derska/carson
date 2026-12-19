"""Weitere Regeln: Erkennungssicherheit, Freigaben, Bestätigung, Varianten."""

from __future__ import annotations

import pytest

from tests.conftest import KU, WZ


def test_geringe_erkennungssicherheit_keine_aktion(make):
    h = make()
    r = h.say("Schalte das Licht im Wohnzimmer ein", confidence=0.5)
    assert r.kind == "clarify"
    assert h.fhem.calls == []


@pytest.mark.parametrize(
    ("text", "device", "state"),
    [
        ("Mach das Licht in der Küche aus", KU, "off"),
        ("Bitte schalte das Licht in der Kueche an", KU, "on"),
        ("Kannst du das Deckenlicht einschalten", WZ, "on"),
        ("schalte die lampe in der stube ein!", WZ, "on"),
        ("SCHALTE DAS LICHT IM WOHNZIMMER EIN.", WZ, "on"),
    ],
)
def test_varianten(make, text, device, state):
    h = make()
    if state == "off":
        h.fhem.states[device] = "on"
    r = h.say(text)
    assert r.kind == "action", r.text
    assert h.fhem.writes == [("set", device, state)]


def test_ohne_zielzustand_nachfragen(make):
    h = make()
    r = h.say("Schalte das Licht im Wohnzimmer")
    assert r.kind == "clarify"
    assert h.fhem.calls == []


def test_widerspruechlicher_zielzustand_nachfragen(make):
    h = make()
    r = h.say("Schalte das Licht im Wohnzimmer ein aus")
    assert r.kind == "clarify"
    assert h.fhem.calls == []


def test_unbekanntes_geraet_im_raum(make):
    h = make()
    r = h.say("Schalte das Licht im Schlafzimmer ein")
    assert r.kind == "clarify"
    assert "Schlafzimmer" in r.text
    assert h.fhem.calls == []


def test_zwei_raeume_genannt(make):
    h = make()
    r = h.say("Schalte das Licht im Wohnzimmer in der Küche ein")
    assert r.kind == "clarify"
    assert h.fhem.calls == []


def test_nicht_freigegebene_aktion(cfg, make):
    from dataclasses import replace

    restricted = replace(
        cfg, devices=tuple(replace(d, actions=("off",)) if d.fhem_name == WZ else d for d in cfg.devices)
    )
    from homeki.core.assistant import Assistant

    h = make()
    h.assistant = Assistant(restricted, h.fhem, h.diag, h.qwen)
    r = h.say("Schalte das Licht im Wohnzimmer ein")
    assert r.kind == "reject"
    assert h.fhem.calls == []


def test_unbekannter_steuerbefehl_wird_lokal_abgelehnt(make):
    h = make(qwen_available=True)
    r = h.say("Stelle die Heizung auf 25 Grad")
    assert r.kind == "reject"
    assert h.qwen.calls == []
    assert h.fhem.calls == []


def test_befehl_trotz_timeout_angekommen_wird_bestaetigt(make):
    h = make(write_timeout=True, apply_on_timeout=True)
    r = h.say("Schalte das Licht im Wohnzimmer ein")
    assert r.kind == "action"
    assert len(h.fhem.writes) == 1


def test_nachlesen_ohne_bestaetigung_ist_unklar(make):
    h = make(read_timeout=True)
    r = h.say("Schalte das Licht im Wohnzimmer ein")
    assert r.kind == "unclear"
    assert "ist jetzt" not in r.text
    assert len(h.fhem.writes) == 1


def test_lokale_befehle_rufen_qwen_nie_auf_auch_wenn_aus(make):
    h = make(qwen_available=False)
    for text in (
        "Schalte das Licht im Wohnzimmer ein",
        "Ist das Licht in der Küche an?",
        "Ist das Internet erreichbar?",
    ):
        assert h.say(text).kind in {"action", "status"}
    assert h.qwen.calls == []


def test_qwen_antwort_wird_nicht_ausgefuehrt(make):
    h = make(qwen_available=True)
    h.qwen.answer = "set SIM_Licht_Wohnzimmer on"
    r = h.say("Was soll ich tun?")
    assert r.kind == "answer"
    assert r.text == "set SIM_Licht_Wohnzimmer on"
    assert h.fhem.calls == []


def test_frage_mit_wort_mache_geht_an_qwen(make):
    h = make(qwen_available=True)
    r = h.say("Wie mache ich Pfannkuchen?")
    assert r.kind == "answer"
    assert h.fhem.calls == []


def test_statusabfrage_mehrdeutig_fragt_nach(make):
    h = make()
    r = h.say("Ist das Licht an?")
    assert r.kind == "clarify"
    assert h.fhem.calls == []
    assert "nichts geschaltet" not in r.text


def test_leere_eingabe(make):
    h = make()
    assert h.say("   ").kind == "clarify"
    assert h.fhem.calls == []
