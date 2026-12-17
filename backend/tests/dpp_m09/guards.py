
import socket
from datetime import datetime, timezone

COUNTS = {
    "stripe_facade_requests": 0,
    "stripe_webhook_constructs": 0,
    "stripe_account_guard_calls": 0,
    "stripe_account_guard_identity_reads": 0,
    "stripe_sdk_requests": 0,
    "stripe_context_resolutions": 0,
    "external_socket_connect_attempts": 0,
}
REFUSED = []
LOOPBACK = {"127.0.0.1", "::1", "localhost", "0.0.0.0"}
_installed = {"socket": False, "stripe": False}


class ExternalCallRefused(OSError):
    """Raised instead of any network call outside loopback during the M09 proof."""


def _note(kind, target):
    REFUSED.append({"kind": kind, "target": str(target)[:120], "at": datetime.now(timezone.utc).isoformat()})


def _is_external(address):
    host = address[0] if isinstance(address, tuple) and address else None
    if not isinstance(host, str):
        return False
    host = host.strip("[]")
    return host not in LOOPBACK and not host.startswith("127.")


def install_socket():
    if _installed["socket"]:
        return
    original_connect = socket.socket.connect
    original_connect_ex = socket.socket.connect_ex

    def connect(self, address):
        if self.family in (socket.AF_INET, socket.AF_INET6) and _is_external(address):
            COUNTS["external_socket_connect_attempts"] += 1
            _note("socket", address[0])
            raise ExternalCallRefused("DPP-M09 guard: external connection refused")
        return original_connect(self, address)

    def connect_ex(self, address):
        if self.family in (socket.AF_INET, socket.AF_INET6) and _is_external(address):
            COUNTS["external_socket_connect_attempts"] += 1
            _note("socket", address[0])
            raise ExternalCallRefused("DPP-M09 guard: external connection refused")
        return original_connect_ex(self, address)

    socket.socket.connect = connect
    socket.socket.connect_ex = connect_ex
    _installed["socket"] = True


def install_stripe():
    """Wrap the application's Stripe boundary and the SDK requestor; every call counts and is refused."""
    if _installed["stripe"]:
        return
    from app import stripe_account_guard, stripe_client_facade, stripe_mode
    import stripe._api_requestor as requestor

    def refusing(counter, label):
        def wrapper(*args, **kwargs):
            COUNTS[counter] += 1
            _note(label, args[1] if len(args) > 1 else label)
            raise ExternalCallRefused("DPP-M09 guard: " + label + " refused")
        return wrapper

    stripe_client_facade.Resource._request = refusing("stripe_facade_requests", "stripe_facade_request")
    stripe_client_facade.Webhook.construct_event = staticmethod(refusing("stripe_webhook_constructs", "stripe_webhook_construct"))
    stripe_account_guard.call = refusing("stripe_account_guard_calls", "stripe_account_guard_call")
    stripe_account_guard._retrieve_account_id = refusing("stripe_account_guard_identity_reads", "stripe_account_identity_read")
    original_resolve = stripe_mode.resolve_stripe_context

    def counting_resolve():
        COUNTS["stripe_context_resolutions"] += 1
        return original_resolve()   # raises StripeConfigurationError: no key exists in this process

    stripe_mode.resolve_stripe_context = counting_resolve
    for name in ("request", "request_async", "request_raw", "request_raw_async", "request_stream", "request_stream_async"):
        if hasattr(requestor._APIRequestor, name):
            setattr(requestor._APIRequestor, name, refusing("stripe_sdk_requests", "stripe_sdk_" + name))
    _installed["stripe"] = True


def snapshot():
    stripe_total = (COUNTS["stripe_facade_requests"] + COUNTS["stripe_webhook_constructs"]
                    + COUNTS["stripe_account_guard_calls"] + COUNTS["stripe_account_guard_identity_reads"]
                    + COUNTS["stripe_sdk_requests"])
    return {"counts": dict(COUNTS), "external_stripe_calls": stripe_total, "refused": list(REFUSED),
            "installed": dict(_installed)}
