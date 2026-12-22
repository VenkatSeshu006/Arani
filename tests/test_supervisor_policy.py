from core.supervisor_policy import classify_plan_risks


def make_plan(*steps, risks=None):
    return {
        "steps": [
            {
                "step_number": index,
                "description": description,
                "action": action,
            }
            for index, (description, action) in enumerate(steps, start=1)
        ],
        "risks": risks or [],
    }


def test_destructive_and_external_actions_require_user_approval():
    risks = classify_plan_risks(
        "Do the task",
        make_plan(
            ("Delete the obsolete backup files", "implementation"),
            ("Deploy the finished service", "implementation"),
        ),
    )

    assert {item["category"] for item in risks} == {
        "destructive_or_deletion",
        "external_side_effect_or_deployment",
    }


def test_routine_reversible_work_does_not_require_extra_approval():
    risks = classify_plan_risks(
        "Add a local report",
        make_plan(("Create a new report in the workspace", "write")),
    )

    assert risks == []


def test_installing_dependencies_and_packages_requires_user_approval():
    risks = classify_plan_risks(
        "Install dependencies and packages",
        make_plan(
            ("Install the project dependencies", "implementation"),
            ("Install the optional packages", "implementation"),
        ),
    )

    assert [item["category"] for item in risks] == ["installation", "installation"]


def test_explicit_arani_self_modification_requires_user_approval():
    risks = classify_plan_risks(
        "Improve Arani by modifying its source code",
        make_plan(("Update orchestration behavior", "implementation")),
    )

    assert [item["category"] for item in risks] == ["arani_self_modification"]
