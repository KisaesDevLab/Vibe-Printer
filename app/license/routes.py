"""See, save and remove the firm's license key (Device page). Mounted only when the version ships a
signing key, so until then these paths answer like any path that does not exist."""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Body, Depends

from ..context import Context
from ..deps import AuthInfo, get_ctx, require_access, require_auth
from ..errors import ApiError
from . import MAX_KEY_TEXT, SAY, Licensing
from .vmf import LicenseError, newer_key

router = APIRouter(
    prefix="/v1/admin/license", dependencies=[Depends(require_access), Depends(require_auth)]
)


def get_licensing(ctx: Context = Depends(get_ctx)) -> Licensing:
    if ctx.licensing is None:
        raise ApiError("not_found", "Not Found")
    return ctx.licensing


@router.get("")
def get_license(licensing: Licensing = Depends(get_licensing)) -> dict[str, Any]:
    return licensing.state().view()


@router.put("")
def save_license(
    body: Any = Body(...),
    ctx: Context = Depends(get_ctx),
    licensing: Licensing = Depends(get_licensing),
    auth: AuthInfo = Depends(require_auth),
) -> dict[str, Any]:
    # Checked by hand: the standard validation error would repeat the key text in its answer.
    text = body.get("key") if isinstance(body, dict) and set(body) == {"key"} else None
    if not isinstance(text, str) or not text.strip() or len(text) > MAX_KEY_TEXT:
        raise ApiError("validation_error", "Paste a license key, or choose the .vibekey file.")
    text = text.strip()
    try:
        key = licensing.check(text)
    except LicenseError as e:
        raise ApiError("validation_error", SAY[e.reason]) from None
    state = licensing.state()
    used = state.key
    if used and key["key_id"] != used["key_id"] and not newer_key(key, used):
        raise ApiError(
            "conflict",
            f"This key is not newer than the one in the key file on the server ({used['key_id']}), "
            "so it would not be used."
            if state.source == "file"
            else f"This key is not newer than the one in use ({used['key_id']}). "
            "Remove that one first if you want this one.",
        )
    licensing.save(text)
    ctx.audit.config_change(
        entity="license", entity_id=key["key_id"], action="update", real_ip=auth.real_ip
    )
    return licensing.state().view()


@router.delete("")
def remove_license(
    ctx: Context = Depends(get_ctx),
    licensing: Licensing = Depends(get_licensing),
    auth: AuthInfo = Depends(require_auth),
) -> dict[str, Any]:
    text = licensing.saved_text()
    if text is not None:
        try:
            key_id = licensing.check(text)["key_id"]
        except LicenseError:
            key_id = "unreadable"
        licensing.remove()
        ctx.audit.config_change(
            entity="license", entity_id=key_id, action="delete", real_ip=auth.real_ip
        )
    return licensing.state().view()
