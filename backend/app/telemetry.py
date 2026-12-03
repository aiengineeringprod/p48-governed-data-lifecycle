"""Traces and metrics. Counters never carry dataset content, only stage and rule names."""

import os

from opentelemetry import trace
from opentelemetry.sdk.resources import Resource
from opentelemetry.sdk.trace import TracerProvider
from prometheus_client import Counter

tracer = trace.get_tracer("p48-governed-data-lifecycle", "1.0.0")
stage_transitions = Counter(
    "p48_stage_transitions",
    "Lifecycle stage transitions by stage and outcome",
    ["stage", "outcome"],
)
policy_denials = Counter("p48_policy_denials", "Governance denials by rule", ["rule"])
audit_events = Counter("p48_audit_events", "Audit events appended", ["event_type"])
operation_retries = Counter(
    "p48_operation_retries", "Retries of guarded external operations", ["operation"]
)
operation_outcomes = Counter(
    "p48_operation_outcomes",
    "Guarded operation outcomes: completed, unknown_outcome, timeout, failed",
    ["operation", "outcome"],
)


def configure_tracing():
    endpoint = os.getenv("OTEL_EXPORTER_OTLP_ENDPOINT")
    provider = TracerProvider(
        resource=Resource.create({"service.name": "p48-governed-data-lifecycle"})
    )
    trace.set_tracer_provider(provider)
    if not endpoint:
        return provider
    from opentelemetry.exporter.otlp.proto.http.trace_exporter import OTLPSpanExporter
    from opentelemetry.sdk.trace.export import BatchSpanProcessor

    provider.add_span_processor(
        BatchSpanProcessor(OTLPSpanExporter(endpoint=f"{endpoint.rstrip('/')}/v1/traces"))
    )
    return provider
