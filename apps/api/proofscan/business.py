from datetime import datetime, timedelta
from typing import Annotated, Literal

from fastapi import APIRouter, Query
from pydantic import BaseModel
from sqlalchemy import text

from .auth import DB, Admin
from .db import now

router = APIRouter(prefix="/admin", tags=["business"])
BusinessPlatform = Literal["windows", "macos", "android", "ios", "visual"]


class Counts(BaseModel):
    purchases: int = 0
    handoffs: int = 0
    pickups: int = 0


class Period(Counts):
    active_merchant_workspaces: int
    median_share_minutes: float | None
    request_count: int
    shared_request_count: int


class TrendPoint(Counts):
    start: datetime
    end: datetime


class VerificationFunnel(BaseModel):
    requested: int
    opened: int
    consented: int
    submitted: int
    shared: int
    declined: int
    expired: int


class HandoffFunnel(BaseModel):
    created: int
    baseline: int
    issued: int
    acknowledged: int
    returned: int
    comparison_ready: int


class Attention(BaseModel):
    merchant_requests_waiting: int
    overdue_handoffs: int
    invalidated_reports: int
    bought: int
    passed: int
    deciding: int


class BusinessOverview(BaseModel):
    generated_at: datetime
    current_start: datetime
    previous_start: datetime
    current: Period
    previous: Period
    trend: list[TrendPoint]
    verification: VerificationFunnel
    handoff: HandoffFunnel
    attention: Attention


# A qualified completion is a first shared report or a signed return comparison.
# Invalidations are reported separately, so prior delivery volume stays stable.
COMPLETIONS = """
    SELECT v.shared_at AS completed_at,
        CASE WHEN v.baseline_report_id IS NULL THEN 'purchase' ELSE 'pickup' END AS kind,
        v.owner_id, v.merchant_purpose, v.created_at AS started_at
    FROM verification_requests AS v
    JOIN reports AS r ON r.verification_id = v.id
    JOIN report_signatures AS sig ON sig.report_id = r.id
    JOIN guest_sessions AS g ON g.verification_id = v.id
    JOIN scan_sessions AS s ON s.guest_id = g.id
    WHERE v.shared_at >= :previous_start AND v.shared_at < :generated_at
        AND s.platform <> 'simulator'
        AND (CAST(:platform AS text) IS NULL OR s.platform = :platform)
    UNION ALL
    SELECT c.created_at, 'handoff', h.owner_id, NULL, h.created_at
    FROM comparison_results AS c
    JOIN handoffs AS h ON h.id = c.handoff_id
    WHERE c.created_at >= :previous_start AND c.created_at < :generated_at
        AND h.mode <> 'simulator'
        AND (CAST(:platform AS text) IS NULL OR h.mode = :platform)
"""

COHORT = """
    SELECT v.created_at, v.opened_at, v.shared_at, v.expires_at, v.status,
        g.id AS guest_id, s.id AS scan_id
    FROM verification_requests AS v
    JOIN guest_sessions AS g ON g.verification_id = v.id
    LEFT JOIN scan_sessions AS s ON s.guest_id = g.id
    WHERE v.baseline_report_id IS NULL AND v.created_at >= :previous_start
        AND v.created_at < CAST(:generated_at AS timestamptz) - interval '48 hours'
        AND s.platform IS DISTINCT FROM 'simulator'
        AND (CAST(:platform AS text) IS NULL OR s.platform = :platform)
"""

PERIODS = text(f"""
    WITH completions AS ({COMPLETIONS}), cohort AS ({COHORT}),
        periods AS (
            SELECT 'current' AS name, CAST(:current_start AS timestamptz) AS starts,
                CAST(:generated_at AS timestamptz) AS ends
            UNION ALL SELECT 'previous', :previous_start, :current_start
        )
    SELECT p.name,
        count(*) FILTER (WHERE c.kind = 'purchase') AS purchases,
        count(*) FILTER (WHERE c.kind = 'handoff') AS handoffs,
        count(*) FILTER (WHERE c.kind = 'pickup') AS pickups,
        count(DISTINCT c.owner_id) FILTER (WHERE c.merchant_purpose IS NOT NULL)
            AS active_merchant_workspaces,
        percentile_cont(0.5) WITHIN GROUP (
            ORDER BY extract(epoch FROM (c.completed_at - c.started_at)) / 60
        ) FILTER (WHERE c.kind = 'purchase') AS median_share_minutes,
        (SELECT count(*) FROM cohort WHERE created_at >= p.starts
            AND created_at < p.ends - interval '48 hours') AS request_count,
        (SELECT count(*) FROM cohort WHERE created_at >= p.starts
            AND created_at < p.ends - interval '48 hours' AND shared_at < p.ends)
            AS shared_request_count
    FROM periods AS p
    LEFT JOIN completions AS c ON c.completed_at >= p.starts AND c.completed_at < p.ends
    GROUP BY p.name, p.starts, p.ends
""")

WEEKLY = text(f"""
    WITH completions AS ({COMPLETIONS})
    SELECT date_bin(interval '168 hours', completed_at, CAST(:current_start AS timestamptz)) AS week,
        count(*) FILTER (WHERE kind = 'purchase') AS purchases,
        count(*) FILTER (WHERE kind = 'handoff') AS handoffs,
        count(*) FILTER (WHERE kind = 'pickup') AS pickups
    FROM completions
    WHERE completed_at >= :current_start
    GROUP BY week
""")

VERIFICATION_FUNNEL = text(f"""
    WITH cohort AS ({COHORT})
    SELECT count(*) AS requested, count(v.opened_at) AS opened, count(sc.id) AS consented,
        count(rs.id) AS submitted, count(v.shared_at) AS shared,
        count(*) FILTER (WHERE v.status = 'DECLINED') AS declined,
        count(*) FILTER (
            WHERE v.status = 'EXPIRED' OR (
                v.expires_at <= :generated_at
                AND v.status IN ('LINK_CREATED', 'SELLER_OPENED', 'CONSENTED', 'SCANNING', 'SELLER_REVIEW')
            )
        ) AS expired
    FROM cohort AS v
    LEFT JOIN seller_consents AS sc ON sc.guest_id = v.guest_id
    LEFT JOIN hardware_snapshots AS rs ON rs.scan_id = v.scan_id
    WHERE v.created_at >= :current_start
""")

HANDOFF_FUNNEL = text("""
    SELECT count(*) AS created,
        count(*) FILTER (WHERE b.recorded_at < :generated_at) AS baseline,
        count(*) FILTER (
            WHERE h.issued_at < :generated_at OR (h.issued_at IS NULL AND h.status IN (
                'ACTIVE_HANDOFF', 'RETURN_SCANNING', 'COMPARING', 'REPORT_READY', 'CLOSED'
            ))
        ) AS issued,
        count(*) FILTER (WHERE a.accepted_at < :generated_at) AS acknowledged,
        count(*) FILTER (WHERE r.recorded_at < :generated_at) AS returned,
        count(*) FILTER (WHERE c.created_at < :generated_at) AS comparison_ready
    FROM handoffs AS h
    LEFT JOIN handoff_checkpoints AS b ON b.handoff_id = h.id AND b.phase = 'baseline'
    LEFT JOIN handoff_checkpoints AS r ON r.handoff_id = h.id AND r.phase = 'return'
    LEFT JOIN handoff_acceptances AS a ON a.handoff_id = h.id
    LEFT JOIN comparison_results AS c ON c.handoff_id = h.id
    WHERE h.created_at >= :current_start AND h.created_at < :generated_at
        AND h.mode <> 'simulator' AND (CAST(:platform AS text) IS NULL OR h.mode = :platform)
""")

ATTENTION = text("""
    SELECT
        (SELECT count(*) FROM verification_requests AS v
            JOIN guest_sessions AS g ON g.verification_id = v.id
            LEFT JOIN scan_sessions AS s ON s.guest_id = g.id
            WHERE v.merchant_purpose IS NOT NULL AND v.expires_at > :generated_at
                AND v.created_at < CAST(:generated_at AS timestamptz) - interval '24 hours'
                AND v.status IN ('LINK_CREATED', 'SELLER_OPENED', 'CONSENTED', 'SCANNING', 'SELLER_REVIEW')
                AND s.platform IS DISTINCT FROM 'simulator'
                AND (CAST(:platform AS text) IS NULL OR s.platform = :platform)
        ) AS merchant_requests_waiting,
        (SELECT count(*) FROM handoffs AS h
            WHERE h.due_at < :generated_at AND h.mode <> 'simulator'
                AND h.status IN ('ACTIVE_HANDOFF', 'RETURN_SCANNING')
                AND (CAST(:platform AS text) IS NULL OR h.mode = :platform)
        ) AS overdue_handoffs,
        (SELECT count(*) FROM report_invalidations AS i
            JOIN reports AS r ON r.id = i.report_id
            JOIN guest_sessions AS g ON g.verification_id = r.verification_id
            JOIN scan_sessions AS s ON s.guest_id = g.id
            WHERE i.created_at >= :current_start AND i.created_at < :generated_at
                AND s.platform <> 'simulator'
                AND (CAST(:platform AS text) IS NULL OR s.platform = :platform)
        ) + (SELECT count(*) FROM comparison_invalidations AS i
            JOIN comparison_results AS c ON c.id = i.report_id
            JOIN handoffs AS h ON h.id = c.handoff_id
            WHERE i.created_at >= :current_start AND i.created_at < :generated_at
                AND h.mode <> 'simulator' AND (CAST(:platform AS text) IS NULL OR h.mode = :platform)
        ) AS invalidated_reports,
        count(*) FILTER (WHERE v.buyer_outcome = 'bought') AS bought,
        count(*) FILTER (WHERE v.buyer_outcome = 'passed') AS passed,
        count(*) FILTER (WHERE v.buyer_outcome = 'deciding') AS deciding
    FROM verification_requests AS v
    JOIN guest_sessions AS g ON g.verification_id = v.id
    JOIN scan_sessions AS s ON s.guest_id = g.id
    WHERE v.shared_at >= :current_start AND v.shared_at < :generated_at
        AND v.buyer_outcome IS NOT NULL AND s.platform <> 'simulator'
        AND (CAST(:platform AS text) IS NULL OR s.platform = :platform)
""")


@router.get("/business", response_model=BusinessOverview)
async def overview(
    _: Admin,
    db: DB,
    days: Annotated[int, Query(ge=7, le=56, multiple_of=7)] = 28,
    platform: BusinessPlatform | None = None,
) -> BusinessOverview:
    generated_at = now()
    current_start = generated_at - timedelta(days=days)
    previous_start = current_start - timedelta(days=days)
    parameters = {
        "generated_at": generated_at,
        "current_start": current_start,
        "previous_start": previous_start,
        "platform": platform,
    }
    periods = {
        row["name"]: Period.model_validate(row)
        for row in (await db.execute(PERIODS, parameters)).mappings()
    }
    weekly = {
        row["week"]: Counts.model_validate(row)
        for row in (await db.execute(WEEKLY, parameters)).mappings()
    }
    trend = []
    for offset in range(0, days, 7):
        start = current_start + timedelta(days=offset)
        trend.append(
            TrendPoint(
                start=start,
                end=start + timedelta(days=7),
                **weekly.get(start, Counts()).model_dump(),
            )
        )
    verification = (await db.execute(VERIFICATION_FUNNEL, parameters)).mappings().one()
    handoff = (await db.execute(HANDOFF_FUNNEL, parameters)).mappings().one()
    attention = (await db.execute(ATTENTION, parameters)).mappings().one()
    return BusinessOverview(
        generated_at=generated_at,
        current_start=current_start,
        previous_start=previous_start,
        current=periods["current"],
        previous=periods["previous"],
        trend=trend,
        verification=VerificationFunnel.model_validate(verification),
        handoff=HandoffFunnel.model_validate(handoff),
        attention=Attention.model_validate(attention),
    )
