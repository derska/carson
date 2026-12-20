from __future__ import annotations

import os
import subprocess
import sys

import pytest
from pathlib import Path

from homeki.cli import main
from homeki.config import ConfigError, parse_config
from tests.conftest import ROOT


def _base():
    return {
        "rooms": {"wz": {"name": "Wohnzimmer", "aliases": ["wohnzimmer"]}},
        "devices": [
            {"id": "l", "fhem_name": "L1", "type": "licht", "room": "wz", "names": ["licht"], "actions": ["on"]}
        ],
    }


def test_yaml_on_off_als_bool_wird_akzeptiert():
    data = _base()
    data["devices"][0]["actions"] = [True, False]
    cfg = parse_config(data)
    assert cfg.devices[0].actions == ("on", "off")


@pytest.mark.parametrize(
    ("mutate", "message"),
    [
        (lambda d: d["devices"][0].update(fhem_name="L1; shutdown"), "unzulässige Zeichen"),
        (lambda d: d["devices"][0].update(actions=["open"]), "actions"),
        (lambda d: d["devices"][0].update(room="kueche"), "nicht unter rooms"),
        (lambda d: d.update(fhem={"mode": "write"}), "noch nicht umgesetzt"),
        (lambda d: d.update(fhem={"mode": "live"}), "fhem.url"),
        (lambda d: d["devices"][0].update(live_actions=["off"]), "Teilmenge"),
        (lambda d: d.update(min_confidence=2), "min_confidence"),
    ],
)
def test_ungueltige_konfiguration(mutate, message):
    data = _base()
    mutate(data)
    with pytest.raises(ConfigError, match=message):
        parse_config(data)


def test_cli_markiert_simulation(capsys, monkeypatch):
    monkeypatch.chdir(ROOT)
    rc = main(["--text", "Schalte das Licht im Wohnzimmer ein", "--config", "config.example.yaml"])
    out = capsys.readouterr().out
    assert rc == 0
    assert out.startswith("[SIMULATION] ")


def test_cli_ablehnung_ohne_simulationsmarke(capsys, monkeypatch):
    monkeypatch.chdir(ROOT)
    main(["--text", "Öffne die Haustür", "--config", "config.example.yaml"])
    out = capsys.readouterr().out
    assert not out.startswith("[SIMULATION]")
    assert "nichts geschaltet" in out


def test_cli_konfigurationsfehler(capsys, tmp_path):
    bad = tmp_path / "c.yaml"
    bad.write_text("fhem: {mode: write}\n", encoding="utf-8")
    assert main(["--text", "x", "--config", str(bad)]) == 1
    assert "Konfigurationsfehler" in capsys.readouterr().err


def test_python_m_homeki_startet(tmp_path):
    env = dict(os.environ, PYTHONPATH=str(ROOT))
    proc = subprocess.run(
        [sys.executable, "-m", "homeki", "--config", "config.example.yaml", "--text", "Ist das Licht im Wohnzimmer an?"],
        cwd=ROOT,
        env=env,
        capture_output=True,
        text=True,
        timeout=30,
    )
    assert proc.returncode == 0, proc.stderr
    assert proc.stdout.strip() == "[SIMULATION] Das Licht im Wohnzimmer ist ausgeschaltet."


def test_log_enthaelt_keine_inhalte(caplog, make):
    import logging

    caplog.set_level(logging.INFO)
    make().say("Warum ist der Himmel blau?")
    assert caplog.records
    assert all("Himmel" not in rec.getMessage() for rec in caplog.records)


def test_interaktiver_modus(monkeypatch, capsys):
    inputs = iter(["Schalte das Licht im Wohnzimmer ein", "", "Öffne die Haustür", "ende", "nicht mehr gelesen"])
    monkeypatch.setattr("builtins.input", lambda prompt="": next(inputs))
    rc = main(["--config", str(ROOT / "config.example.yaml")])
    out = capsys.readouterr().out.splitlines()
    assert rc == 0
    assert out[2].startswith("[SIMULATION] Das Licht im Wohnzimmer ist jetzt eingeschaltet")
    assert "nichts geschaltet" in out[3]
    assert len(out) == 4


@pytest.mark.parametrize("exc", [EOFError, KeyboardInterrupt])
def test_interaktiver_modus_beenden(monkeypatch, capsys, exc):
    def raise_(prompt=""):
        raise exc

    monkeypatch.setattr("builtins.input", raise_)
    assert main(["--config", str(ROOT / "config.example.yaml")]) == 0


def test_konfigurationssuche(monkeypatch, tmp_path):
    from homeki import cli

    monkeypatch.chdir(tmp_path)
    monkeypatch.delenv("HOMEKI_CONFIG", raising=False)
    user_cfg = tmp_path / "xdg" / "homeki" / "config.yaml"
    monkeypatch.setattr(cli, "USER_CONFIG", user_cfg)
    monkeypatch.setattr(cli, "REPO_ROOT", tmp_path / "repo")
    assert cli.default_config_path() == Path("config.yaml")  # nichts gefunden -> Fehlermeldung

    user_cfg.parent.mkdir(parents=True)
    user_cfg.write_text("{}", encoding="utf-8")
    assert cli.default_config_path() == user_cfg

    (tmp_path / "config.yaml").write_text("{}", encoding="utf-8")
    assert cli.default_config_path() == Path("config.yaml")

    env_cfg = tmp_path / "env.yaml"
    env_cfg.write_text("{}", encoding="utf-8")
    monkeypatch.setenv("HOMEKI_CONFIG", str(env_cfg))
    assert cli.default_config_path() == env_cfg
