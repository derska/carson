"""Befehl `homeki`.

    homeki serve          Dienst starten (Unix-Socket, später auch Audio)
    homeki --text "…"     eine Eingabe verarbeiten und beenden
    homeki                interaktiv: Eingaben zeilenweise, Ende mit "ende", Strg+D oder Strg+C

Läuft der Dienst, gehen Eingaben an ihn; sonst werden sie lokal verarbeitet.

Eingaben und Antworten werden nicht gespeichert (keine History-Datei).
"""

from __future__ import annotations

import argparse
import logging
import os
import sys
from collections.abc import Callable
from dataclasses import asdict
from pathlib import Path

from homeki.config import Config, ConfigError, load_config
from homeki import service
from homeki.core.assistant import Assistant
from homeki.core.dialog import Conversation
from homeki.diagnostics.base import DiagnosticsResult
from homeki.diagnostics.network import NetworkDiagnostics
from homeki.diagnostics.simulated import SimulatedDiagnostics
from homeki.fhem.http import HttpFhem
from homeki.fhem.simulated import SimulatedFhem
from homeki.qwen.simulated import SimulatedQwen
from homeki.service import ServiceError

SIM_TAG = "[SIMULATION]"
EXIT_WORDS = frozenset({"ende", "exit", "quit", "beenden", "tschuess", "tschüss"})
REPO_ROOT = Path(__file__).resolve().parent.parent
USER_CONFIG = Path(os.environ.get("XDG_CONFIG_HOME", Path.home() / ".config")) / "homeki" / "config.yaml"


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


def config_candidates() -> list[Path]:
    """Suchreihenfolge ohne --config: $HOMEKI_CONFIG, ./config.yaml, ~/.config/homeki/config.yaml,
    config.yaml im Projektordner, zuletzt die Beispielkonfiguration."""
    env = os.environ.get("HOMEKI_CONFIG")
    return [
        *([Path(env)] if env else []),
        Path("config.yaml"),
        USER_CONFIG,
        REPO_ROOT / "config.yaml",
        Path("config.example.yaml"),
        REPO_ROOT / "config.example.yaml",
    ]


def default_config_path() -> Path:
    for candidate in config_candidates():
        if candidate.is_file():
            return candidate
    return Path("config.yaml")  # führt zu einer verständlichen Fehlermeldung


Backend = Callable[[str, float], dict]


def _format(reply: dict) -> str:
    prefix = f"{SIM_TAG} " if reply.get("simulated") else ""
    return f"{prefix}{reply.get('text', '')}"


def local_backend(assistant: Assistant) -> Backend:
    conversation = Conversation()

    def ask(text: str, confidence: float) -> dict:
        return asdict(assistant.handle(text, confidence=confidence, conversation=conversation))

    return ask


def interactive(ask: Backend, confidence: float, origin: str) -> int:
    print(f"Home KI – {origin}")
    print('Frag oder befiehl etwas. Beenden mit "ende", Strg+D oder Strg+C.')
    while True:
        try:
            line = input("> ")
        except (EOFError, KeyboardInterrupt):
            print()
            return 0
        text = line.strip()
        if not text:
            continue
        if text.lower().strip(".! ") in EXIT_WORDS:
            return 0
        try:
            print(_format(ask(text, confidence)))
        except (ServiceError, OSError, ValueError):
            print("Die Verbindung zum Dienst ist abgebrochen.", file=sys.stderr)
            return 1


def _setup_logging(verbose: bool) -> None:
    logging.basicConfig(
        level=logging.INFO if verbose else logging.WARNING,
        format="%(levelname)s %(name)s: %(message)s",
        stream=sys.stderr,
    )


def _load(path: Path) -> Config | None:
    try:
        return load_config(path)
    except ConfigError as exc:
        print(f"Konfigurationsfehler: {exc}", file=sys.stderr)
        return None


_CONFIG_HELP = (
    "Konfigurationsdatei. Ohne Angabe: $HOMEKI_CONFIG, ./config.yaml, "
    "~/.config/homeki/config.yaml, config.yaml im Projektordner, Beispielkonfiguration."
)


def serve_main(argv: list[str]) -> int:
    parser = argparse.ArgumentParser(prog="homeki serve", description="Home KI als Dienst starten")
    parser.add_argument("--config", type=Path, help=_CONFIG_HELP)
    parser.add_argument("--socket", type=Path, help="Pfad des Unix-Sockets (Standard: automatisch)")
    parser.add_argument("-q", "--quiet", action="store_true", help="Nur Warnungen und Fehler protokollieren")
    args = parser.parse_args(argv)
    _setup_logging(not args.quiet)

    path = args.config or default_config_path()
    cfg = _load(path)
    if cfg is None:
        return 1
    logging.getLogger(__name__).info("konfiguration=%s", path)
    return service.run(build_assistant(cfg), args.socket)


def listen_main(argv: list[str]) -> int:
    """Aufnahme per Enter testen (noch ohne Spracherkennung)."""
    import time

    from homeki.audio import tones
    from homeki.audio.alsa import AplaySink, ArecordSource
    from homeki.audio.base import AudioDeviceLost
    from homeki.audio.capture import capture_utterance

    parser = argparse.ArgumentParser(prog="homeki listen", description="Aufnahme per Enter testen")
    parser.add_argument("--config", type=Path, help=_CONFIG_HELP)
    parser.add_argument("--echo", action="store_true", help="Aufnahme danach über den Lautsprecher abspielen")
    parser.add_argument("--save-wav", type=Path, metavar="ORDNER",
                        help="Aufnahmen als WAV in ORDNER speichern (nur zum Testen; Standard: nichts speichern)")
    parser.add_argument("-v", "--verbose", action="store_true", help="Laufzeiten protokollieren")
    args = parser.parse_args(argv)
    _setup_logging(args.verbose)

    path = args.config or default_config_path()
    cfg = _load(path)
    if cfg is None:
        return 1
    if args.save_wav:
        args.save_wav.mkdir(parents=True, exist_ok=True)
    sink = AplaySink(cfg.audio.output, lead_in_ms=cfg.audio.playback_lead_in_ms)

    print(f"Home KI – Aufnahmetest (Eingang: {cfg.audio.input})")
    print('Enter: sprechen nach dem Ton.  "ende" + Enter oder Strg+D: beenden.')
    count = 0
    while True:
        try:
            line = input("> ")
        except (EOFError, KeyboardInterrupt):
            print()
            return 0
        if line.strip().lower() in EXIT_WORDS:
            return 0
        source = ArecordSource(cfg.audio.input)
        try:
            t0 = time.monotonic()
            frames = source.frames()
            next(frames)  # Gerät offen, Daten fließen
            t_open = time.monotonic()
            sink.play_wav(tones.LISTEN)
            # Nichts verwerfen: Wer schon während des Tons spricht, soll nicht abgeschnitten werden.
            # Den Ton selbst filtert die Echounterdrückung des Geräts heraus.
            utt = capture_utterance(frames, cfg.audio)
        except AudioDeviceLost as exc:
            print(f"Audiogerät nicht erreichbar: {exc}. Nächster Versuch mit Enter.")
            continue
        finally:
            source.close()
        try:
            sink.play_wav(tones.DONE if utt.has_speech else tones.ERROR)
        except AudioDeviceLost as exc:
            print(f"Wiedergabe fehlgeschlagen: {exc}")
        if not utt.has_speech:
            hint = "Gerät lieferte nur Stille" if utt.wait_peak_rms == 0 else f"höchster Pegel {utt.wait_peak_rms:.0f}, Schwelle {cfg.audio.speech_threshold}"
            print(f"Keine Sprache erkannt (gewartet {utt.wait_ms} ms, {hint}).")
            continue
        count += 1
        print(
            f"Aufnahme {count}: {utt.duration_ms} ms (Sprache {utt.speech_ms} ms, Ende: {utt.reason}), "
            f"Spitzenpegel {utt.peak_rms:.0f}, Gerät offen nach {(t_open - t0) * 1000:.0f} ms"
        )
        if args.save_wav:
            target = args.save_wav / f"aufnahme-{time.strftime('%Y%m%d-%H%M%S')}-{count}.wav"
            target.write_bytes(tones.pcm_to_wav(utt.pcm))
            print(f"Gespeichert: {target}")
        if args.echo:
            try:
                sink.play_wav(tones.pcm_to_wav(utt.pcm))
            except AudioDeviceLost as exc:
                print(f"Wiedergabe fehlgeschlagen: {exc}")


def main(argv: list[str] | None = None) -> int:
    argv = list(sys.argv[1:] if argv is None else argv)
    if argv[:1] == ["serve"]:
        return serve_main(argv[1:])
    if argv[:1] == ["listen"]:
        return listen_main(argv[1:])

    parser = argparse.ArgumentParser(
        prog="homeki",
        description="Home KI. Läuft der Dienst (homeki serve), gehen Eingaben an ihn, sonst werden sie lokal verarbeitet.",
        epilog="Weitere Befehle: homeki serve (Dienst), homeki listen (Aufnahmetest)",
    )
    parser.add_argument("--text", help="Eine Eingabe verarbeiten und beenden. Ohne --text: interaktiver Modus.")
    parser.add_argument("--config", type=Path, help=_CONFIG_HELP + " Mit --config wird immer lokal gearbeitet.")
    parser.add_argument("--local", action="store_true", help="Nicht mit dem Dienst verbinden, lokal verarbeiten")
    parser.add_argument("--socket", type=Path, help="Socket des Dienstes (Standard: automatisch suchen)")
    parser.add_argument("--confidence", type=float, default=1.0, help="Simulierte Erkennungssicherheit 0..1")
    parser.add_argument("-v", "--verbose", action="store_true", help="Laufzeiten und Fehler protokollieren (ohne Inhalte)")
    args = parser.parse_args(argv)
    _setup_logging(args.verbose)

    client = None if (args.local or args.config) else service.ServiceClient.connect(args.socket)
    if client is None and args.socket:
        print(f"Kein Dienst erreichbar unter {args.socket}", file=sys.stderr)
        return 1

    if client is not None:
        ask: Backend = client.ask
        origin = f"verbunden mit dem Dienst ({client.path})"
    else:
        path = args.config or default_config_path()
        cfg = _load(path)
        if cfg is None:
            return 1
        ask = local_backend(build_assistant(cfg))
        origin = f"lokal, Konfiguration: {path}"

    try:
        if args.text is None:
            return interactive(ask, args.confidence, origin)
        try:
            print(_format(ask(args.text, args.confidence)))
        except (ServiceError, OSError, ValueError):
            print("Die Verbindung zum Dienst ist abgebrochen.", file=sys.stderr)
            return 1
        return 0
    finally:
        if client is not None:
            client.close()
