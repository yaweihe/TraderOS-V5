from __future__ import annotations

from datetime import datetime, timezone
from threading import Lock
from uuid import uuid4


class MarketDataAlertEvaluator:
    """Evaluate provider telemetry using deterministic operational thresholds."""

    def __init__(self, min_attempts: int = 5, warning_success_rate: float = 0.8,
                 critical_success_rate: float = 0.2,
                 warning_average_latency_ms: float = 2000):
        self.min_attempts = max(1, min_attempts)
        self.warning_success_rate = min(1.0, max(0.0, warning_success_rate))
        self.critical_success_rate = min(self.warning_success_rate,
                                         max(0.0, critical_success_rate))
        self.warning_average_latency_ms = max(1.0, warning_average_latency_ms)

    def evaluate(self, metrics: dict, provider_status: list[dict]) -> dict:
        alerts = []
        for provider in provider_status:
            for capability, status in provider["capabilities"].items():
                if status["state"] == "OPEN":
                    alerts.append(self._alert(
                        "CRITICAL", "CIRCUIT_OPEN", provider["provider"], capability,
                        f"数据源已熔断，约 {status['retryAfterSeconds']} 秒后重试。"))
        for row in metrics["providers"]:
            if row["attempts"] < self.min_attempts:
                continue
            rate = row["successRate"]
            if rate is not None and rate < self.warning_success_rate:
                severity = "CRITICAL" if rate < self.critical_success_rate else "WARNING"
                alerts.append(self._alert(
                    severity, "LOW_SUCCESS_RATE", row["provider"], row["capability"],
                    f"近期成功率 {rate:.1%}，共尝试 {row['attempts']} 次。"))
            if row["averageLatencyMs"] > self.warning_average_latency_ms:
                alerts.append(self._alert(
                    "WARNING", "HIGH_AVERAGE_LATENCY", row["provider"], row["capability"],
                    f"平均耗时 {row['averageLatencyMs']:.2f} ms。"))
        overall = ("CRITICAL" if any(item["severity"] == "CRITICAL" for item in alerts)
                   else "WARNING" if alerts else "OK")
        return {"status": overall, "generatedAt": datetime.now(timezone.utc).isoformat(),
                "thresholds": {
                    "minAttempts": self.min_attempts,
                    "warningSuccessRate": self.warning_success_rate,
                    "criticalSuccessRate": self.critical_success_rate,
                    "warningAverageLatencyMs": self.warning_average_latency_ms,
                }, "alerts": alerts}

    @staticmethod
    def _alert(severity: str, code: str, provider: str,
               capability: str, message: str) -> dict:
        return {"severity": severity, "code": code, "provider": provider,
                "capability": capability, "message": message}


class AlertEventTracker:
    """Keep bounded history for alert open and recovery transitions."""

    def __init__(self, max_events: int = 200):
        self.max_events = max(1, max_events)
        self._active: dict[tuple[str, str, str], dict] = {}
        self._history: list[dict] = []
        self._lock = Lock()

    def update(self, evaluation: dict) -> list[dict]:
        now = datetime.now(timezone.utc).isoformat()
        current = {(item["code"], item["provider"], item["capability"]): item
                   for item in evaluation["alerts"]}
        transitions = []
        with self._lock:
            for key, alert in current.items():
                if key not in self._active:
                    event = {"id": str(uuid4()), "status": "OPEN", "occurredAt": now,
                             **alert}
                    self._active[key] = event
                    transitions.append(event)
                else:
                    self._active[key].update(
                        severity=alert["severity"], message=alert["message"], lastSeenAt=now)
            for key in list(self._active):
                if key in current:
                    continue
                opened = self._active.pop(key)
                transitions.append({
                    "id": str(uuid4()), "status": "RECOVERED", "occurredAt": now,
                    "openedAt": opened["occurredAt"], "severity": opened["severity"],
                    "code": opened["code"], "provider": opened["provider"],
                    "capability": opened["capability"], "message": "数据源指标已恢复。",
                })
            self._history.extend(transitions)
            self._history = self._history[-self.max_events:]
        return transitions

    def snapshot(self) -> dict:
        with self._lock:
            return {"scope": "service", "active": list(self._active.values()),
                    "history": list(reversed(self._history))}

    def restore(self, snapshot: dict) -> None:
        """Replace current alert state with a previously persisted snapshot."""
        active = {}
        for event in snapshot.get("active", []):
            key = (event.get("code"), event.get("provider"), event.get("capability"))
            if all(key):
                active[key] = dict(event)
        history = [dict(event) for event in reversed(snapshot.get("history", []))]
        with self._lock:
            self._active = active
            self._history = history[-self.max_events:]
