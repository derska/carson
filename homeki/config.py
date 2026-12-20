"""Laden und Prüfen der Konfiguration.

Die Konfiguration ist die einzige Quelle für Gerätenamen, FHEM-Namen und erlaubte
Aktionen. Nichts davon wird jemals aus gesprochenem Text übernommen.
"""

from __future__ import annotations

import ipaddress
import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any
from urllib.parse import urlparse

import yaml

from homeki.core.normalize import normalize

ALLOWED_ACTIONS = ("on", "off")
SUPPORTED_FHEM_MODES = ("simulation", "readonly", "live")
SUPPORTED_DIAG_MODES = ("simulation", "real")
_HOST_RE = re.compile(r"^(?=.{1,253}$)([A-Za-z0-9]([A-Za-z0-9-]{0,61}[A-Za-z0-9])?\.)*[A-Za-z0-9]([A-Za-z0-9-]{0,61}[A-Za-z0-9])?$")
_FHEM_NAME_RE = re.compile(r"^[A-Za-z0-9_.]+$")


class ConfigError(ValueError):
    """Konfiguration ist unvollständig oder unzulässig."""


@dataclass(frozen=True)
class Room:
    id: str
    name: str
    aliases: tuple[str, ...]


@dataclass(frozen=True)
class Device:
    id: str
    label: str
    fhem_name: str
    type: str
    room: str
    names: tuple[str, ...]
    actions: tuple[str, ...]
    # Für echtes Schalten ausdrücklich freigegebene Aktionen (nur fhem.mode: live)
    live_actions: tuple[str, ...] = ()


@dataclass(frozen=True)
class DiagTarget:
    name: str
    host: str | None  # Name, prüft DNS und Erreichbarkeit
    ip: str | None  # feste IP, prüft Erreichbarkeit unabhängig von DNS
    port: int = 443


@dataclass(frozen=True)
class FhemConfig:
    mode: str = "simulation"
    url: str | None = None
    timeout_s: float = 3.0
    confirm_timeout_s: float = 2.0
    username: str | None = None
    password: str | None = None


@dataclass(frozen=True)
class DiagConfig:
    mode: str = "simulation"
    router: str | None = None  # lokales Gateway
    upstream: str | None = None  # optional: Router zum Internet, falls ein zweiter dahinter liegt
    timeout_s: float = 2.0
    targets: tuple[DiagTarget, ...] = ()


_ALSA_DEVICE_RE = re.compile(r"^[A-Za-z0-9_:=,.\-]{1,200}$")


@dataclass(frozen=True)
class AudioConfig:
    input: str = "default"  # ALSA-Gerät für die Aufnahme, z. B. bluealsa:DEV=<MAC>,PROFILE=sco
    output: str = "default"  # ALSA-Gerät für die Wiedergabe
    speech_threshold: int = 300  # RMS ab dem ein 30-ms-Block als Sprache zählt
    end_silence_ms: int = 700  # so lange Stille beendet die Aufnahme
    start_timeout_s: float = 5.0  # so lange wird auf den Sprechbeginn gewartet
    max_utterance_s: float = 10.0  # Höchstdauer einer Aufnahme
    preroll_ms: int = 300  # Vorlauf vor dem erkannten Sprechbeginn
    playback_lead_in_ms: int = 0  # Stille vor jeder Wiedergabe (Bluetooth braucht ca. 300-400 ms Anlauf)


@dataclass(frozen=True)
class SimulationConfig:
    fhem_states: dict[str, str] = field(default_factory=dict)
    fhem_write_timeout: bool = False
    diag_local: bool = True
    diag_dns: bool = True
    diag_targets: dict[str, bool] = field(default_factory=dict)
    qwen_available: bool = False


@dataclass(frozen=True)
class Config:
    min_confidence: float
    fhem: FhemConfig
    rooms: dict[str, Room]
    devices: tuple[Device, ...]
    blocked_terms: tuple[str, ...]
    diagnostics: DiagConfig
    qwen_timeout_s: float
    simulation: SimulationConfig
    audio: AudioConfig = field(default_factory=AudioConfig)


def _state(value: Any) -> str:
    # YAML 1.1 liest on/off ohne Anführungszeichen als Bool.
    if value is True:
        return "on"
    if value is False:
        return "off"
    return str(value).strip().lower()


def _words(values: Any, where: str) -> tuple[str, ...]:
    if not isinstance(values, list) or not values:
        raise ConfigError(f"{where}: Liste mit mindestens einem Eintrag erwartet")
    result = tuple(normalize(str(v)) for v in values)
    if any(not w or " " in w for w in result):
        raise ConfigError(f"{where}: nur einzelne Wörter erlaubt")
    return result


def _ip(value: Any, where: str) -> str:
    try:
        return str(ipaddress.ip_address(str(value)))
    except ValueError:
        raise ConfigError(f"{where}: keine gültige IP-Adresse") from None


def _parse_fhem(f: dict[str, Any]) -> FhemConfig:
    mode = str(f.get("mode", "simulation"))
    if mode not in SUPPORTED_FHEM_MODES:
        raise ConfigError(
            f"fhem.mode '{mode}' ist noch nicht umgesetzt (erlaubt: {', '.join(SUPPORTED_FHEM_MODES)})"
        )
    url = f.get("url")
    if mode != "simulation":
        parsed = urlparse(str(url or ""))
        if parsed.scheme not in ("http", "https") or not parsed.netloc or parsed.query:
            raise ConfigError("fhem.url muss eine http(s)-Adresse ohne Parameter sein")
    return FhemConfig(
        mode=mode,
        url=str(url).rstrip("/") if url else None,
        timeout_s=float(f.get("timeout_s", 3.0)),
        confirm_timeout_s=float(f.get("confirm_timeout_s", 2.0)),
        username=str(f["username"]) if f.get("username") else None,
        password=str(f["password"]) if f.get("password") else None,
    )


def _parse_diag(d: dict[str, Any]) -> DiagConfig:
    mode = str(d.get("mode", "simulation"))
    if mode not in SUPPORTED_DIAG_MODES:
        raise ConfigError(f"diagnostics.mode muss einer von {SUPPORTED_DIAG_MODES} sein")
    targets: list[DiagTarget] = []
    for i, t in enumerate(d.get("targets") or []):
        where = f"diagnostics.targets[{i}]"
        if isinstance(t, str):
            t = {"name": t}
        if not isinstance(t, dict) or not t.get("name"):
            raise ConfigError(f"{where}: name fehlt")
        host = str(t["host"]) if t.get("host") else None
        if host is not None and not _HOST_RE.fullmatch(host):
            raise ConfigError(f"{where}: ungültiger Hostname")
        ip = _ip(t["ip"], where) if t.get("ip") else None
        port = int(t.get("port", 443))
        if not 0 < port < 65536:
            raise ConfigError(f"{where}: ungültiger Port")
        targets.append(DiagTarget(name=str(t["name"]), host=host, ip=ip, port=port))
    router = _ip(d["router"], "diagnostics.router") if d.get("router") else None
    upstream = _ip(d["upstream"], "diagnostics.upstream") if d.get("upstream") else None
    if mode == "real":
        if router is None:
            raise ConfigError("diagnostics.router ist für mode: real erforderlich")
        if not targets or any(t.host is None and t.ip is None for t in targets):
            raise ConfigError("diagnostics.targets brauchen für mode: real jeweils host oder ip")
    return DiagConfig(mode=mode, router=router, upstream=upstream, timeout_s=float(d.get("timeout_s", 2.0)), targets=tuple(targets))


def _parse_audio(a: dict[str, Any]) -> AudioConfig:
    def device(key: str) -> str:
        value = str(a.get(key, "default"))
        if not _ALSA_DEVICE_RE.fullmatch(value):
            raise ConfigError(f"audio.{key}: unzulässiger ALSA-Gerätename")
        return value

    cfg = AudioConfig(
        input=device("input"),
        output=device("output"),
        speech_threshold=int(a.get("speech_threshold", 300)),
        end_silence_ms=int(a.get("end_silence_ms", 700)),
        start_timeout_s=float(a.get("start_timeout_s", 5.0)),
        max_utterance_s=float(a.get("max_utterance_s", 10.0)),
        preroll_ms=int(a.get("preroll_ms", 300)),
        playback_lead_in_ms=int(a.get("playback_lead_in_ms", 0)),
    )
    if not (0 < cfg.speech_threshold < 32768 and 0 < cfg.end_silence_ms <= 5000
            and 0 < cfg.start_timeout_s <= 60 and 0 < cfg.max_utterance_s <= 60 and 0 <= cfg.preroll_ms <= 2000 and 0 <= cfg.playback_lead_in_ms <= 2000):
        raise ConfigError("audio: Werte außerhalb des zulässigen Bereichs")
    return cfg


def parse_config(data: dict[str, Any]) -> Config:
    if not isinstance(data, dict):
        raise ConfigError("Konfiguration muss ein YAML-Objekt sein")

    fhem_cfg = _parse_fhem(data.get("fhem") or {})

    rooms: dict[str, Room] = {}
    for room_id, r in (data.get("rooms") or {}).items():
        if not isinstance(r, dict):
            raise ConfigError(f"rooms.{room_id}: name und aliases erwartet")
        rooms[str(room_id)] = Room(
            id=str(room_id),
            name=str(r.get("name") or room_id),
            aliases=_words(r.get("aliases"), f"rooms.{room_id}.aliases"),
        )

    devices: list[Device] = []
    seen_ids: set[str] = set()
    for i, d in enumerate(data.get("devices") or []):
        where = f"devices[{i}]"
        try:
            dev_id = str(d["id"])
            fhem_name = str(d["fhem_name"])
            room = str(d["room"])
        except (KeyError, TypeError) as exc:
            raise ConfigError(f"{where}: Feld {exc} fehlt") from None
        if dev_id in seen_ids:
            raise ConfigError(f"{where}: doppelte id '{dev_id}'")
        seen_ids.add(dev_id)
        if not _FHEM_NAME_RE.fullmatch(fhem_name):
            raise ConfigError(f"{where}: fhem_name enthält unzulässige Zeichen")
        if room not in rooms:
            raise ConfigError(f"{where}: Raum '{room}' ist nicht unter rooms definiert")
        actions = tuple(_state(a) for a in d.get("actions") or [])
        bad = [a for a in actions if a not in ALLOWED_ACTIONS]
        if bad or not actions:
            raise ConfigError(f"{where}: actions nur aus {ALLOWED_ACTIONS}")
        live_actions = tuple(_state(a) for a in d.get("live_actions") or [])
        if any(a not in actions for a in live_actions):
            raise ConfigError(f"{where}: live_actions muss eine Teilmenge von actions sein")
        devices.append(
            Device(
                id=dev_id,
                label=str(d.get("label") or dev_id),
                fhem_name=fhem_name,
                type=normalize(str(d.get("type", ""))),
                room=room,
                names=_words(d.get("names"), f"{where}.names"),
                actions=actions,
                live_actions=live_actions,
            )
        )

    diag_cfg = _parse_diag(data.get("diagnostics") or {})
    qwen = data.get("qwen") or {}
    sim = data.get("simulation") or {}
    sim_diag = sim.get("diagnostics") or {}

    min_conf = float(data.get("min_confidence", 0.8))
    if not 0.0 <= min_conf <= 1.0:
        raise ConfigError("min_confidence muss zwischen 0 und 1 liegen")

    return Config(
        min_confidence=min_conf,
        fhem=fhem_cfg,
        rooms=rooms,
        devices=tuple(devices),
        blocked_terms=tuple(normalize(str(t)) for t in data.get("blocked_terms") or []),
        diagnostics=diag_cfg,
        qwen_timeout_s=float(qwen.get("timeout_s", 8)),
        audio=_parse_audio(data.get("audio") or {}),
        simulation=SimulationConfig(
            fhem_states={str(k): _state(v) for k, v in (sim.get("fhem_states") or {}).items()},
            fhem_write_timeout=bool(sim.get("fhem_write_timeout", False)),
            diag_local=bool(sim_diag.get("local", True)),
            diag_dns=bool(sim_diag.get("dns", True)),
            diag_targets={str(k): bool(v) for k, v in (sim_diag.get("targets") or {}).items()},
            qwen_available=bool(sim.get("qwen_available", False)),
        ),
    )


def load_config(path: Path) -> Config:
    try:
        data = yaml.safe_load(path.read_text(encoding="utf-8"))
    except OSError as exc:
        raise ConfigError(f"Konfiguration nicht lesbar: {path} ({exc.strerror})") from None
    except yaml.YAMLError as exc:
        raise ConfigError(f"Konfiguration ist kein gültiges YAML: {path}") from exc
    return parse_config(data)
