import pytest

from evaluation.frozen_release import POLICIES, scope


@pytest.mark.parametrize("title,filename", POLICIES.items())
def test_scope_uses_explicit_question_title(title, filename):
    assert scope(f"ตาม“{title}” ต้องจองเมื่อไร") == filename


def test_scope_rejects_missing_or_ambiguous_policy():
    with pytest.raises(ValueError):
        scope("ต้องจองเมื่อไร")
    with pytest.raises(ValueError):
        scope(" และ ".join(f"“{title}”" for title in POLICIES))
