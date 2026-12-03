import hmac
import hashlib
import ipaddress
import time
import json
import urllib.parse
from typing import Dict, Any, Tuple, Optional


def validate_webhook_url(url: str) -> str:
    """
    SSRF protection for outbound tenant webhooks.
    Requires http(s) and rejects loopback, private, link-local, or cloud-metadata hosts.
    """
    parsed = urllib.parse.urlparse(url.strip())
    if parsed.scheme not in ("http", "https") or not parsed.hostname:
        raise ValueError("Webhook URL must use http:// or https:// with a valid hostname.")

    host = parsed.hostname.lower().strip("[]")
    if host in ("localhost", "0.0.0.0") or host.endswith((".local", ".internal")):
        raise ValueError(f"Webhook host '{host}' is blocked by SSRF policy.")

    try:
        ip_obj = ipaddress.ip_address(host)
        if ip_obj.is_private or ip_obj.is_loopback or ip_obj.is_link_local or ip_obj.is_reserved or ip_obj.is_multicast:
            raise ValueError(f"Webhook IP '{host}' is blocked by SSRF policy.")
    except ValueError as e:
        if "SSRF policy" in str(e):
            raise
    return url.strip()

class WebhookSigner:
    """
    Outbound tenant webhook signer and verifier.
    Generates HMAC-SHA256 signature in X-Feonk-Signature header:
    t={timestamp},v1={signature}
    """
    @staticmethod
    def sign_payload(payload: Dict[str, Any], secret_key: str, timestamp: Optional[int] = None) -> str:
        t = timestamp or int(time.time())
        canonical_json = json.dumps(payload, sort_keys=True, separators=(',', ':'))
        to_sign = f"{t}.{canonical_json}".encode("utf-8")
        signature = hmac.new(secret_key.encode("utf-8"), to_sign, hashlib.sha256).hexdigest()
        return f"t={t},v1={signature}"

    @staticmethod
    def verify_signature(
        payload: Dict[str, Any],
        signature_header: str,
        secret_key: str,
        tolerance_seconds: int = 300
    ) -> bool:
        try:
            parts = dict(item.split("=", 1) for item in signature_header.split(","))
            timestamp = int(parts.get("t", 0))
            expected_sig = parts.get("v1", "")

            # Check timestamp tolerance (prevent replay attacks)
            now = int(time.time())
            if abs(now - timestamp) > tolerance_seconds:
                return False

            canonical_json = json.dumps(payload, sort_keys=True, separators=(',', ':'))
            to_sign = f"{timestamp}.{canonical_json}".encode("utf-8")
            computed_sig = hmac.new(secret_key.encode("utf-8"), to_sign, hashlib.sha256).hexdigest()
            return hmac.compare_digest(expected_sig, computed_sig)
        except Exception:
            return False

webhook_signer = WebhookSigner()
