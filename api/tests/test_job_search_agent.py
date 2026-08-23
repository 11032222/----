"""Job Search Agent 的离线行为检查。"""

from app.agents.job_search_agent import expand_keywords, job_search_agent


def test_keyword_expansion_keeps_seed_and_is_bounded():
    keywords = expand_keywords("Java backend")
    assert keywords[0] == "Java backend"
    assert "Java" in keywords
    assert len(keywords) <= 8
    assert len({item.lower() for item in keywords}) == len(keywords)


def test_plan_prefers_explicit_values_and_clamps_pages():
    plan = job_search_agent.plan(
        {"title": "Python backend", "city": "Shanghai", "skills": [{"name": "Redis"}]},
        {"target_positions": ["backend"], "cities": ["Shanghai"], "salary_min": 8000},
        keyword="Java",
        city="Hangzhou",
        pages=99,
    )
    assert plan.keyword.startswith("Java")
    assert plan.city == "Hangzhou"
    assert plan.salary_min == 8000
    assert plan.pages == 5


def test_plan_has_safe_defaults_without_profile():
    plan = job_search_agent.plan({}, {})
    assert plan.keyword
    assert plan.city == "北京"
    assert plan.pages == 1
