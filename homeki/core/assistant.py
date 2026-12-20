"""Fachliche Logik: Absicht auswerten, Berechtigung prüfen, Adapter aufrufen, antworten."""

from __future__ import annotations

import logging
import time
from collections.abc import Callable
from dataclasses import dataclass

from homeki.config import Config, Device
from homeki.core.dialog import Conversation
from homeki.core.intents import Intent, is_cancel, is_followup_answer, parse
from homeki.diagnostics.base import DiagnosticsAdapter, summarize
from homeki.fhem.base import FhemAdapter, FhemError
from homeki.qwen.base import QwenAdapter, QwenUnavailable

log = logging.getLogger(__name__)

_NOTHING_DONE = "Es wurde nichts geschaltet."
_STATE_WORD = {"on": "eingeschaltet", "off": "ausgeschaltet"}


def _cap(text: str) -> str:
    return text[:1].upper() + text[1:]


@dataclass(frozen=True)
class Response:
    text: str
    kind: str  # action | status | clarify | reject | answer | unavailable | unclear | error
    simulated: bool = False
    followup: bool = False  # Rückfrage offen: die nächste Eingabe darf sie beantworten


class Assistant:
    def __init__(
        self,
        config: Config,
        fhem: FhemAdapter,
        diagnostics: DiagnosticsAdapter,
        qwen: QwenAdapter,
        sleep: Callable[[float], None] = time.sleep,
        confirm_interval_s: float = 0.25,
    ) -> None:
        self.cfg = config
        self.fhem = fhem
        self.diagnostics = diagnostics
        self.qwen = qwen
        self._sleep = sleep
        self._confirm_interval_s = confirm_interval_s

    # ------------------------------------------------------------------ Einstieg
    def handle(self, text: str, confidence: float = 1.0, conversation: Conversation | None = None) -> Response:
        started = time.monotonic()
        pending = conversation.pop_pending() if conversation else None
        if pending is not None:
            if is_cancel(text):
                log.info("intent=abbruch antwort=clarify")
                return Response("Gut, abgebrochen. " + _NOTHING_DONE, "clarify")
            if is_followup_answer(text, self.cfg):
                text = f"{pending} {text}"
        intent = parse(text, self.cfg)
        response = self._dispatch(intent, confidence)
        if conversation is not None and response.followup:
            conversation.set_pending(text)
        # Bewusst ohne Eingabetext oder Antwort: nur Art und Laufzeit.
        log.info(
            "intent=%s reason=%s antwort=%s dauer_ms=%.1f",
            intent.kind,
            intent.reason or "-",
            response.kind,
            (time.monotonic() - started) * 1000,
        )
        return response

    def _dispatch(self, intent: Intent, confidence: float) -> Response:
        if intent.kind == "empty":
            return Response("Ich habe nichts verstanden.", "clarify")
        if intent.kind == "reject":
            return self._reject(intent.reason)
        if confidence < self.cfg.min_confidence:
            return Response(
                "Ich bin mir nicht sicher, ob ich dich richtig verstanden habe. "
                "Bitte wiederhole es. " + _NOTHING_DONE,
                "clarify",
            )
        if intent.kind == "light_set":
            return self._light_set(intent)
        if intent.kind == "light_query":
            return self._light_query(intent)
        if intent.kind == "internet":
            return self._internet()
        return self._question(intent)

    # ------------------------------------------------------------- Ablehnungen
    @staticmethod
    def _reject(reason: str) -> Response:
        texts = {
            "gesperrt": "Das führe ich aus Sicherheitsgründen nicht aus. "
            "Türen, Tore, Schlösser und Alarmanlagen sind gesperrt.",
            "zeichen": "Die Eingabe enthält unzulässige Zeichen und wird komplett abgelehnt.",
            "mehrfach": "Bitte immer nur einen Befehl auf einmal. Der gesamte Befehl wurde abgelehnt.",
            "unbekannt": "Diesen Steuerbefehl kenne ich nicht.",
        }
        return Response(f"{texts.get(reason, 'Abgelehnt.')} {_NOTHING_DONE}", "reject")

    # ---------------------------------------------------------- Geräteauswahl
    def _resolve(self, tokens: tuple[str, ...]) -> tuple[Device | None, Response | None]:
        rooms = [r for r in self.cfg.rooms.values() if any(a in tokens for a in r.aliases)]
        if len(rooms) > 1:
            return None, Response("Bitte nenne nur einen Raum. " + _NOTHING_DONE, "clarify")
        room = rooms[0] if rooms else None

        matches = [
            d for d in self.cfg.devices if any(n in tokens for n in d.names) or (d.type and d.type in tokens)
        ]
        if room is not None:
            matches = [d for d in matches if d.room == room.id]

        if not matches:
            where = f" im Raum {room.name}" if room else ""
            return None, Response(f"Ich finde kein passendes Gerät{where}. " + _NOTHING_DONE, "clarify")
        if len(matches) > 1:
            names = sorted({self.cfg.rooms[d.room].name for d in matches})
            if len(names) == len(matches):
                question = "In welchem Raum? " + " oder ".join(names) + "?"
            else:
                question = "Welches Gerät meinst du? " + " oder ".join(d.label for d in matches) + "?"
            return None, Response(question + " " + _NOTHING_DONE, "clarify", followup=True)
        return matches[0], None

    # ---------------------------------------------------------------- Schalten
    def _light_set(self, intent: Intent) -> Response:
        device, problem = self._resolve(intent.tokens)
        if problem:
            return problem
        assert device is not None
        if intent.action is None:
            return Response(
                f"Soll ich {device.label} ein- oder ausschalten? " + _NOTHING_DONE, "clarify", followup=True
            )
        if intent.action not in device.actions:
            return Response(
                f"Diese Aktion ist für {device.label} nicht freigegeben. " + _NOTHING_DONE, "reject"
            )

        if not self.fhem.can_write(device.fhem_name, intent.action):
            return Response(
                f"Das Schalten von {device.label} ist noch nicht freigegeben. " + _NOTHING_DONE,
                "reject",
            )

        target = intent.action
        sim = self.fhem.simulated
        try:
            self.fhem.set_state(device.fhem_name, target)
            send_failed = False
        except FhemError as exc:
            # Keine Wiederholung: nur einmal nachlesen.
            log.warning("fhem_schreiben_fehlgeschlagen geraet=%s fehler=%s", device.id, type(exc).__name__)
            send_failed = True

        confirmed = self._confirm(device, target)

        if confirmed:
            return Response(f"{_cap(device.label)} ist jetzt {_STATE_WORD[target]}.", "action", sim)
        if send_failed:
            return Response(
                f"FHEM hat nicht geantwortet. Ob {device.label} {_STATE_WORD[target]} ist, ist unklar. "
                "Ich habe es nicht erneut versucht. Bitte prüfe den Zustand.",
                "unclear",
                sim,
            )
        return Response(
            f"Der Befehl für {device.label} wurde gesendet, der neue Zustand ist aber nicht "
            "bestätigt. Das Ergebnis ist unklar.",
            "unclear",
            sim,
        )

    def _confirm(self, device: Device, target: str) -> bool:
        """Zustand nachlesen, bis er bestätigt ist oder das Zeitlimit abläuft. Nur Lesezugriffe."""
        deadline = time.monotonic() + self.cfg.fhem.confirm_timeout_s
        while True:
            try:
                if self.fhem.read_state(device.fhem_name) == target:
                    return True
            except FhemError as exc:
                log.warning("fhem_nachlesen_fehlgeschlagen geraet=%s fehler=%s", device.id, type(exc).__name__)
            if time.monotonic() + self._confirm_interval_s > deadline:
                return False
            self._sleep(self._confirm_interval_s)

    # ---------------------------------------------------------------- Abfragen
    def _light_query(self, intent: Intent) -> Response:
        device, problem = self._resolve(intent.tokens)
        if problem:
            return Response(problem.text.replace(" " + _NOTHING_DONE, ""), problem.kind, followup=problem.followup)
        assert device is not None
        sim = self.fhem.simulated
        try:
            state = self.fhem.read_state(device.fhem_name)
        except FhemError:
            return Response(f"Ich konnte nicht abfragen, ob {device.label} an ist. FHEM antwortet nicht.", "error", sim)
        word = _STATE_WORD.get(state, "in einem unbekannten Zustand" if state == "unbekannt" else f"im Zustand '{state}'")
        return Response(f"{_cap(device.label)} ist {word}.", "status", sim)

    def _internet(self) -> Response:
        result = self.diagnostics.run()
        _status, text = summarize(result)
        return Response(text, "status", self.diagnostics.simulated)

    # ------------------------------------------------------------------- Qwen
    def _question(self, intent: Intent) -> Response:
        try:
            answer = self.qwen.ask(intent.text, timeout_s=self.cfg.qwen_timeout_s)
        except QwenUnavailable:
            return Response(
                "Allgemeine Fragen kann ich gerade nicht beantworten, weil der Rechner dafür nicht "
                "erreichbar ist. Licht und Statusabfragen funktionieren weiterhin.",
                "unavailable",
                self.qwen.simulated,
            )
        # Reiner Ausgabetext; wird nie als Befehl interpretiert.
        return Response(answer, "answer", self.qwen.simulated)
