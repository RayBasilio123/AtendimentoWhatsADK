import logging
import os
from contextlib import contextmanager
from typing import Optional

logger = logging.getLogger(__name__)

_enabled: Optional[bool] = None


def is_enabled() -> bool:
    global _enabled
    if _enabled is None:
        _enabled = bool(
            os.getenv("LANGFUSE_PUBLIC_KEY") and os.getenv("LANGFUSE_SECRET_KEY")
        )
    return _enabled


def get_client():
    """Returns the singleton Langfuse client (v4: get_client())."""
    if not is_enabled():
        return None
    try:
        from langfuse import get_client as lf_get_client
        return lf_get_client()
    except Exception as e:
        logger.warning(f"Langfuse get_client failed: {e}")
        return None


def observe(name: str):
    """Conditional decorator: applies Langfuse @observe if configured."""
    def decorator(func):
        if not is_enabled():
            return func
        try:
            from langfuse import observe as lf_observe   # v4: top-level import
            return lf_observe(name=name)(func)
        except Exception as e:
            logger.warning(f"Langfuse observe decorator failed: {e}")
            return func
    return decorator


@contextmanager
def trace_context(user_id: str, session_id: str, agent: str, metadata: Optional[dict] = None):
    """
    Sets user_id, session_id, tags and metadata using propagate_attributes (v4 API).
    Wrap the body of each @observe-decorated function with this.
    """
    if not is_enabled():
        yield
        return
    try:
        from langfuse import propagate_attributes
        _meta = {k: str(v) for k, v in (metadata or {}).items()}
        with propagate_attributes(
            user_id=user_id,
            session_id=session_id,
            tags=[f"agent:{agent}"],
            metadata=_meta,
        ):
            yield
    except Exception:
        yield


def set_span_input(message: str):
    """
    Overrides the span input to only show the user message.
    Prevents @observe from capturing all function args (which may include PII).
    """
    if not is_enabled():
        return
    try:
        lf = get_client()
        if lf:
            lf.update_current_span(input=message)
    except Exception:
        pass


def get_current_trace_id() -> Optional[str]:
    """Returns the current trace ID from inside an @observe-decorated function."""
    if not is_enabled():
        return None
    try:
        lf = get_client()
        return lf.get_current_trace_id() if lf else None
    except Exception:
        return None


def score_handoff(trace_id: str, phone: str, agent: str):
    """Records a human handoff event as a score on the trace."""
    if not is_enabled() or not trace_id:
        return
    try:
        lf = get_client()
        if lf:
            lf.score_current_trace(
                name="human_handoff",
                value=1.0,
                comment=f"Transferred from {agent} agent — phone {phone}",
            )
    except Exception as e:
        logger.warning(f"Langfuse score failed: {e}")


def flush():
    """Flushes all pending events (call on shutdown)."""
    lf = get_client()
    if lf:
        try:
            lf.flush()
        except Exception:
            pass
