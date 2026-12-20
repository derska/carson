"""Regelbasierte Absichtserkennung.

Reihenfolge (verbindlich):
1. Verdächtige Zeichen oder gesperrte Begriffe  -> gesamte Eingabe ablehnen
2. Lokale Steuerbefehle (strikte Wortliste)      -> Licht schalten
3. Lokale Abfragen                               -> Lichtzustand, Internet
4. Unbekannte Steuerbefehle                      -> lokal ablehnen
5. Alles andere                                  -> allgemeine Frage an Qwen

Steuerbefehle müssen vollständig aus bekannten Wörtern bestehen. Jedes fremde Wort
(z. B. ein angehängter Befehl) führt zur Ablehnung des gesamten Befehls.
"""

from __future__ import annotations

import re
from dataclasses import dataclass

from homeki.config import Config
from homeki.core.normalize import has_suspicious_chars, tokenize

# Fest gesperrt, unabhängig von der Konfiguration: Türen, Tore, Schlösser, Alarm,
# sowie Öffnen/Verriegeln als Verben.
_BLOCKED_PATTERNS = tuple(
    re.compile(p)
    for p in (
        r"tuer(e|en)?$",
        r"^(garagen|hof|garten|einfahrts)?tor(e)?$",
        r"schloss",
        r"schloesser",
        r"riegel",
        r"^(ver|ent)riegel",
        r"^alarm",
        r"^(un)?scharf",
        r"^oeffne",
        r"^(auf|ab|zu)schliess",
        r"^(auf|zu)sperr",
    )
)

SWITCH_VERBS = frozenset({"schalte", "schalt", "schalten", "mach", "mache", "machen", "knipse", "knips"})
COMBINED_VERBS = {
    "einschalten": "on",
    "anschalten": "on",
    "anmachen": "on",
    "anknipsen": "on",
    "ausschalten": "off",
    "ausmachen": "off",
    "ausknipsen": "off",
}
STATE_WORDS = {"ein": "on", "an": "on", "aus": "off", "eingeschaltet": "on", "ausgeschaltet": "off"}
# Verben, die einen Steuerbefehl einleiten, aber (noch) nicht unterstützt werden.
OTHER_CONTROL_VERBS = frozenset(
    {
        "stelle", "stell", "setze", "setz", "set", "starte", "start", "stoppe", "stopp",
        "fahre", "fahr", "dimme", "dimm", "drehe", "dreh", "aktiviere", "deaktiviere",
        "loesche", "fuehre", "schliesse", "schliess", "sperre", "entsperre", "oeffne",
    }
)
FILLER_WORDS = frozenset(
    {
        "bitte", "mal", "jetzt", "doch", "kannst", "du", "wuerdest", "koenntest", "noch",
        "das", "die", "den", "der", "dem", "im", "in", "am", "alle", "sofort",
    }
)
LEADING_POLITE = frozenset({"bitte", "kannst", "du", "wuerdest", "koenntest", "mal", "jetzt", "doch", "hey"})
QUERY_STARTS = frozenset({"ist", "sind", "brennt", "brennen", "leuchtet", "leuchten"})
QUERY_EXTRA = frozenset({"oder", "gerade", "eigentlich", "noch"})
CHAIN_WORDS = frozenset({"und", "dann", "danach", "anschliessend", "sowie", "ausserdem", "oder"})
INTERNET_WORDS = frozenset({"internet", "internetverbindung", "online"})
CANCEL_WORDS = frozenset({"nein", "abbrechen", "abbruch", "vergiss", "egal", "stopp", "nichts"})


@dataclass(frozen=True)
class Intent:
    kind: str  # reject | empty | light_set | light_query | internet | question
    reason: str = ""  # bei reject: zeichen | gesperrt | mehrfach | unbekannt
    action: str | None = None  # on | off
    tokens: tuple[str, ...] = ()
    text: str = ""


def _is_blocked(tokens: list[str], cfg: Config) -> bool:
    for t in tokens:
        if any(p.search(t) for p in _BLOCKED_PATTERNS):
            return True
        if any(term and term in t for term in cfg.blocked_terms):
            return True
    return False


def _device_vocab(cfg: Config) -> set[str]:
    words: set[str] = set()
    for d in cfg.devices:
        words.update(d.names)
        if d.type:
            words.add(d.type)
    for r in cfg.rooms.values():
        words.update(r.aliases)
    return words


def _strip_polite(tokens: list[str]) -> list[str]:
    i = 0
    while i < len(tokens) and tokens[i] in LEADING_POLITE:
        i += 1
    return tokens[i:]


def is_cancel(text: str) -> bool:
    tokens = tokenize(text)
    return bool(tokens) and all(t in CANCEL_WORDS | FILLER_WORDS | {"es"} for t in tokens) and any(
        t in CANCEL_WORDS for t in tokens
    )


def is_followup_answer(text: str, cfg: Config) -> bool:
    """Antwort auf eine Rückfrage: nur Raum-, Geräte-, Zustands- und Füllwörter.

    Nur dann wird sie an den vorherigen (bereits geprüften) Befehl angehängt und das
    Ganze erneut vollständig geprüft. Alles andere gilt als neue Eingabe.
    """
    if has_suspicious_chars(text):
        return False
    tokens = tokenize(text)
    vocab = _device_vocab(cfg) | STATE_WORDS.keys() | FILLER_WORDS
    return bool(tokens) and all(t in vocab for t in tokens) and any(t not in FILLER_WORDS for t in tokens)


def parse(text: str, cfg: Config) -> Intent:
    if has_suspicious_chars(text):
        return Intent("reject", reason="zeichen")

    tokens = tokenize(text)
    if not tokens:
        return Intent("empty")

    if _is_blocked(tokens, cfg):
        return Intent("reject", reason="gesperrt", tokens=tuple(tokens))

    core = _strip_polite(tokens)
    first = core[0] if core else ""
    device_words = _device_vocab(cfg)

    is_switch = first in SWITCH_VERBS or any(t in COMBINED_VERBS for t in tokens)
    if is_switch:
        control_vocab = SWITCH_VERBS | COMBINED_VERBS.keys() | STATE_WORDS.keys() | FILLER_WORDS | device_words
        unknown = [t for t in tokens if t not in control_vocab]
        if unknown:
            reason = "mehrfach" if any(t in CHAIN_WORDS for t in unknown) else "unbekannt"
            return Intent("reject", reason=reason, tokens=tuple(tokens))
        verb_count = sum(1 for t in tokens if t in SWITCH_VERBS or t in COMBINED_VERBS)
        if verb_count > 1:
            return Intent("reject", reason="mehrfach", tokens=tuple(tokens))
        actions = {COMBINED_VERBS[t] for t in tokens if t in COMBINED_VERBS}
        actions |= {STATE_WORDS[t] for t in tokens if t in STATE_WORDS}
        # Kein oder widersprüchlicher Zielzustand ("ein ... aus") -> action None, Nachfrage.
        action = next(iter(actions)) if len(actions) == 1 else None
        return Intent("light_set", action=action, tokens=tuple(tokens))

    if first in OTHER_CONTROL_VERBS:
        return Intent("reject", reason="unbekannt", tokens=tuple(tokens))

    if any(t in INTERNET_WORDS for t in tokens):
        return Intent("internet", tokens=tuple(tokens))

    if first in QUERY_STARTS and any(t in device_words for t in tokens):
        query_vocab = QUERY_STARTS | STATE_WORDS.keys() | FILLER_WORDS | QUERY_EXTRA | device_words
        if all(t in query_vocab for t in tokens):
            return Intent("light_query", tokens=tuple(tokens))

    return Intent("question", tokens=tuple(tokens), text=text.strip())
