"""OpenTelemetry spans and Prometheus counters for the coordinator.

Spans are no-ops unless OTEL_EXPORTER_OTLP_ENDPOINT is set. Span attributes carry identifiers,
tokens and outcome codes only: never holder payloads, notes or secrets.
"""

import os

from opentelemetry import trace
from opentelemetry.sdk.resources import Resource
from opentelemetry.sdk.trace import TracerProvider
from opentelemetry.sdk.trace.export import BatchSpanProcessor
from prometheus_client import Counter

tracer = trace.get_tracer("p28.coordinator")
LEASE_OPERATIONS = Counter(
    "p28_lease_operations_total", "Lease operations by kind and outcome", ["operation", "outcome"]
)
FENCED_WRITES = Counter("p28_fenced_writes_total", "Fenced writes by outcome", ["outcome"])


def configure_tracing() -> TracerProvider | None:
    endpoint = os.getenv("OTEL_EXPORTER_OTLP_ENDPOINT")
    if not endpoint:
        return None
    from opentelemetry.exporter.otlp.proto.http.trace_exporter import OTLPSpanExporter

    provider = TracerProvider(resource=Resource.create({"service.name": "p28-task-coordinator"}))
    provider.add_span_processor(
        BatchSpanProcessor(OTLPSpanExporter(endpoint=f"{endpoint}/v1/traces"))
    )
    trace.set_tracer_provider(provider)
    return provider
