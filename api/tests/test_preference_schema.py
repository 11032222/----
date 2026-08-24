"""求职偏好校验测试。"""

import pytest
from pydantic import ValidationError

from app.schemas.preference import PreferenceIn


def test_salary_range_requires_strictly_increasing_bounds():
    PreferenceIn(salary_min=8000, salary_max=12000)
    PreferenceIn(salary_min=8000)
    PreferenceIn(salary_max=12000)

    for minimum, maximum in ((12000, 8000), (8000, 8000)):
        with pytest.raises(ValidationError, match="最高薪资必须高于最低薪资"):
            PreferenceIn(salary_min=minimum, salary_max=maximum)


def test_salary_bounds_cannot_be_negative():
    with pytest.raises(ValidationError):
        PreferenceIn(salary_min=-1)
    with pytest.raises(ValidationError):
        PreferenceIn(salary_max=-1)
