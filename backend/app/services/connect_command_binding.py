
import hashlib
import hmac
import json

PREVIOUS_KEYS: tuple[bytes, ...] = ()


class BindingUnavailable(RuntimeError):
    pass


def _json(value):
    return json.dumps(value, sort_keys=True, separators=(",", ":"), default=str).encode()


def derive_key(secret):
    if not isinstance(secret, str) or len(secret.encode()) < 32 or secret == "change-me":
        raise BindingUnavailable("signing key unavailable")
    return hashlib.sha256(b"dpp-c5a-command-key-v1\0" + secret.encode()).digest()


def key_id(key):
    return "hmac.v1." + hashlib.sha256(key).hexdigest()[:16]


def bind(key, domain, value):
    return hmac.new(key, b"dpp-c5a-v1\0" + domain.encode() + b"\0" + _json(value), hashlib.sha256).digest()


def matches(prior_key_id, prior_binding, current_key, domain, value):
    """True when the recorded binding equals this content under the key that signed it."""
    for key in (current_key, *PREVIOUS_KEYS):
        if key_id(key) == prior_key_id:
            return hmac.compare_digest(bytes(prior_binding), bind(key, domain, value))
    return False
