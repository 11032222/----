"""Job Search Agent：把用户画像和求职偏好转换为可执行的搜索计划。

该 Agent 只负责搜索意图理解和查询扩展，平台请求仍由 collectors Adapter 执行，
这样不会把具体招聘网站的参数耦合到画像逻辑中。无 LLM 时使用确定性的词典扩展，
保证本地开发和离线场景也能正常搜索。
"""
from __future__ import annotations

import json
import re
from dataclasses import dataclass, field


_TERM_EXPANSIONS: dict[str, tuple[str, ...]] = {
    "java": ("Java", "Java后端", "Spring Boot"),
    "后端": ("后端开发", "Java后端", "Python后端"),
    "前端": ("前端开发", "Vue", "React"),
    "python": ("Python", "Python后端", "Django"),
    "数据分析": ("数据分析", "商业分析", "BI分析"),
    "测试": ("软件测试", "自动化测试", "测试开发"),
    "产品": ("产品经理", "产品运营"),
    "运营": ("产品运营", "用户运营", "内容运营"),
}


def _json_list(value) -> list[str]:
    if value is None:
        return []
    if isinstance(value, (list, tuple, set)):
        return [str(item).strip() for item in value if str(item).strip()]
    try:
        parsed = json.loads(value)
    except (TypeError, json.JSONDecodeError):
        return [part.strip() for part in re.split(r"[,，、\s]+", str(value)) if part.strip()]
    return _json_list(parsed) if isinstance(parsed, list) else []


def _unique(values: list[str]) -> list[str]:
    seen: set[str] = set()
    result: list[str] = []
    for value in values:
        key = re.sub(r"\s+", "", value).lower()
        if key and key not in seen:
            seen.add(key)
            result.append(value.strip())
    return result


def expand_keywords(seed: str | None, extra: list[str] | None = None) -> list[str]:
    """生成稳定、有限的关键词列表；第一项始终保留用户原始意图。"""
    seeds = [seed.strip()] if seed and seed.strip() else []
    seeds.extend(item.strip() for item in (extra or []) if item and item.strip())
    output: list[str] = []
    for item in seeds:
        output.append(item)
        lowered = item.lower()
        for key, terms in _TERM_EXPANSIONS.items():
            if key in lowered:
                output.extend(terms)
    return _unique(output)[:8]


@dataclass(slots=True)
class SearchPlan:
    keyword: str
    keywords: list[str] = field(default_factory=list)
    city: str = "北京"
    cities: list[str] = field(default_factory=list)
    salary_min: int | None = None
    salary_max: int | None = None
    pages: int = 1
    source: str = "RULE"

    def as_dict(self) -> dict:
        return {
            "keyword": self.keyword,
            "keywords": self.keywords,
            "city": self.city,
            "cities": self.cities,
            "salary_min": self.salary_min,
            "salary_max": self.salary_max,
            "pages": self.pages,
            "source": self.source,
        }


class JobSearchAgent:
    """根据 Candidate Profile / Preference 生成搜索计划。"""

    def plan(self, profile: dict | None = None, preference: dict | None = None,
             *, keyword: str | None = None, city: str | None = None,
             salary_min: int | None = None, salary_max: int | None = None,
             pages: int = 1) -> SearchPlan:
        profile = profile or {}
        preference = preference or {}
        preferred_positions = _json_list(preference.get("target_positions"))
        preferred_keywords = _json_list(preference.get("keywords"))
        profile_skills = [getattr(item, "name", None) or item.get("name")
                          for item in (profile.get("skills") or [])]

        seed = (keyword or "").strip()
        if not seed:
            seed = (preferred_positions[0] if preferred_positions else "")
        if not seed:
            seed = str(profile.get("title") or "").strip()
        if not seed and preferred_keywords:
            seed = preferred_keywords[0]
        seed = seed or (profile_skills[0] if profile_skills else "Java")
        keywords = expand_keywords(seed, preferred_positions[1:] + preferred_keywords[:2])
        resolved_city = (city or "").strip()
        cities = _json_list(preference.get("cities"))
        if not resolved_city:
            resolved_city = (cities[0] if cities else "").strip()
        if not resolved_city:
            resolved_city = str(profile.get("city") or "北京").strip() or "北京"
        if resolved_city not in cities:
            cities.insert(0, resolved_city)
        return SearchPlan(
            keyword=" ".join(keywords),
            keywords=keywords,
            city=resolved_city,
            cities=_unique(cities),
            salary_min=salary_min if salary_min is not None else preference.get("salary_min"),
            salary_max=salary_max if salary_max is not None else preference.get("salary_max"),
            pages=max(1, min(int(pages or 1), 5)),
        )


job_search_agent = JobSearchAgent()
