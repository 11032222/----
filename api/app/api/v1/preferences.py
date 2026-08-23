"""求职偏好接口。"""
from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.orm import Session

from app.core.database import get_db
from app.core.deps import get_current_user
from app.models.preference import Preference
from app.models.user import User
from app.schemas.preference import PreferenceIn, PreferenceOut

router = APIRouter()


def _serialize(pref: Preference) -> PreferenceOut:
    import json

    out = PreferenceOut.model_validate(pref)
    for field in ("target_positions", "cities", "job_types", "industries", "company_types", "keywords"):
        raw = getattr(pref, field)
        try:
            setattr(out, field, json.loads(raw or "[]"))
        except (json.JSONDecodeError, TypeError):
            setattr(out, field, [])
    return out


@router.get("", response_model=PreferenceOut)
def get_preference(
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    pref = (
        db.query(Preference)
        .filter(Preference.user_id == current_user.id)
        .first()
    )
    if pref is None:
        raise HTTPException(status_code=404, detail="尚未设置求职偏好")
    return _serialize(pref)


@router.put("", response_model=PreferenceOut)
def upsert_preference(
    data: PreferenceIn,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    import json

    pref = db.query(Preference).filter(Preference.user_id == current_user.id).first()
    if pref is None:
        pref = Preference(user_id=current_user.id)
        db.add(pref)
    pref.target_positions = json.dumps(data.target_positions, ensure_ascii=False)
    pref.cities = json.dumps(data.cities, ensure_ascii=False)
    pref.salary_min = data.salary_min
    pref.salary_max = data.salary_max
    pref.job_types = json.dumps(data.job_types, ensure_ascii=False)
    pref.industries = json.dumps(data.industries, ensure_ascii=False)
    pref.company_types = json.dumps(data.company_types, ensure_ascii=False)
    pref.keywords = json.dumps(data.keywords, ensure_ascii=False)
    pref.is_auto_match = data.is_auto_match
    db.commit()
    db.refresh(pref)
    return _serialize(pref)

@router.post("/sync-from-profile", response_model=PreferenceOut)
def sync_from_profile(
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """从当前求职画像同步求职偏好：职位、城市、关键词自动派生。"""
    import json

    from app.models.profile import CandidateProfile

    profile = (
        db.query(CandidateProfile)
        .filter(
            CandidateProfile.user_id == current_user.id,
            CandidateProfile.is_current.is_(True),
        )
        .first()
    )
    if profile is None:
        raise HTTPException(status_code=404, detail="请先建立求职画像")

    pref = db.query(Preference).filter(Preference.user_id == current_user.id).first()
    if pref is None:
        pref = Preference(user_id=current_user.id)
        db.add(pref)

    # 从画像派生偏好
    positions = []
    if profile.title:
        positions = [profile.title]
    pref.target_positions = json.dumps(positions, ensure_ascii=False)

    cities = []
    if profile.city:
        cities = [profile.city]
    pref.cities = json.dumps(cities, ensure_ascii=False)

    # 技能词作为关键词
    skills = [s.name for s in (profile.skills or [])]
    pref.keywords = json.dumps(skills[:10], ensure_ascii=False)

    db.commit()
    db.refresh(pref)
    return _serialize(pref)
