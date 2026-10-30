"""
SmsNotificationEngine — LOCAL HARDWARE GATEWAY outbound SMS pipeline.

Ported from The Exchange Alliance (2026-02) — vendor-agnostic dispatch
through SMSGate Cloud (preferred) or a LAN-hosted Android gateway.

For NEX we use SMSGate Cloud exclusively (no LAN dependency). Set:
    SMS_ENABLED=true
    SMSGATE_USERNAME=<cloud username>
    SMSGATE_PASSWORD=<cloud password>
    ADMIN_ALERT_PHONES=+1XXXXXXXXXX,+1YYYYYYYYYY

Public API is unchanged from the original — every existing caller
keeps working with zero code changes.

    engine = SmsNotificationEngine(db)
    await engine.send(
        recipient_phone="+15125551234",
        recipient_name="Jane Doe",
        message_body="Hello Jane, ...",
        sms_alerts_enabled=True,
        category="new_lead",
    )
"""
from __future__ import annotations

import asyncio
import logging
import os
import re
import uuid
from datetime import datetime, timezone
from typing import Any, Dict, Optional


log = logging.getLogger("sms_engine")

# Strict E.164: starts with +, then 1..15 digits (leading digit 1-9).
E164_RE = re.compile(r"^\+[1-9]\d{1,14}$")


def is_valid_e164(phone: str | None) -> bool:
    if not phone or not isinstance(phone, str):
        return False
    return bool(E164_RE.match(phone.strip()))


def normalize_e164(raw: str | None) -> Optional[str]:
    if not raw:
        return None
    candidate = re.sub(r"[\s\-\(\)\.]", "", str(raw).strip())
    if not candidate:
        return None
    if re.fullmatch(r"\d{10}", candidate):
        candidate = "+1" + candidate
    elif re.fullmatch(r"1\d{10}", candidate):
        candidate = "+" + candidate
    elif candidate.startswith("00"):
        candidate = "+" + candidate[2:]
    elif not candidate.startswith("+"):
        return None
    return candidate if is_valid_e164(candidate) else None


def _env_flag(name: str, default: bool = False) -> bool:
    raw = (os.environ.get(name) or "").strip().lower()
    if raw in ("1", "true", "yes", "on"):
        return True
    if raw in ("0", "false", "no", "off", ""):
        return False
    return default


# In-process queue-spacing lock — SA-mandated N-second gap between sends.
_SEND_LOCK: asyncio.Lock = asyncio.Lock()
_LAST_SEND_MONOTONIC: float = 0.0


async def _acquire_send_slot(delay_seconds: float) -> None:
    global _LAST_SEND_MONOTONIC
    await _SEND_LOCK.acquire()
    try:
        loop = asyncio.get_running_loop()
        now = loop.time()
        gap = now - _LAST_SEND_MONOTONIC
        if gap < delay_seconds and _LAST_SEND_MONOTONIC > 0:
            await asyncio.sleep(delay_seconds - gap)
        _LAST_SEND_MONOTONIC = loop.time()
    finally:
        _SEND_LOCK.release()


class SmsNotificationEngine:
    def __init__(self, db):
        self.db = db
        self.enabled = _env_flag("SMS_ENABLED", False)
        # SMSGate Cloud (preferred)
        self.smsgate_base_url = (
            (os.environ.get("SMSGATE_BASE_URL") or "https://api.sms-gate.app/3rdparty/v1").strip().rstrip("/")
        )
        self.smsgate_username = (os.environ.get("SMSGATE_USERNAME") or "").strip()
        self.smsgate_password = (os.environ.get("SMSGATE_PASSWORD") or "").strip()
        self.smsgate_device_id = (os.environ.get("SMSGATE_DEVICE_ID") or "").strip()
        self.smsgate_sender_sim = (os.environ.get("SMSGATE_SENDER_SIM") or "").strip()
        # Legacy: local LAN gateway (fallback)
        self.gateway_url = (os.environ.get("LOCAL_SMS_GATEWAY_URL") or "").strip()
        self.gateway_token = (os.environ.get("LOCAL_SMS_GATEWAY_TOKEN") or "").strip()
        try:
            self.queue_delay_seconds = float((os.environ.get("LOCAL_SMS_GATEWAY_QUEUE_DELAY_S") or "10").strip())
        except (TypeError, ValueError):
            self.queue_delay_seconds = 10.0
        try:
            self.request_timeout_seconds = float((os.environ.get("LOCAL_SMS_GATEWAY_TIMEOUT_S") or "8").strip())
        except (TypeError, ValueError):
            self.request_timeout_seconds = 8.0
        # Sender-label branding (idempotent prefix)
        self.sender_label = (os.environ.get("SMS_SENDER_LABEL") or "").strip()
        self.sender_label_enabled = _env_flag("SMS_SENDER_LABEL_ENABLED", True)
        raw_sep = os.environ.get("SMS_SENDER_LABEL_SEPARATOR")
        if raw_sep is None:
            self.sender_label_separator = ": "
        elif raw_sep == "":
            self.sender_label_separator = ""
        elif raw_sep[-1] in (" ", "\t"):
            self.sender_label_separator = raw_sep
        else:
            self.sender_label_separator = f"{raw_sep} "
        self._httpx_client = None

    def brand(self, body: str) -> str:
        if not body:
            return body or ""
        if not self.sender_label_enabled or not self.sender_label:
            return body
        b = body.lstrip()
        if b.lower().startswith(self.sender_label.lower()):
            return body
        return f"{self.sender_label}{self.sender_label_separator}{body}"

    @property
    def provider(self) -> str:
        if self.smsgate_username and self.smsgate_password:
            return "smsgate_cloud"
        if self.gateway_url:
            return "local_gateway"
        return "none"

    def has_credentials(self) -> bool:
        return self.provider != "none"

    def _get_client(self):
        if self._httpx_client is not None:
            return self._httpx_client
        import httpx  # type: ignore
        self._httpx_client = httpx.AsyncClient(timeout=self.request_timeout_seconds)
        return self._httpx_client

    async def send(
        self,
        *,
        recipient_phone: Optional[str],
        recipient_name: Optional[str] = None,
        message_body: str,
        recipient_user_id: Optional[str] = None,
        recipient_kind: str = "user",
        sms_alerts_enabled: bool = True,
        category: str = "general",
        related_entity: Optional[Dict[str, Any]] = None,
        actor_email: Optional[str] = None,
        trigger: Optional[str] = None,
        redact: Optional[str] = None,
    ) -> Dict[str, Any]:
        wire_body = self.brand(message_body)
        audit: Dict[str, Any] = {
            "id": str(uuid.uuid4()),
            "category": category,
            "recipient_user_id": recipient_user_id,
            "recipient_kind": recipient_kind,
            "recipient_name": recipient_name,
            "recipient_phone": recipient_phone,
            "message_preview": ((wire_body or "").replace(redact, "••••••") if redact else (wire_body or ""))[:240],
            "message_length": len(wire_body or ""),
            "raw_body_length": len(message_body or ""),
            "sender_label": self.sender_label if self.sender_label_enabled else None,
            "actor_email": actor_email,
            "related_entity": related_entity,
            "provider": self.provider,
            "at": datetime.now(timezone.utc).isoformat(),
            "status": "queued",
            "provider_message_id": None,
            "error": None,
            "trigger": trigger,
        }
        # 0) This person's SMS switch (off / replied STOP) — logged as "Skipped - SMS off"
        from sms_panel import check_and_tag  # noqa: PLC0415
        if not await check_and_tag(self.db, audit, recipient_phone):
            await self._audit(audit)
            return self._result(audit)
        # 1) Master flag
        if not self.enabled:
            audit["status"] = "skipped_disabled"
            await self._audit(audit)
            return self._result(audit)
        # 2) Per-user opt-out
        if not sms_alerts_enabled:
            audit["status"] = "skipped_optout"
            await self._audit(audit)
            return self._result(audit)
        # 3) Missing phone
        if not recipient_phone:
            audit["status"] = "skipped_no_phone"
            await self._audit(audit)
            return self._result(audit)
        # 4) E.164 validation
        if not is_valid_e164(recipient_phone):
            audit["status"] = "invalid_phone"
            audit["error"] = "Recipient phone is not valid E.164."
            await self._audit(audit)
            return self._result(audit)
        # 5) Any gateway configured?
        if not self.has_credentials():
            audit["status"] = "no_gateway"
            audit["error"] = (
                "No SMS gateway configured. Set SMSGATE_USERNAME + "
                "SMSGATE_PASSWORD in backend/.env."
            )
            log.warning("[sms] no gateway configured; skipping send to %s", recipient_phone)
            await self._audit(audit)
            return self._result(audit)
        # 6) Serialize + rate-limit
        await _acquire_send_slot(self.queue_delay_seconds)
        # 7) Fire via resolved provider
        try:
            if self.provider == "smsgate_cloud":
                await self._dispatch_smsgate(audit, recipient_phone, wire_body, category, recipient_name)
            else:
                await self._dispatch_local_gateway(audit, recipient_phone, wire_body, category, recipient_name)
        except Exception as ex:  # noqa: BLE001
            audit["status"] = "failure"
            audit["error"] = f"{type(ex).__name__}: {ex}"[:400]
            log.exception("[sms] Dispatch failed for %s (provider=%s)",
                          recipient_phone, self.provider)
        await self._audit(audit)
        return self._result(audit)

    async def _dispatch_smsgate(
        self, audit: Dict[str, Any],
        recipient_phone: str, message_body: str,
        category: str, recipient_name: Optional[str],
    ) -> None:
        """POST /messages against SMSGate Cloud with HTTP Basic Auth."""
        import httpx  # type: ignore
        client = self._get_client()
        payload: Dict[str, Any] = {
            "phoneNumbers": [recipient_phone],
            "textMessage": {"text": (message_body or "")[:1500]},
            "withDeliveryReport": True,
            "id": audit["id"],
        }
        if self.smsgate_device_id:
            payload["deviceId"] = self.smsgate_device_id
        url = f"{self.smsgate_base_url}/messages"
        auth = httpx.BasicAuth(self.smsgate_username, self.smsgate_password)
        resp = await client.post(url, json=payload, auth=auth,
                                 headers={"Content-Type": "application/json"})
        body: Dict[str, Any]
        try:
            body = resp.json() if resp.content else {}
        except Exception:  # noqa: BLE001
            body = {"raw_text": (resp.text or "")[:240]}
        if 200 <= resp.status_code < 300:
            audit["status"] = "sent"
            audit["provider_message_id"] = body.get("id") or audit["id"]
            audit["provider_state"] = body.get("state")
        else:
            audit["status"] = "gateway_error"
            audit["error"] = (
                f"HTTP {resp.status_code} · "
                + (body.get("error") or body.get("message")
                   or body.get("raw_text") or "SMSGate declined")
            )[:400]

    async def _dispatch_local_gateway(
        self, audit: Dict[str, Any],
        recipient_phone: str, message_body: str,
        category: str, recipient_name: Optional[str],
    ) -> None:
        client = self._get_client()
        headers: Dict[str, str] = {"Content-Type": "application/json"}
        if self.gateway_token:
            headers["Authorization"] = f"Bearer {self.gateway_token}"
            headers["x-api-key"] = self.gateway_token
        payload = {
            "to": recipient_phone,
            "phone": recipient_phone,
            "recipients": [recipient_phone],
            "message": (message_body or "")[:1500],
            "meta": {
                "audit_id": audit["id"],
                "category": category,
                "recipient_name": recipient_name,
            },
        }
        resp = await client.post(self.gateway_url, json=payload, headers=headers)
        body: Dict[str, Any]
        try:
            body = resp.json() if resp.content else {}
        except Exception:  # noqa: BLE001
            body = {"raw_text": (resp.text or "")[:240]}
        if 200 <= resp.status_code < 300 and (body.get("ok", True) is not False):
            audit["status"] = "sent"
            audit["provider_message_id"] = (
                body.get("gateway_message_id")
                or body.get("message_id")
                or body.get("id")
            )
        else:
            audit["status"] = "gateway_error"
            audit["error"] = (
                f"HTTP {resp.status_code} · "
                + (body.get("error") or body.get("raw_text") or "gateway declined")
            )[:400]

    async def _audit(self, row: Dict[str, Any]) -> None:
        try:
            await self.db.sms_dispatch_audit.insert_one({**row})
        except Exception:  # noqa: BLE001
            log.exception("[sms] failed to write audit row")
        try:
            await self.db.sms_message_logs.insert_one({
                "id": row["id"],
                "direction": "outbound",
                "provider": row.get("provider"),
                "recipient_phone": row.get("recipient_phone"),
                "recipient_name": row.get("recipient_name"),
                "message_preview": row.get("message_preview"),
                "message_length": row.get("message_length"),
                "category": row.get("category"),
                "related_entity": row.get("related_entity"),
                "actor_email": row.get("actor_email"),
                "status": row.get("status"),
                "provider_message_id": row.get("provider_message_id"),
                "provider_state": row.get("provider_state"),
                "error": row.get("error"),
                "trigger": row.get("trigger"),
                "at": row.get("at"),
            })
        except Exception:  # noqa: BLE001
            log.exception("[sms] failed to write sms_message_logs row")

    @staticmethod
    def _result(audit: Dict[str, Any]) -> Dict[str, Any]:
        return {
            "audit_id": audit["id"],
            "status": audit["status"],
            "provider_message_id": audit.get("provider_message_id"),
            "error": audit.get("error"),
        }


# ═══════════════════════════════════════════════════════════════════════════
# NEX-specific templates
# ═══════════════════════════════════════════════════════════════════════════
def template_new_lead_alert(*, business_name: str, friction_score: int, engine: str, contact_name: str) -> str:
    """SMS body for a fresh Engine Brief landing in the admin console."""
    return (
        f"TEA Alert: New partner brief from {business_name} "
        f"({contact_name}). Friction {friction_score}/100 · Recommended: {engine}. "
        f"Review at theexchangealliance.org/admin"
    )
