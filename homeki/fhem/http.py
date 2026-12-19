"""FHEM-Anbindung über FHEMWEB (HTTP).

Lesen: ausschließlich `jsonlist2 <fhem_name>`.
Schreiben: ausschließlich `set <fhem_name> <on|off>` und nur für Paare, die beim
Erzeugen des Adapters ausdrücklich freigegeben wurden (live_actions je Gerät).
Gerätename und Zustand stammen aus der Konfiguration und werden vor jeder Anfrage
gegen ein striktes Muster geprüft.
CSRF: FHEMWEB liefert das Token im Header X-FHEM-csrfToken; es wird als fwcsrf
mitgeschickt. Bei Ablehnung wird es nur für Leseanfragen neu geholt und wiederholt;
Schreibanfragen werden nie wiederholt.
"""

from __future__ import annotations

import base64
import json
import logging
import re
import socket
import urllib.error
import urllib.parse
import urllib.request
from collections.abc import Callable, Iterable
from dataclasses import dataclass

from homeki.fhem.base import FhemError, FhemTimeout

log = logging.getLogger(__name__)

_NAME_RE = re.compile(r"^[A-Za-z0-9_.]+$")
_WRITE_STATES = frozenset({"on", "off"})


class FhemReadOnly(FhemError):
    """Schreibzugriff ist in diesem Modus nicht erlaubt."""


@dataclass(frozen=True)
class HttpReply:
    status: int
    headers: dict[str, str]  # Schlüssel klein geschrieben
    body: bytes


Transport = Callable[[str, dict[str, str], float], HttpReply]


def urllib_transport(url: str, headers: dict[str, str], timeout_s: float) -> HttpReply:
    req = urllib.request.Request(url, headers=headers, method="GET")
    try:
        with urllib.request.urlopen(req, timeout=timeout_s) as resp:
            return HttpReply(resp.status, {k.lower(): v for k, v in resp.headers.items()}, resp.read())
    except urllib.error.HTTPError as exc:
        return HttpReply(exc.code, {k.lower(): v for k, v in exc.headers.items()}, exc.read() or b"")
    except (TimeoutError, socket.timeout) as exc:
        raise FhemTimeout("Zeitlimit überschritten") from exc
    except urllib.error.URLError as exc:
        if isinstance(exc.reason, (TimeoutError, socket.timeout)):
            raise FhemTimeout("Zeitlimit überschritten") from exc
        raise FhemError("FHEM nicht erreichbar") from exc
    except OSError as exc:
        raise FhemError("FHEM nicht erreichbar") from exc


def normalize_state(raw: str) -> str:
    value = raw.strip().lower()
    return {"???": "unbekannt"}.get(value, value)


class HttpFhem:
    simulated = False

    def __init__(
        self,
        url: str,
        timeout_s: float = 3.0,
        username: str | None = None,
        password: str | None = None,
        transport: Transport = urllib_transport,
        allowed_writes: Iterable[tuple[str, str]] = (),
    ) -> None:
        self.url = url.rstrip("/")
        # Leer = nur lesen. Freigabe erfolgt ausschließlich je (Gerät, Zustand).
        self.allowed_writes = frozenset(
            (n, s) for n, s in allowed_writes if _NAME_RE.fullmatch(n) and s in _WRITE_STATES
        )
        self.timeout_s = timeout_s
        self._transport = transport
        self._headers: dict[str, str] = {}
        if username:
            cred = base64.b64encode(f"{username}:{password or ''}".encode()).decode()
            self._headers["Authorization"] = f"Basic {cred}"
        self._token: str | None = None

    # ------------------------------------------------------------------ intern
    def _get(self, params: dict[str, str]) -> HttpReply:
        query = urllib.parse.urlencode(params)
        return self._transport(f"{self.url}?{query}", dict(self._headers), self.timeout_s)

    def _fetch_token(self) -> str:
        reply = self._get({"XHR": "1"})
        if reply.status == 401:
            raise FhemError("FHEM verlangt eine Anmeldung")
        if reply.status != 200:
            raise FhemError(f"FHEM antwortet mit HTTP {reply.status}")
        # Leer, falls CSRF-Schutz in FHEM abgeschaltet ist.
        return reply.headers.get("x-fhem-csrftoken", "")

    def _command_params(self, command: str) -> dict[str, str]:
        if self._token is None:
            self._token = self._fetch_token()
        params = {"cmd": command, "XHR": "1"}
        if self._token:
            params["fwcsrf"] = self._token
        return params

    def _read_command(self, command: str) -> bytes:
        for attempt in (1, 2):
            reply = self._get(self._command_params(command))
            if reply.status == 200:
                return reply.body
            if reply.status == 400 and attempt == 1:
                # Token vermutlich abgelaufen (FHEM-Neustart): einmal neu holen.
                self._token = None
                continue
            if reply.status == 401:
                raise FhemError("FHEM verlangt eine Anmeldung")
            raise FhemError(f"FHEM antwortet mit HTTP {reply.status}")
        raise FhemError("CSRF-Token wird abgelehnt")

    # ---------------------------------------------------------------- Adapter
    def read_state(self, fhem_name: str) -> str:
        if not _NAME_RE.fullmatch(fhem_name):
            raise FhemError("Ungültiger Gerätename")
        body = self._read_command(f"jsonlist2 {fhem_name}")
        try:
            data = json.loads(body.decode("utf-8", errors="replace"))
            results = data["Results"]
        except (ValueError, KeyError, TypeError) as exc:
            raise FhemError("Unerwartete Antwort von FHEM") from exc
        for entry in results:
            if entry.get("Name") == fhem_name:
                reading = (entry.get("Readings") or {}).get("state") or {}
                value = reading.get("Value") if isinstance(reading, dict) else None
                if value is None:
                    value = (entry.get("Internals") or {}).get("STATE")
                if value is None:
                    raise FhemError("Gerät liefert keinen Zustand")
                return normalize_state(str(value))
        raise FhemError("Gerät in FHEM nicht gefunden")

    def can_write(self, fhem_name: str, state: str) -> bool:
        return (fhem_name, state) in self.allowed_writes

    def set_state(self, fhem_name: str, state: str) -> None:
        if not self.can_write(fhem_name, state):
            raise FhemReadOnly("Schreibzugriff nicht freigegeben")
        # Token vorher holen (Lesezugriff), damit der Schreibbefehl genau einmal gesendet wird.
        params = self._command_params(f"set {fhem_name} {state}")
        reply = self._get(params)  # FhemTimeout wird unverändert weitergereicht
        if reply.status == 400:
            self._token = None  # nächster Versuch holt ein neues Token; hier keine Wiederholung
            raise FhemError("FHEM hat den Befehl abgelehnt (CSRF)")
        if reply.status == 401:
            raise FhemError("FHEM verlangt eine Anmeldung")
        if reply.status != 200:
            raise FhemError(f"FHEM antwortet mit HTTP {reply.status}")
        if reply.body.strip():
            # FHEMWEB liefert bei Erfolg eine leere Antwort, sonst eine Fehlermeldung.
            raise FhemError("FHEM meldet einen Fehler beim Schalten")
