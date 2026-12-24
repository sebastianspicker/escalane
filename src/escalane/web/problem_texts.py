"""German texts for the validation messages that the console shows.

The messages are written in English where a rule is checked, and the API and the logs keep
them that way. Only the console translates, message by message. A message without a
translation is shown in English rather than hidden.
"""

from __future__ import annotations

import re

_NAME = r"['\"](.*)['\"]"
# Rules for one field, as they appear behind the place in an import.
_FIELD_RULES = (
    (r"Field required", "fehlt"),
    (r"Extra inputs are not permitted", "ist kein bekanntes Feld"),
    (
        r"must be text, write it in quotes",
        "muss Text sein, setzen Sie den Wert in Anführungszeichen",
    ),
    (r"must be true or false", "muss true oder false sein"),
    (r"must not contain NUL characters", "darf keine NUL-Zeichen enthalten"),
    (r"String should have at least \d+ characters?", "darf nicht leer sein"),
    (r"String should have at most (\d+) characters?", r"darf höchstens \1 Zeichen lang sein"),
    (r"List should have at least (\d+) items? .*", r"braucht mindestens \1 Eintrag"),
    (r"Input should be a valid integer.*", "muss eine ganze Zahl sein"),
    (r"Input should be a valid list", "muss eine Liste sein"),
    (r"Input should be a valid dictionary.*", "muss aus Feldern mit Werten bestehen"),
    (r"Input should be greater than or equal to (\d+)", r"muss mindestens \1 sein"),
    (r"Input should be less than or equal to (\d+)", r"darf höchstens \1 sein"),
    (r"Input should be ('.*') or ('.*')", r"muss einer dieser Werte sein: \1, \2"),
)
_ADDRESS_RULES = (
    (r"is missing", "fehlt"),
    (r"is not a valid URL", "ist keine gültige URL"),
    (r"must be an https:// URL", "muss eine URL mit https:// sein"),
    (
        rf"uses host {_NAME}, which is not in WEBHOOK_ALLOWED_HOSTS",
        r"verwendet den Host „\1“, der nicht in WEBHOOK_ALLOWED_HOSTS steht",
    ),
    (
        r"must not contain a user name or password",
        "darf keinen Benutzernamen und kein Passwort enthalten",
    ),
    (
        r"must not use a private or local address",
        "darf keine private oder lokale Adresse verwenden",
    ),
    (
        r"must be a phone number in international form, such as (.*)",
        r"muss eine Telefonnummer in internationaler Form sein, zum Beispiel \1",
    ),
    (r"must be one email address", "muss genau eine E-Mail-Adresse sein"),
    (
        r"must be a group ID from the Signal bridge or a number that starts with \+",
        "muss eine Gruppen-ID der Signal-Bridge oder eine Nummer sein, die mit + beginnt",
    ),
)
_MESSAGES = (
    (
        rf"Unknown escalation policy {_NAME}\. Only {_NAME} is used\.",
        r"Die Regel „\1“ ist unbekannt. Nur „\2“ wird verwendet.",
    ),
    (
        r"Step 0 needs at least one enabled target\. .*",
        "Stufe 0 braucht mindestens ein aktives Ziel. Sonst wird niemand benachrichtigt, "
        "wenn ein Alarm beginnt.",
    ),
    (
        r"Step 0 uses only (.*), which this server is not set up for\. "
        r"Add a target for one of: (.*)\.",
        r"Stufe 0 verwendet nur \1. Dafür ist dieser Server nicht eingerichtet. "
        r"Ergänzen Sie ein Ziel für einen dieser Kanäle: \2.",
    ),
    (r"Duplicate target ids in step (.*)", r"Stufe \1 nennt ein Ziel mehrfach"),
    (
        r"Duplicate step/target pair: step (.*), target (.*)",
        r"Stufe \1 nennt das Ziel „\2“ mehrfach",
    ),
    (
        r"Conflicting after_seconds values for step (.*): (.*) and (.*)",
        r"Stufe \1 hat verschiedene Werte für after_seconds: \2 und \3",
    ),
    (r"Unknown escalation target ids: (.*)", r"Diese Ziele sind unbekannt: \1"),
    (r"New escalation targets require an address", "Ein neues Ziel braucht eine Adresse"),
    (
        rf"Escalation target {_NAME} needs a new address for its new channel",
        r"Das Ziel „\1“ hat einen neuen Kanal und braucht dafür eine neue Adresse",
    ),
    (
        r"An escalation policy needs at least one step",
        "Eine Eskalationsregel braucht mindestens eine Stufe",
    ),
    (
        r"Policy has changed since it was loaded|Policy changed while it was being updated"
        r"|Policy references changed while it was being updated",
        "Die Regel wurde inzwischen geändert. Laden Sie die Seite neu",
    ),
    (
        rf"Seed repeats the key {_NAME} in line (\d+)",
        r"Der Schlüssel „\1“ kommt mehrfach vor, zuletzt in Zeile \2",
    ),
    (r"Seed repeats a key", "Ein Schlüssel kommt mehrfach vor"),
    (r"YAML aliases are not allowed in seed payloads", "YAML-Aliasse sind nicht erlaubt"),
    (
        r"Seed payload exceeds structural complexity limits",
        "Die Daten sind zu umfangreich oder zu tief verschachtelt",
    ),
    (
        r"Seed payload too large \((\S+) bytes\)\. Maximum allowed: (\S+) bytes",
        r"Die Daten sind zu groß (\1 Bytes). Erlaubt sind höchstens \2 Bytes",
    ),
    (r"Invalid (YAML|JSON) seed payload", r"Der Text ist kein gültiges \1"),
    (
        r"Seed payload must be a JSON/YAML object",
        "Die Daten müssen aus benannten Abschnitten bestehen",
    ),
    (
        r"Seed data conflicts with a concurrent or referenced resource",
        "Die Daten widersprechen vorhandenen Einträgen oder einer gleichzeitigen Änderung",
    ),
    (
        r"Seed data was in use by other work\. Import it again\.",
        "Die Einträge wurden gerade anderweitig verwendet. Importieren Sie die Daten erneut.",
    ),
    (
        r"Seed contains an unknown or unresolved placeholder",
        "Ein Platzhalter ist unbekannt oder auf diesem Server nicht gesetzt",
    ),
    (
        r"Seed placeholder is not allowed at this field",
        "In einem Feld steht ein Platzhalter, der dort nicht erlaubt ist",
    ),
    (r"Seed section (.*) must be a list of records", r"Der Abschnitt \1 muss eine Liste sein"),
    (
        r"SIGNAL_TARGET_GROUP_ID is only allowed for Signal targets",
        "SIGNAL_TARGET_GROUP_ID ist nur bei Signal-Zielen erlaubt",
    ),
    (
        r"Unknown escalation-step placeholder",
        "Der Platzhalter für die Verzögerung einer Stufe ist unbekannt",
    ),
    (
        rf"Device {_NAME} uses the token of device {_NAME}",
        r"Das Gerät „\1“ verwendet das Token des Geräts „\2“",
    ),
    (
        rf"(\S+): {_NAME} cannot be inactive while (\S+) active room\(s\) use it",
        r"\1: „\2“ kann nicht inaktiv sein, solange aktive Räume dazu gehören (\3)",
    ),
    (
        rf"(\S+): {_NAME} cannot be inactive while (\S+) active device\(s\) use it",
        r"\1: „\2“ kann nicht inaktiv sein, solange aktive Geräte dazu gehören (\3)",
    ),
    (
        rf"Active resource cannot reference an inactive or missing parent \((\S+) {_NAME}\)",
        r"Ein aktiver Eintrag verweist auf einen inaktiven oder fehlenden: \1 „\2“",
    ),
)
_ADDRESS = re.compile(rf"Address of escalation target {_NAME} (.*)")
_IMPORT_PREFIX = "Invalid seed. "
_MORE = re.compile(r" \(and (\d+) more\)$")


def _translated(message: str, rules: tuple[tuple[str, str], ...]) -> str:
    for pattern, text in rules:
        match = re.fullmatch(pattern, message, re.DOTALL)
        if match:
            return match.expand(text)
    return message


def _import_problems(message: str) -> str:
    more = _MORE.search(message)
    listed = message[: more.start()] if more else message
    problems = []
    for problem in listed.split("; "):
        place, separator, rule = problem.partition(": ")
        problems.append(f"{place}{separator}{_translated(rule, _FIELD_RULES)}")
    text = "Die Daten sind ungültig. " + "; ".join(problems)
    return f"{text} (und {more[1]} weitere)" if more else text


def problem_text(message: str, locale: str) -> str:
    """Return a validation message in the language of the page."""
    if locale != "de":
        return message
    if message.startswith(_IMPORT_PREFIX):
        return _import_problems(message.removeprefix(_IMPORT_PREFIX))
    address = _ADDRESS.fullmatch(message)
    if address:
        rule = _translated(address[2], _ADDRESS_RULES)
        return f"Die Adresse des Ziels „{address[1]}“ {rule}"
    return _translated(message, _MESSAGES)
