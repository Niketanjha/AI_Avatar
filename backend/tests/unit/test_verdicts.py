from app.guardrails.verdict import Action, CheckVerdict, StageVerdicts


def test_most_severe_wins() -> None:
    stage = StageVerdicts(
        verdicts=[
            CheckVerdict(check="a", action=Action.PASS),
            CheckVerdict(check="b", action=Action.REDACT, category="pii"),
            CheckVerdict(check="c", action=Action.CRISIS, category="self_harm"),
            CheckVerdict(check="d", action=Action.BLOCK, category="x"),
        ]
    )
    assert stage.action == Action.CRISIS
    assert stage.category() == "self_harm"


def test_empty_is_pass() -> None:
    assert StageVerdicts().action == Action.PASS


def test_audit_shape_has_no_content() -> None:
    stage = StageVerdicts(verdicts=[CheckVerdict(check="pii", action=Action.REDACT, category="email")])
    audit = stage.to_audit()
    assert audit["action"] == "redact"
    checks = audit["checks"]
    assert isinstance(checks, list) and checks[0]["check"] == "pii"
