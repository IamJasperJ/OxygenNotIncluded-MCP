"""Protocol diagnostic ratings and arrival/escalation tracking for the mock."""

from .protocol import JsonObject
from .text import strip_tags

OPINION_SEVERITY: dict[str, str | None] = {
    "Unset": None,
    "DuplicantThreatening": "critical",
    "Bad": "critical",
    "Warning": "warning",
    "Concern": "info",
    "Suggestion": "info",
    "Tutorial": None,
    "Normal": None,
    "Good": None,
}
NOTIFICATION_SEVERITY = {
    "DuplicantThreatening": "critical", "Bad": "warning", "BadMinor": "info", "Tutorial": "info",
}
SEVERITY_RANK = {"info": 1, "warning": 2, "critical": 3}


class DiagnosticAlerts:
    def __init__(self) -> None:
        self.current: list[JsonObject] = []
        self._previous: dict[tuple[str, str, str], int] = {}
        self._world_id: int | None = None

    def reset(self) -> None:
        self.current = []
        self._previous = {}
        self._world_id = None

    @staticmethod
    def identity(alert: JsonObject) -> tuple[str, str, str]:
        return alert["source"], alert["kind"], alert["text"] if alert["source"] == "notification" else ""

    def sample(
        self, world_id: int, diagnostics: dict[str, JsonObject], notifications: list[JsonObject]
    ) -> list[JsonObject]:
        baseline = self._world_id == world_id
        alerts = []
        for kind, result in diagnostics.items():
            severity = OPINION_SEVERITY[result["opinion"]]
            if severity is None:
                continue
            message = strip_tags(result.get("message", ""))
            if not message.strip():
                message = strip_tags(result["name"])
            # Display settings only affect the player's UI, not diagnostic availability.
            alerts.append(dict(source="diagnostic", kind=kind, severity=severity, text=message, count=1))
        grouped: dict[tuple[str, str], JsonObject] = {}
        for notification in notifications:
            severity = NOTIFICATION_SEVERITY.get(notification["type"])
            if severity is None or not notification.get("ready", True):
                continue
            kind = "Notification:" + notification["type"]
            message = strip_tags(notification["text"])
            key = kind, message
            if key in grouped:
                grouped[key]["count"] += 1
            else:
                grouped[key] = dict(source="notification", kind=kind, severity=severity, text=message, count=1)
        alerts.extend(grouped.values())
        alerts.sort(key=lambda alert: (
            -SEVERITY_RANK[alert["severity"]], alert["source"] != "diagnostic", alert["kind"], alert["text"],
        ))
        ranks = {self.identity(alert): SEVERITY_RANK[alert["severity"]] for alert in alerts}
        changed = [
            alert for alert in alerts
            if baseline and ranks[self.identity(alert)] > self._previous.get(self.identity(alert), 0)
        ]
        self.current = alerts
        self._previous = ranks
        self._world_id = world_id
        return changed
