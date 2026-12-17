"""OpenTelemetry set-up and the custom metric catalogue (section 7.3).

Exports to Application Insights when APPLICATIONINSIGHTS_CONNECTION_STRING is set and/or to an OTLP collector when
OTEL_EXPORTER_OTLP_ENDPOINT is set; with neither, the API calls are no-ops.
"""
import logging
import os
from contextlib import contextmanager

from opentelemetry import metrics, propagate, trace
from opentelemetry.trace import SpanKind, Status, StatusCode

from common import context

_ready = False


class ScrubExceptions(logging.Filter):
    """The exporter would send the exception message; drop it (it can contain row values), keep the type."""

    def filter(self, record: logging.LogRecord) -> bool:
        if record.exc_info and record.exc_info[0]:
            record.exception_type = record.exc_info[0].__name__
            record.exc_info = None
        record.__dict__.pop("fields", None)
        return True


def setup_telemetry(service_name: str) -> None:
    global _ready
    if _ready:
        return
    _ready = True
    os.environ.setdefault("OTEL_SERVICE_NAME", service_name)
    from opentelemetry.sdk.metrics import Histogram
    from opentelemetry.sdk.metrics.view import ExplicitBucketHistogramAggregation, View

    views = [View(instrument_type=Histogram, instrument_name="sh.*", aggregation=ExplicitBucketHistogramAggregation(
        [5, 10, 25, 50, 100, 250, 500, 800, 1000, 2500, 5000, 10000, 30000, 60000, 300000, 900000, 3600000]))]
    conn = os.environ.get("APPLICATIONINSIGHTS_CONNECTION_STRING")
    otlp = os.environ.get("OTEL_EXPORTER_OTLP_ENDPOINT")
    if conn:
        from azure.monitor.opentelemetry import configure_azure_monitor
        configure_azure_monitor(
            connection_string=conn, logger_name="smarthospital", views=views, enable_live_metrics=True,
            sampling_ratio=float(os.environ.get("TRACE_SAMPLING_RATIO") or 1.0),
            instrumentation_options={k: {"enabled": False} for k in (
                "django", "flask", "psycopg2", "requests", "urllib", "urllib3", "fastapi", "azure_sdk")})
        for h in logging.getLogger("smarthospital").handlers:
            h.addFilter(ScrubExceptions())
    elif otlp:
        from opentelemetry.exporter.otlp.proto.grpc.metric_exporter import OTLPMetricExporter
        from opentelemetry.sdk.metrics import MeterProvider
        from opentelemetry.sdk.metrics.export import PeriodicExportingMetricReader
        from opentelemetry.sdk.resources import Resource
        from opentelemetry.sdk.trace import TracerProvider
        res = Resource.create({"service.name": service_name})
        trace.set_tracer_provider(TracerProvider(resource=res))
        metrics.set_meter_provider(MeterProvider(
            [PeriodicExportingMetricReader(OTLPMetricExporter(insecure=True), 15000)], resource=res, views=views))
    if otlp:
        from opentelemetry.exporter.otlp.proto.grpc.trace_exporter import OTLPSpanExporter
        from opentelemetry.sdk.trace.export import BatchSpanProcessor
        trace.get_tracer_provider().add_span_processor(BatchSpanProcessor(OTLPSpanExporter(insecure=True)))
    if conn or otlp:
        from opentelemetry.instrumentation.httpx import HTTPXClientInstrumentor
        HTTPXClientInstrumentor().instrument(skip_dep_check=True)


tracer = trace.get_tracer("smarthospital")
meter = metrics.get_meter("smarthospital")

appointments_booked = meter.create_counter("sh.appointments.booked")
appointments_noshow = meter.create_counter("sh.appointments.noshow")
opd_wait_ms = meter.create_histogram("sh.opd.wait_ms", unit="ms")
lab_turnaround_ms = meter.create_histogram("sh.lab.turnaround_ms", unit="ms")
lab_critical_alerts = meter.create_counter("sh.lab.critical_alerts")
lab_critical_ack_ms = meter.create_histogram("sh.lab.critical_ack_ms", unit="ms")
lab_critical_delivery_ms = meter.create_histogram("sh.lab.critical_delivery_ms", unit="ms")
lab_delivery_ms = meter.create_histogram("sh.lab.delivery_ms", unit="ms")
prescriptions_issued = meter.create_counter("sh.prescriptions.issued")
stock_low = meter.create_counter("sh.pharmacy.stock_low")
beds_occupancy = meter.create_gauge("sh.beds.occupancy_ratio")
invoices_generated = meter.create_counter("sh.invoices.generated")
events_published = meter.create_counter("sh.events.published")
events_consumed = meter.create_counter("sh.events.consumed")
events_dead_lettered = meter.create_counter("sh.events.dead_lettered")
events_latency_ms = meter.create_histogram("sh.events.latency_ms", unit="ms")
events_active = meter.create_gauge("sh.events.active_messages")
events_dlq = meter.create_gauge("sh.events.dlq_messages")
events_oldest_ms = meter.create_gauge("sh.events.oldest_age_ms", unit="ms")
outbox_backlog = meter.create_gauge("sh.events.outbox_backlog")
agent_runs = meter.create_counter("sh.agent.runs")
agent_duration_ms = meter.create_histogram("sh.agent.duration_ms", unit="ms")
guardrail_blocks = meter.create_counter("sh.agent.guardrail_blocks")
agent_approvals = meter.create_counter("sh.agent.approvals")
approval_wait_ms = meter.create_histogram("sh.agent.approval_wait_ms", unit="ms")
rag_latency_ms = meter.create_histogram("sh.rag.latency_ms", unit="ms")
rag_requests = meter.create_counter("sh.rag.requests")
llm_tokens = meter.create_counter("sh.llm.tokens")
llm_errors = meter.create_counter("sh.llm.errors")
llm_latency_ms = meter.create_histogram("sh.llm.latency_ms", unit="ms")
auth_failures = meter.create_counter("sh.auth.failures")
circuit_events = meter.create_counter("sh.http.circuit_events")
cache_requests = meter.create_counter("sh.cache.requests")
notifications_sent = meter.create_counter("sh.notifications.sent")


@contextmanager
def span(name: str, kind: SpanKind = SpanKind.INTERNAL, parent=None, **attrs):
    """Span with correlation id; exceptions set the status and error code but never their message."""
    with tracer.start_as_current_span(name, context=parent, kind=kind, record_exception=False,
                                      set_status_on_exception=False) as s:
        s.set_attribute("correlation_id", context.correlation_id.get())
        for k, v in attrs.items():
            if v is not None:
                s.set_attribute(k, v)
        try:
            yield s
        except Exception as e:
            s.set_status(Status(StatusCode.ERROR))
            s.set_attribute("error_code", str(getattr(e, "code", "") or type(e).__name__))
            raise


def current_traceparent() -> str:
    carrier: dict[str, str] = {}
    propagate.inject(carrier)
    return carrier.get("traceparent", "")


def context_from(traceparent: str | None):
    return propagate.extract({"traceparent": traceparent}) if traceparent else None
