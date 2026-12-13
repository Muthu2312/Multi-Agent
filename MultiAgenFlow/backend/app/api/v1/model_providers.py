"""Model Provider and Model Configuration management endpoints."""

from __future__ import annotations

from datetime import datetime, timezone

from fastapi import APIRouter, Depends, Response, status
from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.database import get_db_session
from app.core.exceptions import ConflictError, NotFoundError
from app.models.agents import LLMProvider, ModelConfiguration
from app.models.identity import AuditLog
from app.schemas.agents import (
    ModelConfigCreateRequest,
    ModelConfigResponse,
    ProviderCreateRequest,
    ProviderResponse,
    ProviderTestResponse,
    ProviderUpdateRequest,
)
from app.security.dependencies import CurrentUser, require_permissions
from app.security.secrets import encrypt_secret, mask_secret
from app.services.llm_gateway import test_provider_connection, validate_provider_url

router = APIRouter(prefix="/model-providers", tags=["Model Providers"])


def _to_model_resp(m: ModelConfiguration) -> ModelConfigResponse:
    return ModelConfigResponse(
        id=m.id,
        provider_id=m.provider_id,
        model_name=m.model_name,
        display_name=m.display_name,
        model_type=m.model_type,
        context_window=m.context_window,
        max_output_tokens=m.max_output_tokens,
        input_cost_per_1k=m.input_cost_per_1k,
        output_cost_per_1k=m.output_cost_per_1k,
        is_default=m.is_default,
        is_enabled=m.is_enabled,
        settings_json=dict(m.settings_json or {}),
        created_at=m.created_at,
    )


def _to_provider_resp(
    p: LLMProvider, models: list[ModelConfiguration]
) -> ProviderResponse:
    return ProviderResponse(
        id=p.id,
        tenant_id=p.tenant_id,
        name=p.name,
        provider_type=p.provider_type,
        base_url=p.base_url,
        has_api_key=bool(p.encrypted_api_key),
        key_hint=p.key_hint,
        is_enabled=p.is_enabled,
        is_default=p.is_default,
        rate_limit_rpm=p.rate_limit_rpm,
        settings_json=dict(p.settings_json or {}),
        last_health_status=p.last_health_status,
        last_checked_at=p.last_checked_at,
        models=[_to_model_resp(m) for m in models],
        created_at=p.created_at,
    )


@router.get("", response_model=list[ProviderResponse])
async def list_providers(
    current_user: CurrentUser = Depends(require_permissions("provider:read")),
    session: AsyncSession = Depends(get_db_session),
) -> list[ProviderResponse]:
    providers = (
        await session.execute(
            select(LLMProvider)
            .where(LLMProvider.tenant_id == current_user.tenant_id)
            .order_by(LLMProvider.created_at.desc())
        )
    ).scalars().all()
    models = (
        await session.execute(
            select(ModelConfiguration).where(
                ModelConfiguration.tenant_id == current_user.tenant_id
            )
        )
    ).scalars().all()

    by_provider: dict[str, list[ModelConfiguration]] = {}
    for m in models:
        by_provider.setdefault(m.provider_id, []).append(m)
    return [_to_provider_resp(p, by_provider.get(p.id, [])) for p in providers]


@router.post("", response_model=ProviderResponse, status_code=status.HTTP_201_CREATED)
async def create_provider(
    payload: ProviderCreateRequest,
    current_user: CurrentUser = Depends(require_permissions("provider:write")),
    session: AsyncSession = Depends(get_db_session),
) -> ProviderResponse:
    existing = (
        await session.execute(
            select(LLMProvider).where(
                LLMProvider.tenant_id == current_user.tenant_id,
                LLMProvider.name == payload.name,
            )
        )
    ).scalar_one_or_none()
    if existing is not None:
        raise ConflictError(f"Provider '{payload.name}' already exists.")

    validated_url = validate_provider_url(payload.base_url)

    if payload.is_default:
        await session.execute(
            update(LLMProvider)
            .where(LLMProvider.tenant_id == current_user.tenant_id)
            .values(is_default=False)
        )

    prov = LLMProvider(
        tenant_id=current_user.tenant_id,
        name=payload.name,
        provider_type=payload.provider_type,
        base_url=validated_url,
        encrypted_api_key=encrypt_secret(payload.api_key) if payload.api_key else "",
        key_hint=mask_secret(payload.api_key) if payload.api_key else "",
        is_enabled=True,
        is_default=payload.is_default,
        rate_limit_rpm=payload.rate_limit_rpm,
        settings_json=payload.settings_json,
    )
    session.add(prov)
    await session.flush()
    session.add(
        AuditLog(
            tenant_id=current_user.tenant_id,
            actor_user_id=current_user.user_id,
            action="provider.create",
            resource_type="llm_provider",
            resource_id=prov.id,
            details_json={"name": prov.name, "provider_type": prov.provider_type},
        )
    )
    await session.commit()
    await session.refresh(prov)
    return _to_provider_resp(prov, [])


@router.patch("/{provider_id}", response_model=ProviderResponse)
async def update_provider(
    provider_id: str,
    payload: ProviderUpdateRequest,
    current_user: CurrentUser = Depends(require_permissions("provider:write")),
    session: AsyncSession = Depends(get_db_session),
) -> ProviderResponse:
    prov = (
        await session.execute(
            select(LLMProvider).where(
                LLMProvider.id == provider_id, LLMProvider.tenant_id == current_user.tenant_id
            )
        )
    ).scalar_one_or_none()
    if prov is None:
        raise NotFoundError("LLMProvider", provider_id)

    if payload.name is not None:
        prov.name = payload.name
    if payload.base_url is not None:
        prov.base_url = validate_provider_url(payload.base_url)
    if payload.api_key is not None:
        prov.encrypted_api_key = encrypt_secret(payload.api_key)
        prov.key_hint = mask_secret(payload.api_key)
    if payload.is_enabled is not None:
        prov.is_enabled = payload.is_enabled
    if payload.is_default is not None:
        if payload.is_default:
            await session.execute(
                update(LLMProvider)
                .where(LLMProvider.tenant_id == current_user.tenant_id)
                .values(is_default=False)
            )
        prov.is_default = payload.is_default
    if payload.rate_limit_rpm is not None:
        prov.rate_limit_rpm = payload.rate_limit_rpm
    if payload.settings_json is not None:
        prov.settings_json = payload.settings_json

    await session.commit()
    await session.refresh(prov)
    models = (
        await session.execute(
            select(ModelConfiguration).where(ModelConfiguration.provider_id == prov.id)
        )
    ).scalars().all()
    return _to_provider_resp(prov, list(models))


@router.post("/{provider_id}/test", response_model=ProviderTestResponse)
async def test_provider(
    provider_id: str,
    current_user: CurrentUser = Depends(require_permissions("provider:read")),
    session: AsyncSession = Depends(get_db_session),
) -> ProviderTestResponse:
    prov = (
        await session.execute(
            select(LLMProvider).where(
                LLMProvider.id == provider_id, LLMProvider.tenant_id == current_user.tenant_id
            )
        )
    ).scalar_one_or_none()
    if prov is None:
        raise NotFoundError("LLMProvider", provider_id)

    ok, detail, discovered = await test_provider_connection(prov)
    prov.last_health_status = "healthy" if ok else "unreachable"
    prov.last_checked_at = datetime.now(timezone.utc)
    await session.commit()

    return ProviderTestResponse(
        provider_id=prov.id,
        healthy=ok,
        status=prov.last_health_status,
        detail=detail,
        discovered_models=discovered,
    )


@router.post(
    "/{provider_id}/models",
    response_model=ModelConfigResponse,
    status_code=status.HTTP_201_CREATED,
)
async def add_model_config(
    provider_id: str,
    payload: ModelConfigCreateRequest,
    current_user: CurrentUser = Depends(require_permissions("provider:write")),
    session: AsyncSession = Depends(get_db_session),
) -> ModelConfigResponse:
    prov = (
        await session.execute(
            select(LLMProvider).where(
                LLMProvider.id == provider_id, LLMProvider.tenant_id == current_user.tenant_id
            )
        )
    ).scalar_one_or_none()
    if prov is None:
        raise NotFoundError("LLMProvider", provider_id)

    existing = (
        await session.execute(
            select(ModelConfiguration).where(
                ModelConfiguration.provider_id == prov.id,
                ModelConfiguration.model_name == payload.model_name,
            )
        )
    ).scalar_one_or_none()
    if existing is not None:
        raise ConflictError(f"Model '{payload.model_name}' already registered on this provider.")

    if payload.is_default:
        await session.execute(
            update(ModelConfiguration)
            .where(ModelConfiguration.tenant_id == current_user.tenant_id)
            .values(is_default=False)
        )

    cfg = ModelConfiguration(
        tenant_id=current_user.tenant_id,
        provider_id=prov.id,
        model_name=payload.model_name,
        display_name=payload.display_name,
        model_type=payload.model_type,
        context_window=payload.context_window,
        max_output_tokens=payload.max_output_tokens,
        input_cost_per_1k=payload.input_cost_per_1k,
        output_cost_per_1k=payload.output_cost_per_1k,
        is_default=payload.is_default,
        is_enabled=True,
        settings_json=payload.settings_json,
    )
    session.add(cfg)
    await session.commit()
    await session.refresh(cfg)
    return _to_model_resp(cfg)


@router.delete("/{provider_id}/models/{model_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_model_config(
    provider_id: str,
    model_id: str,
    current_user: CurrentUser = Depends(require_permissions("provider:write")),
    session: AsyncSession = Depends(get_db_session),
) -> Response:
    cfg = (
        await session.execute(
            select(ModelConfiguration).where(
                ModelConfiguration.id == model_id,
                ModelConfiguration.provider_id == provider_id,
                ModelConfiguration.tenant_id == current_user.tenant_id,
            )
        )
    ).scalar_one_or_none()
    if cfg is None:
        raise NotFoundError("ModelConfiguration", model_id)
    await session.delete(cfg)
    await session.commit()
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.delete("/{provider_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_provider(
    provider_id: str,
    current_user: CurrentUser = Depends(require_permissions("provider:write")),
    session: AsyncSession = Depends(get_db_session),
) -> Response:
    prov = (
        await session.execute(
            select(LLMProvider).where(
                LLMProvider.id == provider_id, LLMProvider.tenant_id == current_user.tenant_id
            )
        )
    ).scalar_one_or_none()
    if prov is None:
        raise NotFoundError("LLMProvider", provider_id)
    await session.delete(prov)
    await session.commit()
    return Response(status_code=status.HTTP_204_NO_CONTENT)
