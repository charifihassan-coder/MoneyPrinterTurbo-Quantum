"""REST API endpoints for local MoneyPrinterTurbo account management & auto-provisioning."""

from __future__ import annotations

from fastapi import Depends, Request
from pydantic import BaseModel, Field

from app.controllers import base
from app.controllers.v1.base import new_router
from app.models.exception import HttpException
from app.services import accounts as account_service
from app.utils import pqc_crypto, utils

router = new_router(dependencies=[Depends(base.verify_token)])


class CreateAccountRequest(BaseModel):
    username: str = Field(..., min_length=3, max_length=32)
    password: str | None = Field(default=None, max_length=128)
    email: str = Field(default="", max_length=254)
    display_name: str = Field(default="", max_length=80)
    role: str = Field(default="creator")


class AutoCreateAccountsRequest(BaseModel):
    count: int = Field(default=1, ge=1, le=50)
    prefix: str = Field(default="creator", min_length=1, max_length=24)
    role: str = Field(default="creator")
    email_domain: str = Field(default="", max_length=120)
    password_length: int = Field(default=16, ge=12, le=64)


class AccountLoginRequest(BaseModel):
    username: str = Field(..., min_length=1, max_length=254)
    password: str = Field(..., min_length=1, max_length=128)


class ResetPasswordRequest(BaseModel):
    password: str | None = Field(default=None, max_length=128)
    password_length: int = Field(default=16, ge=12, le=64)


class AccountStatusRequest(BaseModel):
    is_active: bool


@router.get("/accounts/pqc/public-keys")
def get_pqc_public_keys(request: Request):
    status = pqc_crypto.get_pqc_status()
    bundle = None
    if status.get("ready"):
        bundle = pqc_crypto.get_pqc_keystore().get_public_bundle()
    return utils.get_response(200, {"status": status, "keys": bundle})


@router.get("/accounts/me")
def get_current_account(request: Request):
    state = getattr(request, "state", None)
    auth_account = getattr(state, "auth_account", None) if state is not None else None
    return utils.get_response(
        200,
        {"authenticated": auth_account is not None, "account": auth_account},
    )


@router.get("/accounts")
def list_accounts(request: Request, include_inactive: bool = True, role: str | None = None):
    base.require_admin(request)
    store = account_service.get_account_store()
    try:
        records = store.list_accounts(include_inactive=include_inactive, role=role)
    except ValueError as exc:
        raise HttpException(
            task_id=base.get_task_id(request), status_code=400, message=str(exc)
        )
    return utils.get_response(
        200,
        {"total": len(records), "accounts": [r.to_dict() for r in records]},
    )


@router.post("/accounts")
def create_account(request: Request, body: CreateAccountRequest):
    base.require_admin(request)
    store = account_service.get_account_store()
    try:
        record, creds = store.create_account(
            body.username,
            password=body.password,
            email=body.email,
            display_name=body.display_name,
            role=body.role,
        )
    except ValueError as exc:
        raise HttpException(
            task_id=base.get_task_id(request), status_code=400, message=str(exc)
        )
    return utils.get_response(
        200,
        {
            "account": record.to_dict(),
            "credentials": creds,
        },
    )


@router.post("/accounts/auto")
def auto_create_accounts(request: Request, body: AutoCreateAccountsRequest):
    base.require_admin(request)
    store = account_service.get_account_store()
    try:
        created = store.auto_create_accounts(
            count=body.count,
            prefix=body.prefix,
            role=body.role,
            email_domain=body.email_domain,
            password_length=body.password_length,
        )
    except ValueError as exc:
        raise HttpException(
            task_id=base.get_task_id(request), status_code=400, message=str(exc)
        )
    return utils.get_response(
        200,
        {"created_count": len(created), "accounts": created},
    )


@router.post("/accounts/login")
def login_account(request: Request, body: AccountLoginRequest):
    store = account_service.get_account_store()
    record = store.authenticate(body.username, body.password)
    if record is None:
        raise HttpException(
            task_id=base.get_task_id(request),
            status_code=401,
            message="invalid username or password",
        )
    return utils.get_response(200, {"account": record.to_dict()})


@router.post("/accounts/{account_id}/rotate-key")
def rotate_account_api_key(request: Request, account_id: str):
    base.require_admin(request)
    store = account_service.get_account_store()
    try:
        record, new_key = store.rotate_api_key(account_id)
    except KeyError as exc:
        raise HttpException(
            task_id=base.get_task_id(request), status_code=404, message=str(exc)
        )
    return utils.get_response(
        200,
        {"account": record.to_dict(), "api_key": new_key},
    )


@router.post("/accounts/{account_id}/reset-password")
def reset_account_password(
    request: Request, account_id: str, body: ResetPasswordRequest | None = None
):
    base.require_admin(request)
    store = account_service.get_account_store()
    req = body or ResetPasswordRequest()
    try:
        record, new_pw = store.reset_password(
            account_id,
            new_password=req.password,
            password_length=req.password_length,
        )
    except KeyError as exc:
        raise HttpException(
            task_id=base.get_task_id(request), status_code=404, message=str(exc)
        )
    except ValueError as exc:
        raise HttpException(
            task_id=base.get_task_id(request), status_code=400, message=str(exc)
        )
    return utils.get_response(
        200,
        {"account": record.to_dict(), "password": new_pw},
    )


@router.patch("/accounts/{account_id}/status")
def update_account_status(request: Request, account_id: str, body: AccountStatusRequest):
    base.require_admin(request)
    store = account_service.get_account_store()
    try:
        record = store.set_active(account_id, body.is_active)
    except KeyError as exc:
        raise HttpException(
            task_id=base.get_task_id(request), status_code=404, message=str(exc)
        )
    return utils.get_response(200, {"account": record.to_dict()})


@router.delete("/accounts/{account_id}")
def delete_account(request: Request, account_id: str):
    base.require_admin(request)
    store = account_service.get_account_store()
    deleted = store.delete_account(account_id)
    if not deleted:
        raise HttpException(
            task_id=base.get_task_id(request),
            status_code=404,
            message="account not found",
        )
    return utils.get_response(200, {"deleted": True, "account_id": account_id})
