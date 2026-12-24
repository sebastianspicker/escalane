"""Small, dependency-free translation catalogue for the server-rendered UI."""

from __future__ import annotations

from collections.abc import Mapping

DEFAULT_LOCALE = "en"
SUPPORTED_LOCALES = ("en", "de")

CATALOGUE: dict[str, dict[str, str]] = {
    "en": {
        "product_name": "Escalane",
        "brand_tagline": "Alarm intake, acknowledgement, and escalation.",
        "admin": "Administration",
        "sign_in": "Sign in",
        "sign_in_help": (
            "Use the assigned admin key. Your operator name is recorded with each action."
        ),
        "sign_out": "Sign out",
        "admin_key": "Admin key",
        "language": "Language",
        "alarm": "Alarm",
        "status": "Status",
        "created": "Created",
        "person": "Person",
        "room": "Room",
        "source": "Source",
        "severity": "Severity",
        "owner": "Owner",
        "details": "Details",
        "acknowledge": "Acknowledge",
        "resolve": "Resolve",
        "cancel": "Cancel",
        "no_alarms": "No alarms match this view.",
        "alarm_details": "Alarm details",
        "activity": "Activity",
        "note": "Note",
        "optional": "optional",
        "responder_name": "Your name",
        "acknowledge_alarm": "Acknowledge alarm",
        "acknowledge_help": (
            "Acknowledge to tell the desk you have this alarm. "
            "Escalation to the next contact stops."
        ),
        "back_to_worklist": "Back to worklist",
        "error": "Something went wrong",
        "error_help": "The requested action could not be completed.",
        "close": "Close",
        "refresh_available": "New alarm activity. Refresh to see it.",
        "refresh": "Refresh",
        "triggered": "Triggered",
        "acknowledged": "Acknowledged",
        "resolved": "Resolved",
        "cancelled": "Cancelled",
        "required": "required",
        "skip_to_content": "Skip to content",
        "operator_name": "Operator name",
        "search": "Search",
        "apply": "Apply",
        "reason": "Reason",
        "add_note": "Add note",
        "delete": "Delete",
        "cancel_alarm": "Cancel alarm",
        "resolve_alarm": "Resolve alarm",
        "next_page": "Next page",
        "first_page": "First page",
        "configuration_pages": "Configuration pages",
        "older_activity": "Older activity",
        "latest_activity": "Latest activity",
        "loading_activity": "Loading older activity…",
        "activity_load_error": "Activity could not be loaded. Try Older activity again.",
        "no_older_activity": "No older activity.",
        "menu": "Menu",
        "system": "System",
        "simulation": "Simulation",
        "time": "Time",
        "channel": "Channel",
        "result": "Result",
        "clear_notifications": "Clear notifications",
        "no_records": "No records to display.",
        "alarms": "Alarms",
        "configuration": "Configuration",
        "audit_log": "Audit log",
        "primary_navigation": "Primary navigation",
        "configuration_sections": "Configuration sections",
        "signed_in_as": "Signed in as",
        "change_language": "Change",
        "sites": "Sites",
        "rooms": "Rooms",
        "people": "People",
        "devices": "Devices",
        "escalation": "Escalation",
        "import": "Import",
        "search_alarms": "Search alarms",
        "search_hint": "ID, person, room, source, or event",
        "sort_by": "Sort by",
        "order": "Order",
        "newest_first": "Newest first",
        "oldest_first": "Oldest first",
        "all": "All",
        "clear_selection": "Clear selection",
        "theme": "Theme",
        "switch_to_dark_theme": "Switch to dark theme",
        "switch_to_light_theme": "Switch to light theme",
        "apply_filters": "Apply filters",
        "export_csv": "Export CSV",
        "export_json": "Export JSON",
        "select_alarm": "Select alarm {id}",
        "open": "Open",
        "selected_alarms": "selected",
        "action": "Action",
        "required_for_cancel": "required for cancellation",
        "reason_required_for_cancel": "Reason required for cancellation",
        "pagination": "Worklist pages",
        "available_actions": "Available actions",
        "resolve_help": "Close this alarm as resolved. A note can record the outcome.",
        "cancel_help": (
            "Cancel only when the alarm should no longer be handled. A reason is required."
        ),
        "keep_alarm_open": "Keep alarm open",
        "configuration_help": (
            "Maintain versioned operational master data. Changes are recorded in the audit log."
        ),
        "existing_resources": "Existing {resource}",
        "active": "Active",
        "inactive": "Inactive",
        "save_changes": "Save changes",
        "deactivate": "Deactivate",
        "confirm_deactivate": (
            "Deactivate this record? It will no longer be available for new alarms."
        ),
        "confirm_delete": "Delete this inactive record permanently? This action cannot be undone.",
        "add_first_resource": "Use the form to add the first record.",
        "name": "Name",
        "site_id": "Site ID",
        "label": "Label",
        "floor": "Floor",
        "notes": "Notes",
        "display_name": "Display name",
        "role": "Role",
        "phone_mobile": "Mobile phone",
        "phone_ext": "Extension",
        "vendor": "Vendor",
        "model_family": "Model family",
        "mac": "MAC address",
        "account_ext": "Account extension",
        "device_token": "Device token",
        "person_id": "Person ID",
        "room_id": "Room ID",
        "escalation_policy": "Escalation policy",
        "escalation_help": "Review and update the ordered notification targets and delays.",
        "write_only_targets": (
            "Target addresses are write-only. Leave an existing address blank to retain it."
        ),
        "policy_json": "Policy JSON",
        "save_policy": "Save escalation policy",
        "configuration_import": "Configuration import",
        "import_help": "Preview the YAML content and verify its hash before applying it.",
        "preview_ready": "Preview ready",
        "import_created": "{count} new",
        "import_updated": "{count} changed",
        "import_no_records": "This file changes nothing.",
        "import_rejected": "Nothing was imported",
        "incomplete": "Incomplete",
        "alarm_lacks_person": (
            "No active person is assigned. Alarms from this device name nobody, "
            "or a deactivated person. Assign an active person."
        ),
        "alarm_lacks_room": (
            "No active room at an active site is assigned. Alarms from this device name "
            "no room, or a deactivated one. Assign an active room."
        ),
        "content_hash": "Content hash",
        "preview_import": "Preview import",
        "apply_import": "Apply reviewed import",
        "simulation_help": (
            "Messages that the simulated ticket, SMS and Signal connectors received. "
            "Webhooks are not simulated and do not appear here."
        ),
        "simulation_empty_help": "Trigger a simulated alarm to create connector activity.",
        "confirm_clear_notifications": "Clear all simulated notification records?",
        "system_help": "Current readiness and dependency state reported by the service.",
        "activity_help": "Recorded operator changes to the configuration.",
        "activity_empty_help": "Recorded operator changes will appear here.",
        "reference": "Reference",
        "return_to_safe_page": "Return to previous view",
        "saved": "Changes saved.",
        "import_applied": "Configuration imported.",
        "public_alpha_notice": "Public alpha. Not validated for emergency response.",
        "acknowledge_operator_help": "Takes ownership and stops further escalation.",
        "alarm_closed_help": "This alarm is closed. You can still add a note.",
        "open_full_detail": "Open full alarm detail",
        "add_name_or_note": "Add your name or a note",
        "flash_acknowledged": "Alarm acknowledged. Escalation has stopped.",
        "flash_acknowledged_pending": (
            "Alarm acknowledged. Notifications are queued for the worker."
        ),
        "flash_resolved": "Alarm resolved.",
        "flash_resolved_pending": "Alarm resolved. Notifications are queued for the worker.",
        "flash_cancelled": "Alarm cancelled. The reason is recorded in the activity.",
        "flash_cancelled_pending": "Alarm cancelled. Notifications are queued for the worker.",
        "note_added": "Note added to the activity.",
        "alarm_deleted": "Alarm removed from the worklist.",
        "add_sites": "Add site",
        "add_rooms": "Add room",
        "add_people": "Add person",
        "add_devices": "Add device",
        "live_updated": "Live, checked {seconds} s ago",
        "loaded_once": "As of page load",
        "connection_lost": "Connection lost. Data from {time}",
        "session_ended": "Your session has ended. Copy what you typed, then reload to sign in.",
        "most_urgent_first": "Most urgent first",
        "least_urgent_first": "Least urgent first",
        "responder_without_name": "Responder without a name",
        "delete_alarm": "Delete alarm",
        "delete_help": (
            "The alarm disappears from the list and paging stops. The record and your reason "
            "are kept."
        ),
        "keep_alarm": "Keep the alarm",
        "ack_yours": "You have this alarm",
        "ack_yours_help": "Escalation has stopped. Nobody else will be paged.",
        "ack_taken_by": "{name} has this alarm",
        "ack_taken": "This alarm has been acknowledged",
        "ack_taken_since": "Acknowledged",
        "ack_taken_help": "Escalation has stopped.",
        "ack_closed_title": "This alarm is closed",
        "ack_closed_help": "There is nothing more to do here.",
        "ack_note_lost": (
            "Your note was not saved, because the alarm was no longer waiting for someone. "
            "Pass it on directly if it matters."
        ),
        "ack_press_again": (
            "This page was open for a long time. Press the button once more to acknowledge "
            "the alarm."
        ),
        "ack_too_long": "The name or note is too long. Shorten it and try again.",
        "flash_bulk_changed": "{count} changed",
        "flash_bulk_already": "{count} already in that state",
        "flash_bulk_missing": "{count} not found",
        "flash_bulk_refused": "{count} refused because of their state",
        "flash_bulk_pending": "{count} waiting for the worker to notify others",
        "unchanged_triggered": "Nothing changed. The alarm is still waiting for someone.",
        "unchanged_acknowledged": "Nothing changed. This alarm was already acknowledged.",
        "unchanged_resolved": "Nothing changed. This alarm was already resolved.",
        "unchanged_cancelled": "Nothing changed. This alarm was already cancelled.",
        "text_kept_as_note": "Your text was saved as a note.",
        "event_created": "Alarm created",
        "event_step": "Step {step}",
        "event_recipient": "{channel} to {target}",
        "event_unnamed_responder": "A responder without a name",
        "event_unknown_actor": "System",
        "event_ack": "{actor} acknowledged the alarm",
        "event_resolve": "{actor} resolved the alarm",
        "event_cancel": "{actor} cancelled the alarm",
        "event_delete": "{actor} deleted the alarm",
        "channel_sms": "SMS",
        "channel_signal": "Signal",
        "channel_email": "Email",
        "channel_webhook": "Webhook",
        "channel_zammad": "Ticket",
        "channel_none": "Paging",
        "result_ok": "sent",
        "result_error": "failed, will be tried again",
        "result_permanent_error": "failed for good",
        "result_skipped": "not sent",
        "result_exhausted": "no success after several attempts",
        "result_pending": "in progress",
        "system_application": "Application",
        "system_database": "Database",
        "system_redis": "Redis",
        "system_worker": "Worker",
        "system_simulation": "Simulation",
        "state_ok": "OK",
        "state_error": "Error",
        "state_missing": "Not running",
        "state_enabled": "On",
        "state_disabled": "Off",
        "audit_create": "Created {resource}",
        "audit_update": "Changed {resource}",
        "audit_deactivate": "Deactivated {resource}",
        "audit_delete": "Deleted {resource}",
        "audit_import": "Imported {resource}",
        "audit_type_sites": "a site",
        "audit_type_rooms": "a room",
        "audit_type_people": "a person",
        "audit_type_devices": "a device",
        "audit_type_escalation_policy": "the escalation policy",
        "audit_type_configuration": "configuration",
        "call_none": "No alarm is waiting for someone",
        "call_one": "1 alarm is waiting for someone",
        "call_many": "{count} alarms are waiting for someone",
        "call_longest": "Longest wait",
        "section_triggered": "Waiting for someone",
        "section_acknowledged": "Acknowledged, still open",
        "section_closed": "Closed",
        "call_none_help": "New alarms appear here by themselves.",
        "show_all": "Show all",
        "alarm_ago": "Alarm, {time} ago",
        "search_and_filter": "Search and filter",
        "lane_not_yet": "not paged yet",
        "lane_too_old": "Not paged. After 24 hours, paging ends.",
        "result_failed": "failed",
        "signed_out": "Signed out",
        "since": "since",
        "floor_label": "Floor {floor}",
        "room_unknown": "Room unknown",
        "person_unknown": "Person unknown",
        "answered_after": "Acknowledged after",
        "not_answered": "not acknowledged",
        "closed_by_resolved": "Resolved by {name}",
        "closed_by_cancelled": "Cancelled by {name}",
        "close_alarm": "Close this alarm",
        "reset_filters": "Show everything",
        "worker_missing": "The worker is not running. Nobody is being paged.",
        "lane_sent": "{channel} sent",
        "lane_next": "{channel} at",
        "lane_due": "Due now",
        "lane_spared": "Not needed",
        "lane_stop": "Acknowledged",
        "lane_nobody": "Nobody",
        "lane_none": "No contact is set up, so nobody is paged.",
        "lane_earlier": "{count} earlier",
        "lane_later": "{count} more to come",
    },
    "de": {
        "product_name": "Escalane",
        "brand_tagline": "Alarmannahme, Übernahme und Eskalation.",
        "admin": "Verwaltung",
        "sign_in": "Anmelden",
        "sign_in_help": (
            "Verwenden Sie den zugewiesenen Admin-Schlüssel. "
            "Ihr Name wird mit jeder Aktion protokolliert."
        ),
        "sign_out": "Abmelden",
        "admin_key": "Admin-Schlüssel",
        "language": "Sprache",
        "alarm": "Alarm",
        "status": "Status",
        "created": "Erstellt",
        "person": "Person",
        "room": "Raum",
        "source": "Quelle",
        "severity": "Dringlichkeit",
        "owner": "Übernahme",
        "details": "Details",
        "acknowledge": "Übernehmen",
        "resolve": "Abschließen",
        "cancel": "Abbrechen",
        "no_alarms": "Keine Alarme in dieser Ansicht.",
        "alarm_details": "Alarmdetails",
        "activity": "Verlauf",
        "note": "Notiz",
        "optional": "optional",
        "responder_name": "Ihr Name",
        "acknowledge_alarm": "Alarm übernehmen",
        "acknowledge_help": (
            "Übernehmen Sie den Alarm, damit die Leitstelle weiß, dass Sie sich kümmern. "
            "Die Eskalation an den nächsten Kontakt endet."
        ),
        "back_to_worklist": "Zurück zur Übersicht",
        "error": "Etwas ist schiefgelaufen",
        "error_help": "Die gewünschte Aktion konnte nicht abgeschlossen werden.",
        "close": "Schließen",
        "refresh_available": "Neue Alarmaktivität. Aktualisieren Sie die Ansicht.",
        "refresh": "Aktualisieren",
        "triggered": "Ausgelöst",
        "acknowledged": "Übernommen",
        "resolved": "Abgeschlossen",
        "cancelled": "Storniert",
        "required": "erforderlich",
        "skip_to_content": "Zum Inhalt springen",
        "operator_name": "Name der Bedienperson",
        "search": "Suchen",
        "apply": "Ausführen",
        "reason": "Begründung",
        "add_note": "Notiz hinzufügen",
        "delete": "Löschen",
        "cancel_alarm": "Alarm stornieren",
        "resolve_alarm": "Alarm abschließen",
        "next_page": "Nächste Seite",
        "first_page": "Erste Seite",
        "configuration_pages": "Konfigurationsseiten",
        "older_activity": "Ältere Aktivitäten",
        "latest_activity": "Neueste Aktivitäten",
        "loading_activity": "Ältere Aktivitäten werden geladen…",
        "activity_load_error": ("Laden fehlgeschlagen. Erneut Ältere Aktivitäten wählen."),
        "no_older_activity": "Keine älteren Aktivitäten.",
        "menu": "Menü",
        "system": "System",
        "simulation": "Simulation",
        "time": "Zeit",
        "channel": "Kanal",
        "result": "Ergebnis",
        "clear_notifications": "Benachrichtigungen löschen",
        "no_records": "Keine Einträge vorhanden.",
        "alarms": "Alarme",
        "configuration": "Konfiguration",
        "audit_log": "Änderungsprotokoll",
        "primary_navigation": "Hauptnavigation",
        "configuration_sections": "Konfigurationsbereiche",
        "signed_in_as": "Angemeldet als",
        "change_language": "Ändern",
        "sites": "Standorte",
        "rooms": "Räume",
        "people": "Personen",
        "devices": "Geräte",
        "escalation": "Eskalation",
        "import": "Import",
        "search_alarms": "Alarme suchen",
        "search_hint": "ID, Person, Raum, Quelle oder Ereignis",
        "sort_by": "Sortieren nach",
        "order": "Reihenfolge",
        "newest_first": "Neueste zuerst",
        "oldest_first": "Älteste zuerst",
        "all": "Alle",
        "clear_selection": "Auswahl aufheben",
        "theme": "Darstellung",
        "switch_to_dark_theme": "Zum dunklen Design wechseln",
        "switch_to_light_theme": "Zum hellen Design wechseln",
        "apply_filters": "Filter anwenden",
        "export_csv": "CSV exportieren",
        "export_json": "JSON exportieren",
        "select_alarm": "Alarm {id} auswählen",
        "open": "Öffnen",
        "selected_alarms": "ausgewählt",
        "action": "Aktion",
        "required_for_cancel": "bei Stornierung erforderlich",
        "reason_required_for_cancel": "Begründung bei Stornierung erforderlich",
        "pagination": "Seiten der Alarmübersicht",
        "available_actions": "Verfügbare Aktionen",
        "resolve_help": "Schließt den Alarm als erledigt. Eine Notiz kann das Ergebnis festhalten.",
        "cancel_help": (
            "Nur stornieren, wenn der Alarm nicht mehr bearbeitet werden soll. "
            "Eine Begründung ist erforderlich."
        ),
        "keep_alarm_open": "Alarm geöffnet lassen",
        "configuration_help": (
            "Versionierte Betriebsdaten verwalten. Änderungen werden protokolliert."
        ),
        "existing_resources": "Vorhandene {resource}",
        "active": "Aktiv",
        "inactive": "Inaktiv",
        "save_changes": "Änderungen speichern",
        "deactivate": "Deaktivieren",
        "confirm_deactivate": (
            "Diesen Eintrag deaktivieren? Er steht dann für neue Alarme nicht mehr zur Verfügung."
        ),
        "confirm_delete": (
            "Diesen inaktiven Eintrag dauerhaft löschen? "
            "Diese Aktion kann nicht rückgängig gemacht werden."
        ),
        "add_first_resource": "Fügen Sie mit dem Formular den ersten Eintrag hinzu.",
        "name": "Name",
        "site_id": "Standort-ID",
        "label": "Bezeichnung",
        "floor": "Etage",
        "notes": "Notizen",
        "display_name": "Anzeigename",
        "role": "Rolle",
        "phone_mobile": "Mobiltelefon",
        "phone_ext": "Durchwahl",
        "vendor": "Hersteller",
        "model_family": "Modellfamilie",
        "mac": "MAC-Adresse",
        "account_ext": "Konto-Durchwahl",
        "device_token": "Geräte-Token",
        "person_id": "Personen-ID",
        "room_id": "Raum-ID",
        "escalation_policy": "Eskalationsrichtlinie",
        "escalation_help": "Geordnete Benachrichtigungsziele und Verzögerungen prüfen und ändern.",
        "write_only_targets": (
            "Zieladressen sind nur schreibbar. Lassen Sie eine vorhandene Adresse leer, "
            "um sie beizubehalten."
        ),
        "policy_json": "Richtlinie als JSON",
        "save_policy": "Eskalationsrichtlinie speichern",
        "configuration_import": "Konfiguration importieren",
        "import_help": "Prüfen Sie den YAML-Inhalt und seinen Hash, bevor Sie ihn anwenden.",
        "preview_ready": "Vorschau bereit",
        "import_created": "{count} neu",
        "import_updated": "{count} geändert",
        "import_no_records": "Diese Datei ändert nichts.",
        "import_rejected": "Es wurde nichts importiert",
        "incomplete": "Unvollständig",
        "alarm_lacks_person": (
            "Keine aktive Person zugeordnet. Alarme dieses Geräts nennen niemanden oder "
            "eine deaktivierte Person. Ordnen Sie eine aktive Person zu."
        ),
        "alarm_lacks_room": (
            "Kein aktiver Raum an einem aktiven Standort zugeordnet. Alarme dieses Geräts "
            "nennen keinen oder einen deaktivierten Raum. Ordnen Sie einen aktiven Raum zu."
        ),
        "content_hash": "Inhalts-Hash",
        "preview_import": "Import prüfen",
        "apply_import": "Geprüften Import anwenden",
        "simulation_help": (
            "Nachrichten, die die simulierten Konnektoren für Tickets, SMS und Signal erhalten "
            "haben. Webhooks werden nicht simuliert und erscheinen hier nicht."
        ),
        "simulation_empty_help": (
            "Lösen Sie einen simulierten Alarm aus, um Konnektoraktivität zu erzeugen."
        ),
        "confirm_clear_notifications": "Alle simulierten Benachrichtigungseinträge löschen?",
        "system_help": "Aktuelle Bereitschaft und Abhängigkeiten, die der Dienst meldet.",
        "activity_help": "Protokollierte Änderungen an der Konfiguration.",
        "activity_empty_help": "Protokollierte Änderungen werden hier angezeigt.",
        "reference": "Referenz",
        "return_to_safe_page": "Zur vorherigen Ansicht",
        "saved": "Änderungen gespeichert.",
        "import_applied": "Konfiguration importiert.",
        "public_alpha_notice": "Öffentliche Alpha. Nicht für den Notfalleinsatz validiert.",
        "acknowledge_operator_help": "Übernimmt den Alarm und beendet die weitere Eskalation.",
        "alarm_closed_help": "Dieser Alarm ist abgeschlossen. Notizen sind weiterhin möglich.",
        "open_full_detail": "Vollständige Alarmdetails öffnen",
        "add_name_or_note": "Namen oder Notiz hinzufügen",
        "flash_acknowledged": "Alarm übernommen. Die Eskalation ist beendet.",
        "flash_acknowledged_pending": "Alarm übernommen. Benachrichtigungen warten auf den Worker.",
        "flash_resolved": "Alarm abgeschlossen.",
        "flash_resolved_pending": "Alarm abgeschlossen. Benachrichtigungen warten auf den Worker.",
        "flash_cancelled": "Alarm storniert. Der Grund steht im Verlauf.",
        "flash_cancelled_pending": "Alarm storniert. Benachrichtigungen warten auf den Worker.",
        "note_added": "Notiz zum Verlauf hinzugefügt.",
        "alarm_deleted": "Alarm aus der Übersicht entfernt.",
        "add_sites": "Standort hinzufügen",
        "add_rooms": "Raum hinzufügen",
        "add_people": "Person hinzufügen",
        "add_devices": "Gerät hinzufügen",
        "live_updated": "Live, geprüft vor {seconds} s",
        "loaded_once": "Stand beim Laden",
        "connection_lost": "Verbindung verloren. Stand von {time}",
        "session_ended": (
            "Ihre Sitzung ist beendet. Kopieren Sie eingegebenen Text und laden Sie die Seite"
            " dann neu."
        ),
        "most_urgent_first": "Dringendste zuerst",
        "least_urgent_first": "Dringendste zuletzt",
        "responder_without_name": "Hilfsperson ohne Namen",
        "delete_alarm": "Alarm löschen",
        "delete_help": (
            "Der Alarm verschwindet aus der Liste, und niemand wird mehr benachrichtigt. Der "
            "Datensatz und Ihr Grund bleiben erhalten."
        ),
        "keep_alarm": "Alarm behalten",
        "ack_yours": "Sie haben diesen Alarm übernommen",
        "ack_yours_help": "Die Eskalation ist gestoppt. Niemand sonst wird benachrichtigt.",
        "ack_taken_by": "{name} hat diesen Alarm übernommen",
        "ack_taken": "Dieser Alarm ist übernommen",
        "ack_taken_since": "Übernommen",
        "ack_taken_help": "Die Eskalation ist gestoppt.",
        "ack_closed_title": "Dieser Alarm ist abgeschlossen",
        "ack_closed_help": "Hier ist nichts mehr zu tun.",
        "ack_note_lost": (
            "Ihre Notiz wurde nicht gespeichert, weil der Alarm nicht mehr auf jemanden "
            "wartete. Geben Sie wichtige Hinweise direkt weiter."
        ),
        "ack_press_again": (
            "Diese Seite war lange geöffnet. Drücken Sie die Schaltfläche noch einmal, um den"
            " Alarm zu übernehmen."
        ),
        "ack_too_long": (
            "Name oder Notiz ist zu lang. Kürzen Sie den Text und versuchen Sie es erneut."
        ),
        "flash_bulk_changed": "{count} geändert",
        "flash_bulk_already": "{count} bereits in diesem Status",
        "flash_bulk_missing": "{count} nicht gefunden",
        "flash_bulk_refused": "{count} wegen ihres Status abgelehnt",
        "flash_bulk_pending": "{count} warten auf den Worker, der andere benachrichtigt",
        "unchanged_triggered": "Es wurde nichts geändert. Der Alarm wartet noch auf jemanden.",
        "unchanged_acknowledged": "Es wurde nichts geändert. Dieser Alarm war bereits übernommen.",
        "unchanged_resolved": "Es wurde nichts geändert. Dieser Alarm war bereits abgeschlossen.",
        "unchanged_cancelled": "Es wurde nichts geändert. Dieser Alarm war bereits storniert.",
        "text_kept_as_note": "Ihr Text wurde als Notiz gespeichert.",
        "event_created": "Alarm erstellt",
        "event_step": "Stufe {step}",
        "event_recipient": "{channel} an {target}",
        "event_unnamed_responder": "Eine Hilfsperson ohne Namen",
        "event_unknown_actor": "System",
        "event_ack": "{actor} hat den Alarm übernommen",
        "event_resolve": "{actor} hat den Alarm abgeschlossen",
        "event_cancel": "{actor} hat den Alarm storniert",
        "event_delete": "{actor} hat den Alarm gelöscht",
        "channel_sms": "SMS",
        "channel_signal": "Signal",
        "channel_email": "E-Mail",
        "channel_webhook": "Webhook",
        "channel_zammad": "Ticket",
        "channel_none": "Benachrichtigung",
        "result_ok": "gesendet",
        "result_error": "fehlgeschlagen, wird wiederholt",
        "result_permanent_error": "endgültig fehlgeschlagen",
        "result_skipped": "nicht gesendet",
        "result_exhausted": "nach mehreren Versuchen ohne Erfolg",
        "result_pending": "in Arbeit",
        "system_application": "Anwendung",
        "system_database": "Datenbank",
        "system_redis": "Redis",
        "system_worker": "Worker",
        "system_simulation": "Simulation",
        "state_ok": "OK",
        "state_error": "Fehler",
        "state_missing": "Läuft nicht",
        "state_enabled": "An",
        "state_disabled": "Aus",
        "audit_create": "Angelegt: {resource}",
        "audit_update": "Geändert: {resource}",
        "audit_deactivate": "Deaktiviert: {resource}",
        "audit_delete": "Gelöscht: {resource}",
        "audit_import": "Importiert: {resource}",
        "audit_type_sites": "Standort",
        "audit_type_rooms": "Raum",
        "audit_type_people": "Person",
        "audit_type_devices": "Gerät",
        "audit_type_escalation_policy": "Eskalationsregel",
        "audit_type_configuration": "Konfiguration",
        "call_none": "Kein Alarm wartet auf Übernahme",
        "call_one": "1 Alarm wartet auf Übernahme",
        "call_many": "{count} Alarme warten auf Übernahme",
        "call_longest": "Längste Wartezeit",
        "section_triggered": "Wartet auf Übernahme",
        "section_acknowledged": "Übernommen, noch offen",
        "section_closed": "Geschlossen",
        "call_none_help": "Neue Alarme erscheinen hier von selbst.",
        "show_all": "Alle anzeigen",
        "alarm_ago": "Alarm vor {time}",
        "search_and_filter": "Suchen und filtern",
        "lane_not_yet": "noch nicht benachrichtigt",
        "lane_too_old": "Nicht benachrichtigt. Nach 24 Stunden endet die Benachrichtigung.",
        "result_failed": "fehlgeschlagen",
        "signed_out": "Abgemeldet",
        "since": "seit",
        "floor_label": "Etage {floor}",
        "room_unknown": "Raum unbekannt",
        "person_unknown": "Person unbekannt",
        "answered_after": "Übernommen nach",
        "not_answered": "nicht übernommen",
        "closed_by_resolved": "Abgeschlossen von {name}",
        "closed_by_cancelled": "Storniert von {name}",
        "close_alarm": "Diesen Alarm beenden",
        "reset_filters": "Alles anzeigen",
        "worker_missing": "Der Worker läuft nicht. Niemand wird benachrichtigt.",
        "lane_sent": "{channel} gesendet",
        "lane_next": "{channel} um",
        "lane_due": "Jetzt fällig",
        "lane_spared": "Nicht mehr nötig",
        "lane_stop": "Übernommen",
        "lane_nobody": "Niemand",
        "lane_none": "Es ist kein Kontakt eingerichtet, deshalb wird niemand benachrichtigt.",
        "lane_earlier": "{count} davor",
        "lane_later": "{count} weitere danach",
    },
}


def _language_preferences(value: str) -> list[str]:
    """Return primary language codes of an Accept-Language value, most wanted first."""
    weighted: list[tuple[float, str]] = []
    for item in value.split(","):
        tag, _, parameters = item.partition(";")
        name, _, weight = parameters.partition("=")
        try:
            quality = float(weight) if name.strip() == "q" else 1.0
        except ValueError:
            quality = 0.0
        if quality > 0:
            weighted.append((quality, tag.strip().replace("_", "-").split("-", 1)[0].lower()))
    # sorted() is stable, so equal weights keep the order of the header.
    return [language for _quality, language in sorted(weighted, key=lambda item: -item[0])]


def normalise_locale(value: str | None) -> str:
    """Return the first supported language of a locale or an Accept-Language header."""
    for language in _language_preferences(value or DEFAULT_LOCALE):
        if language in SUPPORTED_LOCALES:
            return language
    return DEFAULT_LOCALE


def canonical_locale(value: str | None) -> str:
    """Return the matching supported locale constant, never the caller-supplied string."""
    for locale in SUPPORTED_LOCALES:
        if locale == value:
            return locale
    return DEFAULT_LOCALE


def translate(key: str, locale: str | None = None, **values: object) -> str:
    """Look up *key*, falling back to English and then to the key itself."""
    selected = normalise_locale(locale)
    text = CATALOGUE[selected].get(key, CATALOGUE[DEFAULT_LOCALE].get(key, key))
    return text.format_map(_MissingValues(values))


class _MissingValues(dict[str, object]):
    def __missing__(self, key: str) -> str:
        return "{" + key + "}"


def translation_context(locale: str | None = None) -> Mapping[str, object]:
    """Provide a compact context suitable for Jinja template globals."""
    selected = normalise_locale(locale)
    return {
        "locale": selected,
        "locales": SUPPORTED_LOCALES,
        "t": lambda key, **values: translate(key, selected, **values),
    }
