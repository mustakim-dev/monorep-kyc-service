import time
from typing import Dict, Tuple
from collections import defaultdict

class MetricsRegistry:
    """
    High-Performance Zero-Dependency Prometheus Metrics Registry.
    Tracks real-time HTTP metrics, KYC workflow state counts,
    reviewer actions, queue health, and provider verifications.
    """
    def __init__(self):
        # Counters: (method, endpoint, status_code) -> count
        self.http_requests = defaultdict(int)
        # Latency sum and count: (method, endpoint) -> (total_duration_sec, count)
        self.http_duration = defaultdict(lambda: [0.0, 0])
        # KYC Applications: status -> count
        self.kyc_applications = defaultdict(int)
        # Reviewer Decisions: action -> count
        self.reviewer_decisions = defaultdict(int)
        # Provider Verifications: (provider, status) -> count
        self.provider_verifications = defaultdict(int)
        # Outbox Events: topic -> count
        self.outbox_events = defaultdict(int)
        
        # Gauges
        self.queue_pending_count = 0
        self.queue_sla_breaches_count = 0
        self.queue_active_locks_count = 0

    def record_http_request(self, method: str, endpoint: str, status_code: int, duration_sec: float):
        # Clean endpoint to avoid high-cardinality uuid explosion in Prometheus
        clean_endpoint = endpoint
        for part in endpoint.split("/"):
            if len(part) >= 32 or (len(part) == 36 and "-" in part):
                clean_endpoint = clean_endpoint.replace(part, ":id")
        
        self.http_requests[(method, clean_endpoint, status_code)] += 1
        dur = self.http_duration[(method, clean_endpoint)]
        dur[0] += duration_sec
        dur[1] += 1

    def record_application_created(self, status: str = "DRAFT"):
        self.kyc_applications[status] += 1

    def record_decision(self, action: str):
        self.reviewer_decisions[action] += 1

    def record_provider_call(self, provider: str, status: str):
        self.provider_verifications[(provider, status)] += 1

    def record_outbox_event(self, topic: str):
        self.outbox_events[topic] += 1

    def update_queue_gauges(self, pending: int, sla_breaches: int, active_locks: int):
        self.queue_pending_count = pending
        self.queue_sla_breaches_count = sla_breaches
        self.queue_active_locks_count = active_locks

    def generate_prometheus_text(self) -> str:
        """
        Renders standard text-based Prometheus metrics exposition format (version 0.0.4).
        """
        lines = []

        # 1. HTTP Requests Total
        lines.append("# HELP http_requests_total Total number of HTTP requests handled.")
        lines.append("# TYPE http_requests_total counter")
        for (method, endpoint, status_code), count in sorted(self.http_requests.items()):
            lines.append(f'http_requests_total{{method="{method}",endpoint="{endpoint}",status="{status_code}"}} {count}')

        # 2. HTTP Request Duration Average & Count
        lines.append("# HELP http_request_duration_seconds_total Total duration of HTTP requests in seconds.")
        lines.append("# TYPE http_request_duration_seconds_total counter")
        for (method, endpoint), (total_dur, count) in sorted(self.http_duration.items()):
            lines.append(f'http_request_duration_seconds_total{{method="{method}",endpoint="{endpoint}"}} {total_dur:.4f}')
            lines.append(f'http_request_duration_seconds_count{{method="{method}",endpoint="{endpoint}"}} {count}')

        # 3. KYC Workflow Applications
        lines.append("# HELP kyc_applications_total Total KYC applications by status.")
        lines.append("# TYPE kyc_applications_total counter")
        for status, count in sorted(self.kyc_applications.items()):
            lines.append(f'kyc_applications_total{{status="{status}"}} {count}')

        # 4. Reviewer Decisions
        lines.append("# HELP kyc_reviewer_decisions_total Compliance reviewer decisions by action.")
        lines.append("# TYPE kyc_reviewer_decisions_total counter")
        for action, count in sorted(self.reviewer_decisions.items()):
            lines.append(f'kyc_reviewer_decisions_total{{action="{action}"}} {count}')

        # 5. External Provider Verifications
        lines.append("# HELP kyc_provider_verifications_total External provider verification checks.")
        lines.append("# TYPE kyc_provider_verifications_total counter")
        for (provider, status), count in sorted(self.provider_verifications.items()):
            lines.append(f'kyc_provider_verifications_total{{provider="{provider}",status="{status}"}} {count}')

        # 6. Outbox Events
        lines.append("# HELP kyc_outbox_events_total Dispatched transactional outbox events.")
        lines.append("# TYPE kyc_outbox_events_total counter")
        for topic, count in sorted(self.outbox_events.items()):
            lines.append(f'kyc_outbox_events_total{{topic="{topic}"}} {count}')

        # 7. Queue Health Gauges
        lines.append("# HELP kyc_queue_pending_cases Current count of cases pending review.")
        lines.append("# TYPE kyc_queue_pending_cases gauge")
        lines.append(f'kyc_queue_pending_cases {self.queue_pending_count}')

        lines.append("# HELP kyc_queue_sla_breaches Current count of cases breaching SLA (>24h).")
        lines.append("# TYPE kyc_queue_sla_breaches gauge")
        lines.append(f'kyc_queue_sla_breaches {self.queue_sla_breaches_count}')

        lines.append("# HELP kyc_queue_active_locks Current active reviewer exclusive locks.")
        lines.append("# TYPE kyc_queue_active_locks gauge")
        lines.append(f'kyc_queue_active_locks {self.queue_active_locks_count}')

        return "\n".join(lines) + "\n"

metrics_registry = MetricsRegistry()
