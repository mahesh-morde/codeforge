import pytest
from pydantic import ValidationError
from codeforge.models import TaskPackage

def test_package_with_commands_requires_feature_gate():
    data = {
        "task": {"task_id": "t1", "title": "Example", "difficulty": "easy",
                 "starting_revision": "abc", "problem_statement": "Do a thing",
                 "requirements": ["It works"], "acceptance_criteria": ["A test passes"]},
        "commands": [{"name": "baseline", "kind": "baseline", "argv": ["echo", "ok"]}]
    }
    with pytest.raises(ValidationError):
        TaskPackage.model_validate(data)


def test_package_sha256_deterministic_and_ignores_key_order():
    from codeforge.validation import package_sha256

    data1 = {
        "schema_version": "1.0",
        "task": {
            "task_id": "t1",
            "title": "Example",
            "difficulty": "easy",
            "starting_revision": "abc",
            "problem_statement": "Do a thing",
            "requirements": ["It works"],
            "acceptance_criteria": ["A test passes"],
            "constraints": ["No network"],
        },
        "commands": [{"name": "feature", "kind": "feature", "argv": ["pytest"]}],
    }

    # Different key ordering
    data2 = {
        "commands": [{"kind": "feature", "name": "feature", "argv": ["pytest"]}],
        "task": {
            "constraints": ["No network"],
            "acceptance_criteria": ["A test passes"],
            "requirements": ["It works"],
            "problem_statement": "Do a thing",
            "starting_revision": "abc",
            "difficulty": "easy",
            "title": "Example",
            "task_id": "t1",
        },
        "schema_version": "1.0",
    }

    pkg1 = TaskPackage.model_validate(data1)
    pkg2 = TaskPackage.model_validate(data2)

    hash1 = package_sha256(pkg1)
    hash2 = package_sha256(pkg2)

    assert hash1 == hash2
    assert len(hash1) == 64  # Valid SHA-256 hex string
