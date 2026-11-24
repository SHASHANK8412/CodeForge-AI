"""
AIForge Day 29 — Prometheus Alert Rules
========================================
Evaluates Prometheus metrics against configurable alert thresholds.
"""

import logging
from typing import Dict, Any, List, Optional
from datetime import datetime


_logger = logging.getLogger("aiforge.monitoring.alerts")


class AlertRule:
    def __init__(
        self,
        name: str,
        metric_name: str,
        threshold: float,
        operator: str,
        severity: str = "HIGH",
        description: str = ""
    ):
        self.name = name
        self.metric_name = metric_name
        self.threshold = threshold
        self.operator = operator  # '>', '>=', '<', '<='
        self.severity = severity
        self.description = description


DEFAULT_ALERT_RULES = [
    AlertRule(
        name="HighErrorRate",
        metric_name="error_rate_pct",
        threshold=5.0,
        operator=">",
        severity="HIGH",
        description="HTTP error rate exceeds 5% threshold."
    ),
    AlertRule(
        name="HighLatencyP95",
        metric_name="p95_latency_ms",
        threshold=1000.0,
        operator=">",
        severity="HIGH",
        description="P95 HTTP latency exceeds 1000ms SLA."
    ),
    AlertRule(
        name="ApplicationUnavailable",
        metric_name="app_health",
        threshold=1.0,
        operator="<",
        severity="CRITICAL",
        description="One or more core AIForge services reported degraded health."
    ),
    AlertRule(
        name="QueueBacklog",
        metric_name="queue_depth",
        threshold=50.0,
        operator=">",
        severity="MEDIUM",
        description="Background job queue depth exceeds 50 items."
    ),
    AlertRule(
        name="MemoryPressure",
        metric_name="memory_usage_pct",
        threshold=85.0,
        operator=">",
        severity="HIGH",
        description="Memory consumption exceeds 85% threshold."
    ),
]


class AlertEvaluator:
    """
    Compares measured metrics with the alert rules.
    """

    def __init__(self, rules: Optional[List[AlertRule]] = None):
        self.rules = rules or DEFAULT_ALERT_RULES

    def evaluate_system_alerts(self, system_metrics: Dict[str, Any]) -> List[Dict[str, Any]]:
        """
        Evaluate the alert rules against collected platform metrics (MetricsCollector). Rules whose
        metric wasn't measured are skipped.
        """
        # No HTTP error-rate or p95-latency metric is collected, so those rules are skipped
        # rather than fed a different number.
        mapped = {
            "memory_usage_pct": system_metrics.get("memory_usage_pct"),
            "queue_depth": system_metrics.get("queue_length"),
            "app_health": 1.0,  # this process is answering
        }
        return self.evaluate_metrics("platform", {k: v for k, v in mapped.items() if v is not None})

    def evaluate_metrics(
        self,
        project_id: str = "aiforge-demo",
        current_metrics: Optional[Dict[str, float]] = None,
    ) -> List[Dict[str, Any]]:
        metrics = current_metrics or {}          # nothing measured: no alert, and no invented values

        triggered_alerts = []

        for rule in self.rules:
            val = metrics.get(rule.metric_name)
            if val is None:
                continue

            is_triggered = False
            if rule.operator == ">" and val > rule.threshold:
                is_triggered = True
            elif rule.operator == ">=" and val >= rule.threshold:
                is_triggered = True
            elif rule.operator == "<" and val < rule.threshold:
                is_triggered = True
            elif rule.operator == "<=" and val <= rule.threshold:
                is_triggered = True

            if is_triggered:
                alert_evt = {
                    "alert_name": rule.name,
                    "metric": rule.metric_name,
                    "value": val,
                    "threshold": rule.threshold,
                    "severity": rule.severity,
                    "description": rule.description,
                    "timestamp": datetime.now().isoformat()
                }
                triggered_alerts.append(alert_evt)
                _logger.warning(f"[AlertEvaluator] Triggered alert '{rule.name}' for project '{project_id}': value {val} {rule.operator} {rule.threshold}")

        return triggered_alerts


global_alert_evaluator = AlertEvaluator()

