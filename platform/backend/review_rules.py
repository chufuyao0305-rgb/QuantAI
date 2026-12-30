"""Versioned, explainable strategy-review rating rules.

Numeric performance gates remain pending user confirmation. Current rules
block admission when source verification fails or out-of-sample evidence is
insufficient. Observed Rank IC and returns are disclosed, not used as
unapproved pass/fail cutoffs.
"""

RULE_VERSION = "quant-review-v1"

NUMERIC_GATES = dict(
    status="pending_user_confirmation",
    applied=False,
    note="具体绩效阈值待用户确认。当前评级公开观测到的样本外指标，但不把未确认数字当作通过或驳回门槛。",
)

BLOCKING = (
    "DATA_VERIFIED",
    "QUALITY_READY",
    "SEALED_OOS",
    "BACKTEST_EVIDENCE",
    "FROZEN_LINEAGE",
    "PAPER_ONLY",
)


def rules():
    return dict(
        rule_version=RULE_VERSION,
        states=["draft", "pending", "passed", "rejected", "archived"],
        blocking=list(BLOCKING),
        numeric_gates=NUMERIC_GATES,
        policy=[
            "VERIFY_BEFORE_ADMISSION",
            "SEALED_OOS_REQUIRED",
            "FROZEN_VERSION_REQUIRED",
            "PAPER_ACCOUNT_ONLY",
            "NUMERIC_THRESHOLDS_PENDING_USER_CONFIRMATION",
        ],
    )


def _check(code, passed, reason, observed=None, blocking=True):
    return dict(code=code, passed=bool(passed), blocking=blocking, reason=reason, observed=observed)


def rate(observed):
    """Build an explainable rating from already-collected observed facts."""
    checks = []
    verification = observed.get("verification") or {}
    quality = observed.get("quality") or {}
    guard = observed.get("overfit_guard") or {}
    backtest = observed.get("backtest") or {}
    lineage = observed.get("lineage") or {}
    paper = observed.get("paper") or {}

    verified = verification.get("verified") is True
    checks.append(_check(
        "DATA_VERIFIED",
        verified,
        "来源已核验" if verified else "数据核验未通过，阻断准入",
        dict(verified=verification.get("verified"), reasons=verification.get("reasons") or []),
    ))

    quality_ready = quality.get("status") == "ready"
    checks.append(_check(
        "QUALITY_READY",
        quality_ready,
        "质量状态为就绪" if quality_ready else "质量未就绪，阻断准入",
        dict(status=quality.get("status"), completeness=quality.get("completeness")),
    ))

    sample = guard.get("sample") or {}
    windows = guard.get("windows") or []
    test_ics = [w.get("test_rank_ic") for w in windows]
    sealed = (
        guard.get("final_test") == "sealed_evaluation_only"
        and guard.get("retune_from_test") is False
        and int(sample.get("test_rows") or 0) > 0
        and any(value is not None for value in test_ics)
    )
    checks.append(_check(
        "SEALED_OOS",
        sealed,
        "最终样本外已封存且含测试行" if sealed else "样本外证据不足，阻断准入",
        dict(final_test=guard.get("final_test"), retune_from_test=guard.get("retune_from_test"),
             test_rows=sample.get("test_rows"), test_rank_ic=test_ics),
    ))

    backtest_ok = backtest.get("status") == "succeeded" and bool(backtest.get("task_id"))
    checks.append(_check(
        "BACKTEST_EVIDENCE",
        backtest_ok,
        "已有成功的冻结预测回测" if backtest_ok else "缺少成功回测证据，阻断准入",
        dict(task_id=backtest.get("task_id"), status=backtest.get("status")),
    ))

    frozen_ok = lineage.get("matched") is True
    checks.append(_check(
        "FROZEN_LINEAGE",
        frozen_ok,
        "档案哈希与当前冻结版本一致" if frozen_ok else "冻结版本或证据哈希不一致，阻断准入",
        dict(matched=lineage.get("matched"), mismatches=lineage.get("mismatches") or []),
    ))

    paper_ok = paper.get("live_broker") is False and paper.get("real_capital") is False
    checks.append(_check(
        "PAPER_ONLY",
        paper_ok,
        "仅允许模拟账户，禁止真实资金" if paper_ok else "检测到真实资金或经纪商连接，阻断准入",
        dict(live_broker=paper.get("live_broker"), real_capital=paper.get("real_capital"),
             account_kind=paper.get("account_kind")),
    ))

    test_rank_ic = next((value for value in reversed(test_ics) if value is not None), None)
    observations = [
        _check("TEST_RANK_IC", test_rank_ic is not None,
               "已记录最终样本外 Rank IC，数值门槛待用户确认",
               dict(value=test_rank_ic), blocking=False),
        _check("EXCESS_RETURN", backtest.get("excess_return") is not None,
               "已记录超额收益，数值门槛待用户确认",
               dict(value=backtest.get("excess_return")), blocking=False),
        _check("INFORMATION_RATIO", backtest.get("information_ratio") is not None,
               "已记录信息比率，数值门槛待用户确认",
               dict(value=backtest.get("information_ratio")), blocking=False),
    ]

    blocking_failed = [item["code"] for item in checks if item["blocking"] and not item["passed"]]
    return dict(
        rule_version=RULE_VERSION,
        numeric_gates=NUMERIC_GATES,
        checks=checks,
        observations=observations,
        blocking_failed=blocking_failed,
        admission_blocked=bool(blocking_failed),
        conclusion="blocked" if blocking_failed else "eligible",
    )
