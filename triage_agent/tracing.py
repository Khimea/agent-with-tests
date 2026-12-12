"""OpenTelemetry tracing. The SDK is a hard dependency (it also provides trace ids); an exporter is optional."""
from __future__ import annotations

import os
from contextlib import contextmanager

from opentelemetry.sdk.resources import Resource
from opentelemetry.sdk.trace import TracerProvider
from opentelemetry.sdk.trace.export import SimpleSpanProcessor


def make_tracer(exporter=None, service: str = "triage-agent"):
    """A tracer with its own provider: no global state, so tests and the API never interfere with each other."""
    provider = TracerProvider(resource=Resource.create({"service.name": service}))
    if exporter is not None:
        provider.add_span_processor(SimpleSpanProcessor(exporter))
    return provider.get_tracer("triage_agent")


def otlp_exporter_from_env():
    """An OTLP/HTTP exporter (for Phoenix) when OTEL_EXPORTER_OTLP_ENDPOINT is set, otherwise None."""
    if not os.environ.get("OTEL_EXPORTER_OTLP_ENDPOINT"):
        return None
    try:
        from opentelemetry.exporter.otlp.proto.http.trace_exporter import OTLPSpanExporter
    except ImportError as exc:
        raise RuntimeError("OTEL_EXPORTER_OTLP_ENDPOINT is set but the exporter is missing: "
                           "pip install -e '.[phoenix]'") from exc
    return OTLPSpanExporter()


@contextmanager
def span(tracer, name: str, **attributes):
    """A current span, or a no-op that yields None when there is no tracer."""
    if tracer is None:
        yield None
        return
    with tracer.start_as_current_span(name, attributes=attributes) as active:
        yield active
