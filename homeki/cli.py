"""Texteinstieg: python -m homeki --text "…" """

from __future__ import annotations

import argparse
import logging
import sys
from pathlib import Path

from homeki.config import Config, ConfigError, load_config
from homeki.diagnostics.network import NetworkDiagnostics
from homeki.fhem.http import HttpFhem
from homeki.core.assistant import Assistant
from homeki.diagnostics.base import DiagnosticsResult
from homeki.diagnostics.simulated import SimulatedDiagnostics
from homeki.fhem.simulated import SimulatedFhem
from homeki.qwen.simulated import SimulatedQwen

SIM_TAG = "[SIMULATION]"


def build_assistant(cfg: Config) -> Assistant:
    """Erzeugt den Assistenten mit den Adaptern passend zur Konfiguration."""
    sim = cfg.simulation

    if cfg.fhem.mode in ("readonly", "live"):
        allowed = (
            [(d.fhem_name, a) for d in cfg.devices for a in d.live_actions] if cfg.fhem.mode == "live" else []
        )
        fhem = HttpFhem(
            cfg.fhem.url or "",
            timeout_s=cfg.fhem.timeout_s,
            username=cfg.fhem.username,
            password=cfg.fhem.password,
            allowed_writes=allowed,
        )
    else:
        fhem = SimulatedFhem(sim.fhem_states, write_timeout=sim.fhem_write_timeout)

    if cfg.diagnostics.mode == "real":
        diagnostics = NetworkDiagnostics(
            cfg.diagnostics.router or "",
            cfg.diagnostics.targets,
            timeout_s=cfg.diagnostics.timeout_s,
            upstream=cfg.diagnostics.upstream,
        )
    else:
        targets = sim.diag_targets or {t.name: True for t in cfg.diagnostics.targets}
        diagnostics = SimulatedDiagnostics(DiagnosticsResult(sim.diag_local, sim.diag_dns, targets))

    return Assistant(cfg, fhem=fhem, diagnostics=diagnostics, qwen=SimulatedQwen(available=sim.qwen_available))


def _default_config_path() -> Path:
    local = Path("config.yaml")
    return local if local.exists() else Path("config.example.yaml")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="python -m homeki", description="Home KI – Texteinstieg")
    parser.add_argument("--text", required=True, help="Eingabe als Text, z. B. \"Ist das Licht im Wohnzimmer an?\"")
    parser.add_argument("--config", type=Path, help="Konfigurationsdatei (Standard: config.yaml, sonst config.example.yaml)")
    parser.add_argument("--confidence", type=float, default=1.0, help="Simulierte Erkennungssicherheit 0..1")
    parser.add_argument("-v", "--verbose", action="store_true", help="Laufzeiten und Fehler protokollieren (ohne Inhalte)")
    args = parser.parse_args(argv)

    logging.basicConfig(
        level=logging.INFO if args.verbose else logging.WARNING,
        format="%(levelname)s %(name)s: %(message)s",
        stream=sys.stderr,
    )

    path = args.config or _default_config_path()
    try:
        cfg = load_config(path)
    except ConfigError as exc:
        print(f"Konfigurationsfehler: {exc}", file=sys.stderr)
        return 1

    response = build_assistant(cfg).handle(args.text, confidence=args.confidence)
    prefix = f"{SIM_TAG} " if response.simulated else ""
    print(f"{prefix}{response.text}")
    return 0
