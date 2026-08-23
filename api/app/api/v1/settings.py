"""用户模型服务配置接口（设置页）。"""
from typing import List

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel
from sqlalchemy.orm import Session

from app.agents.llm import llm_service
from app.core.database import get_db
from app.core.deps import get_current_user
from app.core.crypto import decrypt_secret, encrypt_secret
from app.models.system_config import UserLLMConfig
from app.models.user import User

router = APIRouter()


class LLMConfigIn(BaseModel):
    name: str = "模型配置"
    provider: str = ""
    protocol: str = "openai-compatible"
    api_key: str = ""
    base_url: str = ""
    model: str = "qwen-plus"
    asr_model: str = "whisper-1"
    enabled: bool = True


class LLMConfigOut(LLMConfigIn):
    id: int
    is_active: bool = False
    api_key_masked: str = ""


def _validate_config(data: LLMConfigIn, existing_api_key: str = "") -> None:
    """保存前做字段级校验，返回给前端可直接定位的字段错误。"""
    errors = {}
    protocol = (data.protocol or "").strip().lower()
    if protocol not in {"openai-compatible", "anthropic", "gemini"}:
        errors["protocol"] = "请选择支持的协议"
    base_url = (data.base_url or "").strip()
    if not base_url:
        errors["base_url"] = "请填写 Base URL"
    elif not base_url.startswith(("http://", "https://")):
        errors["base_url"] = "必须是完整的 http(s) 地址"
    if not (data.model or "").strip():
        errors["model"] = "请填写模型名称"
    local = any(marker in base_url.lower() for marker in ("localhost", "127.0.0.1", "0.0.0.0"))
    if not (data.api_key or existing_api_key).strip() and not local:
        errors["api_key"] = "非本机服务必须填写 API Key"
    if errors:
        raise HTTPException(status_code=422, detail={"message": "配置校验失败", "fields": errors})


def _row_to_out(row: UserLLMConfig) -> LLMConfigOut:
    return LLMConfigOut(
        id=row.id,
        name=row.name or "模型配置",
        provider=row.provider or "",
        protocol=row.protocol or "openai-compatible",
        api_key="",
        api_key_masked=_mask(decrypt_secret(row.api_key)),
        base_url=row.base_url or "",
        model=row.model or "qwen-plus",
        asr_model=row.asr_model or "whisper-1",
        enabled=row.enabled,
        is_active=row.is_active,
    )


def _get_owned_row(db: Session, user_id: int, config_id: int) -> UserLLMConfig:
    row = (
        db.query(UserLLMConfig)
        .filter(UserLLMConfig.id == config_id, UserLLMConfig.user_id == user_id)
        .first()
    )
    if row is None:
        raise HTTPException(status_code=404, detail="模型配置不存在")
    return row


@router.get("/models", response_model=List[LLMConfigOut])
def list_model_configs(
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    rows = (
        db.query(UserLLMConfig)
        .filter(UserLLMConfig.user_id == current_user.id)
        .order_by(UserLLMConfig.is_active.desc(), UserLLMConfig.id.asc())
        .all()
    )
    return [_row_to_out(r) for r in rows]


@router.post("/models", response_model=LLMConfigOut, status_code=201)
def create_model_config(
    data: LLMConfigIn,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    _validate_config(data)
    count = (
        db.query(UserLLMConfig)
        .filter(UserLLMConfig.user_id == current_user.id)
        .count()
    )
    row = UserLLMConfig(
        user_id=current_user.id,
        name=(data.name or "模型配置").strip(),
        provider=(data.provider or "").strip(),
        protocol=(data.protocol or "openai-compatible").strip().lower(),
        api_key=encrypt_secret(data.api_key.strip()),
        base_url=(data.base_url or "").strip(),
        model=(data.model or "").strip() or "qwen-plus",
        asr_model=(data.asr_model or "").strip() or "whisper-1",
        enabled=data.enabled,
        is_active=count == 0,
    )
    db.add(row)
    db.commit()
    db.refresh(row)
    return _row_to_out(row)


@router.put("/models/{config_id}", response_model=LLMConfigOut)
def update_model_config(
    config_id: int,
    data: LLMConfigIn,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    row = _get_owned_row(db, current_user.id, config_id)
    _validate_config(data, decrypt_secret(row.api_key))
    row.name = (data.name or "模型配置").strip()
    row.provider = (data.provider or "").strip()
    row.protocol = (data.protocol or "openai-compatible").strip().lower()
    # 未填写 api_key 时保留原值（前端只回显掩码）
    if data.api_key:
        row.api_key = encrypt_secret(data.api_key.strip())
    row.base_url = (data.base_url or "").strip()
    row.model = (data.model or "").strip() or "qwen-plus"
    row.asr_model = (data.asr_model or "").strip() or "whisper-1"
    row.enabled = data.enabled
    db.commit()
    db.refresh(row)
    return _row_to_out(row)


@router.delete("/models/{config_id}")
def delete_model_config(
    config_id: int,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    row = _get_owned_row(db, current_user.id, config_id)
    was_active = row.is_active
    db.delete(row)
    db.commit()
    if was_active:
        next_row = (
            db.query(UserLLMConfig)
            .filter(UserLLMConfig.user_id == current_user.id)
            .order_by(UserLLMConfig.id.asc())
            .first()
        )
        if next_row:
            next_row.is_active = True
            db.commit()
    return {"ok": True}


@router.post("/models/{config_id}/activate", response_model=LLMConfigOut)
def activate_model_config(
    config_id: int,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    row = _get_owned_row(db, current_user.id, config_id)
    db.query(UserLLMConfig).filter(
        UserLLMConfig.user_id == current_user.id
    ).update({UserLLMConfig.is_active: False})
    row.is_active = True
    db.commit()
    db.refresh(row)
    return _row_to_out(row)


@router.post("/models/{config_id}/test")
def test_saved_model_config(
    config_id: int,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """用已保存的配置直接测试连接（无需再次输入 Key）。"""

    from app.agents.llm import LLMService

    row = _get_owned_row(db, current_user.id, config_id)
    tester = LLMService()
    tester.global_api_key = decrypt_secret(row.api_key)
    tester.global_base_url = (row.base_url or "").strip().rstrip("/")
    tester.global_model = row.model or "qwen-plus"
    tester.global_protocol = (row.protocol or "openai-compatible").strip().lower()
    return tester.diagnose_config({
        "api_key": tester.global_api_key,
        "base_url": tester.global_base_url,
        "model": tester.global_model,
        "protocol": tester.global_protocol,
    })


@router.get("/model", response_model=LLMConfigOut)
def get_model_config(
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    row = (
        db.query(UserLLMConfig)
        .filter(UserLLMConfig.user_id == current_user.id)
        .order_by(UserLLMConfig.is_active.desc(), UserLLMConfig.id.asc())
        .first()
    )
    if row is None:
        return LLMConfigOut(
            id=0,
            name="模型配置",
            provider="",
            protocol="openai-compatible",
            api_key="",
            api_key_masked="",
            base_url="",
            model="qwen-plus",
            asr_model="whisper-1",
            enabled=True,
            is_active=False,
        )
    return _row_to_out(row)


@router.put("/model", response_model=LLMConfigOut)
def save_model_config(
    data: LLMConfigIn,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    row = (
        db.query(UserLLMConfig)
        .filter(UserLLMConfig.user_id == current_user.id)
        .order_by(UserLLMConfig.is_active.desc(), UserLLMConfig.id.asc())
        .first()
    )
    if row is None:
        row = UserLLMConfig(user_id=current_user.id, is_active=True)
        db.add(row)
        _validate_config(data)
    else:
        _validate_config(data, decrypt_secret(row.api_key))
    row.name = (data.name or row.name or "模型配置").strip()
    row.provider = (data.provider or row.provider or "").strip()
    row.protocol = (data.protocol or "openai-compatible").strip().lower()
    if data.api_key:
        row.api_key = encrypt_secret(data.api_key.strip())
    row.base_url = (data.base_url or "").strip()
    row.model = (data.model or "").strip() or "qwen-plus"
    row.asr_model = (data.asr_model or "").strip() or "whisper-1"
    row.enabled = data.enabled
    db.commit()
    db.refresh(row)
    return _row_to_out(row)


@router.post("/model/test")
def test_model_config(
    data: LLMConfigIn,
    current_user: User = Depends(get_current_user),
):
    """测试未保存配置，返回分阶段诊断结果。"""

    from app.agents.llm import LLMService

    tester = LLMService()
    tester.global_api_key = data.api_key.strip()
    tester.global_base_url = (data.base_url or "").strip().rstrip("/")
    tester.global_model = (data.model or "").strip() or "qwen-plus"
    tester.global_protocol = (data.protocol or "openai-compatible").strip().lower()

    return tester.diagnose_config({
        "api_key": tester.global_api_key,
        "base_url": tester.global_base_url,
        "model": tester.global_model,
        "protocol": tester.global_protocol,
    })


@router.get("/status")
def model_status(
    current_user: User = Depends(get_current_user),
):
    user_available = llm_service.is_available(current_user.id)
    global_available = llm_service.available
    return {
        "user_configured": user_available,
        "global_configured": global_available,
        "active_model": (
            llm_service._resolve(current_user.id) or {}
        ).get("model")
        if user_available or global_available
        else None,
    }


def _mask(api_key: str | None) -> str:
    if not api_key:
        return ""
    if len(api_key) <= 6:
        return "*" * len(api_key)
    return api_key[:4] + "*" * (len(api_key) - 6) + api_key[-2:]
