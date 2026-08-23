"""公司信息补全：招聘页字段 + 联网搜索摘要。"""
from __future__ import annotations

import json
import logging
import re
from datetime import datetime
from urllib.parse import quote, urlparse

import httpx
from bs4 import BeautifulSoup
from sqlalchemy.orm import Session

from app.models.company import Company

logger = logging.getLogger(__name__)

HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
        "(KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36"
    ),
    "Accept-Language": "zh-CN,zh;q=0.9,en;q=0.8",
}


def _client() -> httpx.Client:
    return httpx.Client(timeout=12, headers=HEADERS, follow_redirects=True, trust_env=False)


def _clean(text: str) -> str:
    return re.sub(r"\s+", " ", text or "").strip()


def search_web(query: str, limit: int = 5) -> list[dict]:
    """Bing / DuckDuckGo 兜底搜索公司公开信息。"""
    results: list[dict] = []
    try:
        results.extend(_search_bing(query, limit))
    except Exception as exc:  # noqa: BLE001
        logger.warning("Bing 搜索失败: %s", exc)
    if len(results) < 2:
        try:
            results.extend(_search_duckduckgo(query, limit))
        except Exception as extra:  # noqa: BLE001
            logger.warning("DuckDuckGo 搜索失败: %s", extra)
    # 去重
    seen: set[str] = set()
    uniq: list[dict] = []
    for item in results:
        key = (item.get("url") or item.get("title") or "").lower()
        if not key or key in seen:
            continue
        seen.add(key)
        uniq.append(item)
        if len(uniq) >= limit:
            break
    return uniq


def _search_bing(query: str, limit: int) -> list[dict]:
    url = f"https://www.bing.com/search?q={quote(query)}&setlang=zh-hans"
    with _client() as client:
        resp = client.get(url)
        resp.raise_for_status()
    soup = BeautifulSoup(resp.text, "html.parser")
    out: list[dict] = []
    for li in soup.select("li.b_algo")[: limit + 2]:
        a = li.select_one("h2 a")
        cap = li.select_one(".b_caption p") or li.select_one("p")
        if not a:
            continue
        title = _clean(a.get_text())
        href = a.get("href") or ""
        snippet = _clean(cap.get_text()) if cap else ""
        if title:
            out.append({"title": title, "url": href, "snippet": snippet})
        if len(out) >= limit:
            break
    return out


def _search_duckduckgo(query: str, limit: int) -> list[dict]:
    url = "https://html.duckduckgo.com/html/"
    with _client() as client:
        resp = client.post(url, data={"q": query, "kl": "cn-zh"})
        resp.raise_for_status()
    soup = BeautifulSoup(resp.text, "html.parser")
    out: list[dict] = []
    for a in soup.select("a.result__a")[:limit]:
        title = _clean(a.get_text())
        href = a.get("href") or ""
        snippet_el = a.find_parent("div", class_="result")
        snippet = ""
        if snippet_el:
            sn = snippet_el.select_one(".result__snippet")
            snippet = _clean(sn.get_text()) if sn else ""
        if title:
            out.append({"title": title, "url": href, "snippet": snippet})
    return out


def _summarize(name: str, hits: list[dict], extra: dict | None, user_id: int | None) -> str:
    bits = [h.get("snippet") or h.get("title") for h in hits if h.get("snippet") or h.get("title")]
    extra = extra or {}
    from app.agents.llm import llm_service

    if llm_service.is_available(user_id) and bits:
        prompt = (
            f"根据以下公开搜索结果，用中文写一段不超过180字的公司简介，客观陈述业务与规模，不要编造。\n"
            f"公司名：{name}\n"
            f"已知字段：{json.dumps(extra, ensure_ascii=False)}\n"
            f"搜索结果：{json.dumps(hits[:5], ensure_ascii=False)}\n"
            "只输出简介正文。"
        )
        text = llm_service.chat_text([{"role": "user", "content": prompt}], user_id=user_id)
        if text:
            return text.strip()[:400]
    if extra.get("description"):
        return str(extra["description"])[:400]
    joined = "；".join(bits[:3])
    if joined:
        return f"{name}：{joined}"[:400]
    industry = extra.get("industry") or "相关"
    scale = extra.get("scale") or ""
    tail = f"，规模{scale}" if scale else ""
    return f"{name}是一家{industry}领域企业{tail}。"


def _name_core(name: str) -> str:
    return re.sub(r"(股份有限公司|有限责任公司|有限公司|集团|控股)$", "", name or "").strip()


def _relevant_hits(name: str, hits: list[dict]) -> list[dict]:
    core = _name_core(name)
    keys = [name, core]
    if len(core) >= 4:
        keys.append(core[:4])
    kept = []
    for hit in hits:
        blob = f"{hit.get('title') or ''} {hit.get('snippet') or ''}"
        if any(k and k in blob for k in keys):
            # 排除只命中省份/城市词条的百科
            if re.search(r"省[，,].*省会|省级行政区|中华人民共和国省级", blob) and core not in blob:
                continue
            kept.append(hit)
    return kept


_HIGH_RISK_KEYWORDS = ("失信被执行人", "限制高消费", "欠薪", "拖欠工资", "非法集资", "经营异常", "立案调查")
_WARNING_RISK_KEYWORDS = ("劳动仲裁", "劳动争议", "裁员", "欠缴社保", "被执行人", "投诉", "纠纷")


def _rule_assessment(hits: list[dict]) -> dict:
    """无 LLM 时基于风险关键词的兜底评估。"""
    blob = " ".join(f"{h.get('title') or ''} {h.get('snippet') or ''}" for h in hits)
    high = [k for k in _HIGH_RISK_KEYWORDS if k in blob]
    warning = [k for k in _WARNING_RISK_KEYWORDS if k in blob]
    result = {
        "registered_capital": None,
        "social_insurance_count": None,
        "risk_level": "NORMAL",
        "risk_reasons": [],
        "avoid_advice": False,
        "avoid_reasons": [],
    }
    if high:
        result["risk_level"] = "HIGH"
        result["risk_reasons"] = [f"搜索结果命中风险信号：{'、'.join(high)}"]
        result["avoid_advice"] = True
        result["avoid_reasons"] = [f"命中高风险信号：{'、'.join(high)}"]
    elif warning:
        result["risk_level"] = "WARNING"
        result["risk_reasons"] = [f"搜索结果命中风险信号：{'、'.join(warning)}"]
    return result


def _extract_structured(name: str, hits: list[dict], known: dict, user_id: int | None) -> dict:
    """用 LLM 从搜索摘要中提取注册资本 / 参保人数 / 风险与避雷结论。"""
    from app.agents.llm import llm_service

    if not hits or not llm_service.is_available(user_id):
        return _rule_assessment(hits)

    bits = [f"- {h.get('title') or ''}：{h.get('snippet') or ''}" for h in hits[:6]]
    prompt = (
        "你是企业公开信息核查助手。请严格根据下面的搜索结果与已知字段提取信息，严禁编造；"
        "查不到或不确定的字段一律返回 null。\n"
        f"公司名：{name}\n"
        f"已知字段：{json.dumps(known, ensure_ascii=False)}\n"
        f"搜索结果：\n" + "\n".join(bits) + "\n\n"
        "只返回 JSON，不要输出其它内容，字段如下：\n"
        '{"registered_capital": "注册资本（未查到填 null）", '
        '"social_insurance_count": "参保人数（未查到填 null）", '
        '"risk_level": "NORMAL|WARNING|HIGH", '
        '"risk_reasons": ["风险原因"], '
        '"avoid_advice": true 或 false, '
        '"avoid_reasons": ["避雷原因"]}\n'
        "risk_level 判断：出现欠薪、拖欠工资、失信被执行人、限制高消费、非法集资、经营异常、严重行政处罚等为 HIGH；"
        "出现劳动仲裁、劳动争议、裁员、欠缴社保、被执行人、投诉纠纷等为 WARNING；否则 NORMAL。"
        "avoid_advice 仅在确有明确负面记录或 HIGH 风险时为 true，否则 false。"
    )
    data = llm_service.chat_json(
        [{"role": "user", "content": prompt}], temperature=0.1, user_id=user_id
    )
    if not data:
        return _rule_assessment(hits)

    def _lines(value):
        if isinstance(value, list):
            return [str(x).strip() for x in value if str(x).strip()]
        if isinstance(value, str) and value.strip():
            return [value.strip()]
        return []

    risk_level = str(data.get("risk_level") or "NORMAL").upper()
    if risk_level not in ("NORMAL", "WARNING", "HIGH"):
        risk_level = "NORMAL"
    return {
        "registered_capital": str(data.get("registered_capital") or "").strip() or None,
        "social_insurance_count": str(data.get("social_insurance_count") or "").strip() or None,
        "risk_level": risk_level,
        "risk_reasons": _lines(data.get("risk_reasons")),
        "avoid_advice": bool(data.get("avoid_advice")),
        "avoid_reasons": _lines(data.get("avoid_reasons")),
    }


def research_company(
    db: Session,
    company: Company,
    extra: dict | None = None,
    user_id: int | None = None,
) -> Company:
    """联网搜索并回填公司简介 / 官网 / 行业。"""
    extra = extra or {}
    query = f'"{company.name}" 公司'
    hits = _relevant_hits(company.name, search_web(query, limit=8))
    if not hits:
        hits = _relevant_hits(company.name, search_web(f"{_name_core(company.name)} 公司简介", limit=8))
    known = {
        "industry": extra.get("industry") or company.industry,
        "scale": extra.get("scale") or company.scale,
        "company_type": extra.get("company_type") or company.company_type,
        "address": extra.get("address") or company.address,
        "description": extra.get("description") or company.description,
    }
    summary = _summarize(company.name, hits, known, user_id)
    website = company.website
    for hit in hits:
        host = urlparse(hit.get("url") or "").netloc.lower()
        if host and "bing.com" not in host and "duckduckgo.com" not in host and "baidu.com" not in host:
            if company.name[:2] in host or host.endswith(".com") or host.endswith(".cn"):
                if not website:
                    website = hit.get("url")
                break
    if extra.get("industry") and not company.industry:
        company.industry = extra["industry"]
    if extra.get("scale") and not company.scale:
        company.scale = extra["scale"]
    if extra.get("company_type") and not company.company_type:
        company.company_type = extra["company_type"]
    if extra.get("address") and not company.address:
        company.address = extra["address"]
    if extra.get("logo_url") and not company.logo_url:
        company.logo_url = extra["logo_url"]
    structured = None
    if hits:
        structured = _extract_structured(company.name, hits, known, user_id)
        company.registered_capital = structured.get("registered_capital") or company.registered_capital
        company.social_insurance_count = structured.get("social_insurance_count") or company.social_insurance_count
        company.risk_level = structured.get("risk_level") or company.risk_level
        risk_reasons = "\n".join(structured.get("risk_reasons") or [])
        if risk_reasons:
            company.risk_reasons = risk_reasons
        if structured.get("avoid_advice") is not None:
            company.avoid_advice = structured["avoid_advice"]
        avoid_reasons = "\n".join(structured.get("avoid_reasons") or [])
        if avoid_reasons:
            company.avoid_reasons = avoid_reasons
    company.description = summary
    company.website = website
    profile_payload = {"sources": hits[:5], "query": query}
    if structured:
        profile_payload["analysis"] = structured
    company.profile_json = json.dumps(profile_payload, ensure_ascii=False)
    company.profile_status = "ANALYZED" if hits or known.get("description") else "FAILED"
    company.profile_updated_at = datetime.now()
    db.add(company)
    db.commit()
    db.refresh(company)
    logger.info("公司研究完成 %s status=%s hits=%s", company.name, company.profile_status, len(hits))
    return company
