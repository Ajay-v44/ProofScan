import hmac
from datetime import datetime, timedelta
from enum import StrEnum
from typing import Annotated, Literal
from uuid import UUID, uuid4

from fastapi import APIRouter, HTTPException, Request, Response
from pydantic import AwareDatetime, BaseModel, Field, StringConstraints
from sqlalchemy import Select, exists, func, select

from .agent.usage import record_usage
from .auth import DB, Owner, set_cookie
from .config import settings
from .db import Notification, now
from .domain import InvalidTransition
from .handoff_models import (
    Acceptance,
    Asset,
    Checkpoint,
    CheckpointPhoto,
    Comparison,
    ComparisonInvalidation,
    Handoff,
)
from .pagination import PAGE_SIZE, before_record
from .pickup import VIEWS
from .schemas import Angle, GuestExchange, Hardware, Input, Label, ScanTicket, Submission, VisualFinding
from .services import fixture_hardware, new_token, signer, token_hash
from .signing import Signature
from .visual import compare_images, photo_work, process_photo

router = APIRouter(prefix="/handoffs", tags=["handoffs"])
Mode = Literal["windows", "visual", "simulator"]
Condition = Literal["clean", "visible_wear", "damaged"]


class State(StrEnum):
    DRAFT = "DRAFT"
    BASELINE_SCANNING = "BASELINE_SCANNING"
    BASELINE_CREATED = "BASELINE_CREATED"
    ACTIVE_HANDOFF = "ACTIVE_HANDOFF"
    RETURN_SCANNING = "RETURN_SCANNING"
    COMPARING = "COMPARING"
    REPORT_READY = "REPORT_READY"
    CLOSED = "CLOSED"


NEXT = {
    State.DRAFT: State.BASELINE_SCANNING,
    State.BASELINE_SCANNING: State.BASELINE_CREATED,
    State.BASELINE_CREATED: State.ACTIVE_HANDOFF,
    State.ACTIVE_HANDOFF: State.RETURN_SCANNING,
    State.RETURN_SCANNING: State.COMPARING,
    State.COMPARING: State.REPORT_READY,
    State.REPORT_READY: State.CLOSED,
}


def move(item: Handoff, target: State) -> None:
    if NEXT.get(State(item.status)) != target:
        raise InvalidTransition(f"Cannot move from {item.status} to {target}.")
    item.status = target


Accessory = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=60)]


class HandoffSchedule(Input):
    due_at: AwareDatetime | None = None


class CreateHandoff(HandoffSchedule):
    label: Label
    mode: Mode
    accessories: list[Accessory] = Field(default_factory=list, max_length=12)


class HandoffView(BaseModel):
    id: UUID
    asset_id: UUID
    label: str
    mode: Mode
    status: State
    receiver_accepted: bool
    report_id: UUID | None
    photos: list[str]
    photo_views: dict[str, list[Angle]] = Field(default_factory=dict)
    next_view: Angle | None = None
    capture_feedback: VisualFinding | None = None
    due_at: datetime | None
    accessories: list[str]
    overdue: bool


class CompleteCheckpoint(Input):
    condition: Condition
    note: Annotated[str, StringConstraints(strip_whitespace=True, max_length=400)] = ""
    reading: Submission | None = None
    returned_accessories: list[Accessory] | None = Field(default=None, max_length=12)


async def load(handoff_id: UUID, owner: UUID, db: DB, *, lock: bool = False) -> Handoff:
    query = select(Handoff).where(Handoff.id == handoff_id, Handoff.owner_id == owner)
    item = await db.scalar(query.with_for_update() if lock else query)
    if item is None:
        raise HTTPException(404, "Handoff not found.")
    return item


def handoff_details() -> Select[
    tuple[Handoff, str, bool, UUID | None, list[str] | None, list[str] | None]
]:
    accepted = exists().where(Acceptance.handoff_id == Handoff.id, Acceptance.accepted_at.is_not(None))
    report = select(Comparison.id).where(Comparison.handoff_id == Handoff.id).scalar_subquery()
    photos = (
        select(func.array_agg(Checkpoint.phase))
        .where(
            Checkpoint.handoff_id == Handoff.id,
            Checkpoint.photo_digest.is_not(None),
            Checkpoint.photo_expires_at > now(),
        )
        .scalar_subquery()
    )
    angled = (
        select(func.array_agg(func.concat(Checkpoint.phase, ":", CheckpointPhoto.angle)))
        .select_from(Checkpoint)
        .join(CheckpointPhoto)
        .where(Checkpoint.handoff_id == Handoff.id, CheckpointPhoto.expires_at > now())
        .scalar_subquery()
    )
    return select(Handoff, Asset.label, accepted, report, photos, angled).join(Asset)


def handoff_view(
    item: Handoff,
    label: str,
    accepted: bool,
    report_id: UUID | None,
    photos: list[str] | None,
    angled: list[str] | None,
) -> HandoffView:
    views = {
        phase: [angle for angle in VIEWS if f"{phase}:{angle}" in (angled or ())]
        for phase in ("baseline", "return")
    }
    phase = {
        State.BASELINE_SCANNING: "baseline",
        State.RETURN_SCANNING: "return",
    }.get(State(item.status))
    suggested = None
    if phase is not None:
        priority = tuple(views["baseline"]) if phase == "return" and views["baseline"] else VIEWS
        suggested = next((angle for angle in priority if angle not in views[phase]), None)
    return HandoffView.model_validate(
        {
            "id": item.id,
            "asset_id": item.asset_id,
            "label": label,
            "mode": item.mode,
            "status": item.status,
            "receiver_accepted": accepted,
            "report_id": report_id,
            "photos": sorted(
                set(photos or ()).union(phase for phase, angles in views.items() if angles)
            ),
            "photo_views": views,
            "next_view": suggested,
            "due_at": item.due_at,
            "accessories": item.accessories,
            "overdue": (
                item.due_at is not None
                and item.due_at < now()
                and item.status in {State.ACTIVE_HANDOFF, State.RETURN_SCANNING}
            ),
        }
    )


async def describe(item: Handoff, db: DB) -> HandoffView:
    details = (await db.execute(handoff_details().where(Handoff.id == item.id))).one()
    return handoff_view(*details._tuple())


@router.get("", response_model=list[HandoffView])
async def list_handoffs(owner: Owner, db: DB, before: UUID | None = None) -> list[HandoffView]:
    page = handoff_details().where(Handoff.owner_id == owner)
    if before is not None:
        page = page.where(before_record(Handoff, owner, before))
    items = await db.execute(
        page.order_by(Handoff.created_at.desc(), Handoff.id.desc()).limit(PAGE_SIZE)
    )
    return [handoff_view(*item._tuple()) for item in items]


@router.post("", response_model=HandoffView, status_code=201)
async def create_handoff(data: CreateHandoff, owner: Owner, db: DB) -> HandoffView:
    if data.mode == "simulator" and not settings().enable_simulator:
        raise HTTPException(403, "The simulator is disabled.")
    validate_due_date(data.due_at)
    if len(set(map(str.casefold, data.accessories))) != len(data.accessories):
        raise HTTPException(422, "Enter each accessory only once.")
    asset = Asset(
        owner_id=owner, label=data.label, category="object" if data.mode == "visual" else "computer"
    )
    db.add(asset)
    await db.flush()
    item = Handoff(
        owner_id=owner,
        asset_id=asset.id,
        mode=data.mode,
        status=State.DRAFT,
        due_at=data.due_at,
        accessories=data.accessories,
    )
    db.add(item)
    await db.flush()
    return await describe(item, db)


def validate_due_date(value: datetime | None) -> None:
    if value is not None and value <= now():
        raise HTTPException(422, "Choose a return date in the future.")


@router.post("/{handoff_id}/repeat", response_model=HandoffView, status_code=201)
async def repeat_handoff(
    handoff_id: UUID, data: HandoffSchedule, owner: Owner, db: DB
) -> HandoffView:
    previous = await load(handoff_id, owner, db, lock=True)
    if previous.status != State.CLOSED:
        raise HTTPException(409, "Close the previous handoff before starting a new one.")
    if previous.mode == "simulator" and not settings().enable_simulator:
        raise HTTPException(403, "The simulator is disabled.")
    validate_due_date(data.due_at)
    asset_id = await db.scalar(
        select(Asset.id).where(Asset.id == previous.asset_id, Asset.owner_id == owner).with_for_update()
    )
    if asset_id is None:
        raise HTTPException(404, "Asset not found.")
    if await db.scalar(
        select(exists().where(Handoff.asset_id == asset_id, Handoff.status != State.CLOSED))
    ):
        raise HTTPException(409, "This asset already has an open handoff.")
    item = Handoff(
        owner_id=owner,
        asset_id=asset_id,
        mode=previous.mode,
        status=State.DRAFT,
        due_at=data.due_at,
        accessories=previous.accessories,
    )
    db.add(item)
    await db.flush()
    return await describe(item, db)


@router.get("/{handoff_id}", response_model=HandoffView)
async def get_handoff(handoff_id: UUID, owner: Owner, db: DB) -> HandoffView:
    return await describe(await load(handoff_id, owner, db), db)


@router.post("/{handoff_id}/start")
async def begin_checkpoint(
    handoff_id: UUID, owner: Owner, db: DB
) -> dict[str, ScanTicket | HandoffView | None]:
    item = await load(handoff_id, owner, db, lock=True)
    if item.status == State.DRAFT:
        move(item, State.BASELINE_SCANNING)
    elif item.status == State.ACTIVE_HANDOFF:
        move(item, State.RETURN_SCANNING)
    checkpoint = await current_checkpoint(item, db, create=True)
    ticket = None
    if item.mode == "windows":
        raw, digest = new_token()
        checkpoint.ticket_digest = digest
        checkpoint.requested_at = now()
        checkpoint.ticket_expires_at = checkpoint.requested_at + timedelta(minutes=15)
        ticket = ScanTicket(
            scan_id=checkpoint.id,
            challenge=raw,
            issued_at=checkpoint.requested_at,
            expires_at=checkpoint.ticket_expires_at,
        )
    return {"ticket": ticket, "handoff": await describe(item, db)}


async def current_checkpoint(item: Handoff, db: DB, *, create: bool = False) -> Checkpoint:
    phases = {State.BASELINE_SCANNING: "baseline", State.RETURN_SCANNING: "return"}
    phase = phases.get(State(item.status))
    if phase is None:
        raise HTTPException(409, "A baseline or return checkpoint must be in progress.")
    checkpoint = await db.scalar(
        select(Checkpoint).where(
            Checkpoint.handoff_id == item.id,
            Checkpoint.phase == phase,
        )
    )
    if checkpoint is None:
        if not create:
            raise HTTPException(409, "Start the checkpoint first.")
        checkpoint = Checkpoint(handoff_id=item.id, phase=phase)
        db.add(checkpoint)
        await db.flush()
    return checkpoint


@router.post("/{handoff_id}/photos", response_model=HandoffView)
async def save_checkpoint_photo(
    handoff_id: UUID, request: Request, owner: Owner, db: DB, angle: Angle | None = None
) -> HandoffView:
    item = await load(handoff_id, owner, db, lock=True)
    if item.mode == "simulator":
        raise HTTPException(422, "The simulator uses its own visual condition.")
    checkpoint = await current_checkpoint(item, db)
    try:
        photo = await photo_work.run(process_photo, await request.body())
    except ValueError as exc:
        await record_usage(db, "handoff_visual", accepted=False)
        await db.commit()
        raise HTTPException(422, str(exc)) from exc
    expiry = now() + timedelta(days=settings().evidence_retention_days)
    feedback = None
    if angle is None:
        checkpoint.jpeg = photo.jpeg
        checkpoint.photo_digest = photo.digest
        checkpoint.photo_expires_at = expiry
    else:
        saved = await db.scalar(
            select(CheckpointPhoto).where(
                CheckpointPhoto.checkpoint_id == checkpoint.id, CheckpointPhoto.angle == angle
            )
        )
        repeated = await db.scalar(
            select(CheckpointPhoto.id).where(
                CheckpointPhoto.checkpoint_id == checkpoint.id,
                CheckpointPhoto.angle != angle,
                CheckpointPhoto.digest == photo.digest,
                CheckpointPhoto.expires_at > now(),
            )
        )
        if repeated is not None:
            raise HTTPException(422, "Use a freshly captured view for each side.")
        if saved is None:
            saved = CheckpointPhoto(checkpoint_id=checkpoint.id, angle=angle)
            db.add(saved)
        saved.jpeg = photo.jpeg
        saved.digest = photo.digest
        saved.descriptor = photo.descriptor
        saved.expires_at = expiry
        if checkpoint.phase == "return":
            baseline = (
                await db.execute(
                    select(CheckpointPhoto.jpeg, CheckpointPhoto.descriptor)
                    .join(Checkpoint)
                    .where(
                        Checkpoint.handoff_id == item.id,
                        Checkpoint.phase == "baseline",
                        CheckpointPhoto.angle == angle,
                        CheckpointPhoto.expires_at > now(),
                    )
                )
            ).one_or_none()
            if baseline is not None:
                status, detail = await photo_work.run(
                    compare_images,
                    baseline.jpeg,
                    photo.jpeg,
                    baseline.descriptor,
                    photo.descriptor,
                )
                feedback = VisualFinding(angle=angle, status=status, detail=detail)
    await record_usage(db, "handoff_visual", accepted=True)
    result = await describe(item, db)
    result.capture_feedback = feedback
    if feedback is not None and feedback.status in {"retake", "reused"}:
        result.next_view = angle
    return result


@router.get("/{handoff_id}/photos/{phase}", response_class=Response)
async def checkpoint_photo(
    handoff_id: UUID,
    phase: Literal["baseline", "return"],
    owner: Owner,
    db: DB,
    angle: Angle | None = None,
) -> Response:
    await load(handoff_id, owner, db)
    if angle is not None:
        jpeg = await db.scalar(
            select(CheckpointPhoto.jpeg)
            .join(Checkpoint)
            .where(
                Checkpoint.handoff_id == handoff_id,
                Checkpoint.phase == phase,
                CheckpointPhoto.angle == angle,
                CheckpointPhoto.expires_at > now(),
            )
        )
        if jpeg is None:
            raise HTTPException(404, "This photo is unavailable or has expired.")
        return Response(content=jpeg, media_type="image/jpeg")
    jpeg = await db.scalar(
        select(Checkpoint.jpeg).where(
            Checkpoint.handoff_id == handoff_id,
            Checkpoint.phase == phase,
            Checkpoint.photo_expires_at > now(),
        )
    )
    if jpeg is None:
        raise HTTPException(404, "This photo is unavailable or has expired.")
    return Response(content=jpeg, media_type="image/jpeg")


def exercise_reading(
    item: Handoff, checkpoint: Checkpoint, data: CompleteCheckpoint, *, has_photo: bool
) -> Hardware | None:
    if item.mode == "simulator":
        if not settings().enable_simulator:
            raise HTTPException(403, "The simulator is disabled.")
        return fixture_hardware("verified" if checkpoint.phase == "baseline" else "misrepresented")
    if item.mode == "visual":
        if not has_photo:
            raise HTTPException(422, "Add a checkpoint photo first.")
        if data.reading:
            raise HTTPException(422, "This checkpoint uses a photo and an owner condition record.")
        return None
    reading = data.reading
    if (
        not reading
        or reading.platform != "windows"
        or reading.scan_id != checkpoint.id
        or not checkpoint.ticket_digest
        or not checkpoint.ticket_expires_at
        or checkpoint.ticket_expires_at <= now()
        or not hmac.compare_digest(token_hash(reading.challenge), checkpoint.ticket_digest)
        or not reading.hardware
        or not (reading.hardware.cpu or reading.hardware.memory_gib or reading.hardware.drives)
    ):
        raise HTTPException(422, "Import readings from the current Windows checkpoint ticket.")
    return reading.hardware


def compare(before: Checkpoint, after: Checkpoint) -> list[dict]:
    def material(snapshot: dict) -> dict:
        return {
            "Memory (GiB)": snapshot.get("memory_gib"),
            "Largest drive (GB)": max(
                (item["capacity_gb"] for item in snapshot.get("drives", [])), default=None
            ),
            "Battery health (%)": snapshot.get("battery_health_percent"),
            "Processor": ", ".join(snapshot.get("cpu", [])) or None,
            "Graphics": ", ".join(snapshot.get("gpu", [])) or None,
        }

    left = material(before.hardware or {})
    right = material(after.hardware or {})
    result: list[dict] = []
    for metric, value in left.items():
        compared = right[metric]
        if value is None and compared is None:
            continue
        status = (
            "UNAVAILABLE"
            if value is None or compared is None
            else "MATCH"
            if value == compared
            else "MISMATCH"
        )
        result.append({"metric": metric, "before": value, "after": compared, "status": status})
    result.append(
        {
            "metric": "Recorded exterior condition",
            "before": before.condition,
            "after": after.condition,
            "status": "MATCH" if before.condition == after.condition else "MISMATCH",
        }
    )
    return result


@router.post("/{handoff_id}/record", response_model=HandoffView)
async def complete_checkpoint(
    handoff_id: UUID, data: CompleteCheckpoint, owner: Owner, db: DB
) -> HandoffView:
    item = await load(handoff_id, owner, db, lock=True)
    record = await current_checkpoint(item, db)
    if record.phase == "return" and item.accessories:
        if data.returned_accessories is None:
            raise HTTPException(422, "Review the accessory checklist before recording the return.")
        returned = set(data.returned_accessories)
        if not returned.issubset(item.accessories):
            raise HTTPException(422, "Choose accessories from the original checklist.")
        record.returned_accessories = [name for name in item.accessories if name in returned]
    has_angle = await db.scalar(
        select(CheckpointPhoto.id)
        .where(
            CheckpointPhoto.checkpoint_id == record.id,
            CheckpointPhoto.expires_at > now(),
        )
        .limit(1)
    )
    has_legacy = (
        record.photo_expires_at is not None
        and record.photo_expires_at > now()
        and record.photo_digest is not None
    )
    hardware = exercise_reading(item, record, data, has_photo=has_angle is not None or has_legacy)
    record.hardware = hardware.model_dump(mode="json") if hardware else None
    record.condition = (
        ("clean" if record.phase == "baseline" else "visible_wear")
        if item.mode == "simulator"
        else data.condition
    )
    record.note = (
        ("Baseline exterior" if record.phase == "baseline" else "New scratch")
        if item.mode == "simulator"
        else data.note
    )
    record.recorded_at = now()
    record.ticket_digest = None
    if record.phase == "baseline":
        move(item, State.BASELINE_CREATED)
    else:
        move(item, State.COMPARING)
        before = await db.scalar(
            select(Checkpoint).where(Checkpoint.handoff_id == item.id, Checkpoint.phase == "baseline")
        )
        assert before and before.recorded_at
        asset = await db.get(Asset, item.asset_id)
        assert asset
        report_id = uuid4()
        differences = compare(before, record)
        if item.mode == "simulator":
            differences.append(
                {
                    "metric": "Memory module (simulated)",
                    "before": "Samsung 16 GiB",
                    "after": "Crucial 8 GiB",
                    "status": "MISMATCH",
                }
            )
        visual_findings, digests = await compare_checkpoint_views(db, before.id, record.id)
        payload = {
            "schema_version": 1,
            "kind": "handoff",
            "report_id": str(report_id),
            "handoff_id": str(item.id),
            "asset_id": str(asset.id),
            "label": asset.label,
            "mode": item.mode,
            "identity_confidence": "UNAVAILABLE",
            "differences": differences,
            "visual_findings": [finding.model_dump(mode="json") for finding in visual_findings],
            "baseline": {
                "recorded_at": before.recorded_at.isoformat(),
                "note": before.note,
                "photo_digest": before.photo_digest,
                "photo_digests": digests.get(before.id, {}),
            },
            "return": {
                "recorded_at": record.recorded_at.isoformat(),
                "note": record.note,
                "photo_digest": record.photo_digest,
                "photo_digests": digests.get(record.id, {}),
            },
        }
        if item.accessories:
            payload["schema_version"] = 2
            payload["accessories"] = {
                "issued": item.accessories,
                "returned": record.returned_accessories,
            }
        signature = signer().sign(payload)
        db.add(
            Comparison(
                id=report_id,
                handoff_id=item.id,
                payload=payload,
                digest=signature.digest,
                signature=signature.value,
                key_id=signature.key_id,
            )
        )
        db.add(Notification(owner_id=owner, handoff_id=item.id, event="HANDOFF_REPORT_READY"))
        move(item, State.REPORT_READY)
    return await describe(item, db)


async def compare_checkpoint_views(
    db: DB, before: UUID, after: UUID
) -> tuple[list[VisualFinding], dict[UUID, dict[str, str]]]:
    rows = await db.execute(
        select(
            CheckpointPhoto.checkpoint_id,
            CheckpointPhoto.angle,
            CheckpointPhoto.digest,
            CheckpointPhoto.jpeg,
            CheckpointPhoto.descriptor,
            CheckpointPhoto.expires_at,
        ).where(CheckpointPhoto.checkpoint_id.in_([before, after]))
    )
    photos = {(row.checkpoint_id, row.angle): row for row in rows}
    digests: dict[UUID, dict[str, str]] = {}
    for (checkpoint, angle), row in photos.items():
        digests.setdefault(checkpoint, {})[angle] = row.digest
    findings = []
    for angle in VIEWS:
        left, right = photos.get((before, angle)), photos.get((after, angle))
        if left is None and right is None:
            continue
        first = left.jpeg if left is not None and left.expires_at > now() else None
        second = right.jpeg if right is not None and right.expires_at > now() else None
        status, detail = await photo_work.run(
            compare_images,
            first,
            second,
            left.descriptor if left is not None else None,
            right.descriptor if right is not None else None,
        )
        findings.append(VisualFinding(angle=angle, status=status, detail=detail))
    return findings, digests


@router.post("/{handoff_id}/activate", response_model=HandoffView)
async def activate(handoff_id: UUID, owner: Owner, db: DB) -> HandoffView:
    item = await load(handoff_id, owner, db, lock=True)
    move(item, State.ACTIVE_HANDOFF)
    item.issued_at = now()
    return await describe(item, db)


@router.post("/{handoff_id}/close", response_model=HandoffView)
async def close(handoff_id: UUID, owner: Owner, db: DB) -> HandoffView:
    item = await load(handoff_id, owner, db, lock=True)
    move(item, State.CLOSED)
    return await describe(item, db)


@router.get("/{handoff_id}/report")
async def handoff_report(handoff_id: UUID, owner: Owner, db: DB) -> dict:
    item = await load(handoff_id, owner, db)
    report = await db.scalar(select(Comparison).where(Comparison.handoff_id == item.id))
    if report is None:
        raise HTTPException(404, "Comparison is not ready.")
    signature = Signature(report.digest, report.signature, report.key_id)
    invalidated = await db.get(ComparisonInvalidation, report.id) is not None
    return {
        "payload": report.payload,
        "digest": report.digest,
        "signature": report.signature,
        "key_id": report.key_id,
        "valid": not invalidated and signer().verify(report.payload, signature),
    }


@router.post("/{handoff_id}/invite")
async def invite(handoff_id: UUID, owner: Owner, db: DB) -> dict[str, str]:
    item = await load(handoff_id, owner, db, lock=True)
    if item.status not in {State.BASELINE_CREATED, State.ACTIVE_HANDOFF}:
        raise HTTPException(409, "Create a baseline before inviting the receiver.")
    invite = await db.scalar(select(Acceptance).where(Acceptance.handoff_id == item.id))
    if invite and invite.accepted_at:
        raise HTTPException(409, "The receiver already accepted.")
    raw, digest = new_token()
    if invite is None:
        invite = Acceptance(handoff_id=item.id)
        db.add(invite)
    invite.token_digest = digest
    invite.expires_at = now() + timedelta(days=2)
    return {"url": f"{settings().web_origin.rstrip('/')}/accept/{item.id}#{raw}"}


ACCEPTANCE_COOKIE = "proofscan_acknowledgment"


@router.get("/{handoff_id}/accept")
async def acknowledgment(handoff_id: UUID, request: Request, db: DB) -> dict[str, bool]:
    token = request.cookies.get(ACCEPTANCE_COOKIE)
    if token is None or len(token) != 43:
        return {"accepted": False}
    recorded = await db.scalar(
        select(Acceptance.accepted_at).where(
            Acceptance.handoff_id == handoff_id,
            Acceptance.token_digest == token_hash(token),
            Acceptance.expires_at > now(),
        )
    )
    return {"accepted": recorded is not None}


@router.post("/{handoff_id}/accept")
async def accept(
    handoff_id: UUID, data: GuestExchange, db: DB, response: Response
) -> dict[str, datetime]:
    item = await db.scalar(select(Handoff).where(Handoff.id == handoff_id).with_for_update())
    if item is None or item.status not in {State.BASELINE_CREATED, State.ACTIVE_HANDOFF}:
        raise HTTPException(404, "This handoff invitation is unavailable.")
    invite = await db.scalar(
        select(Acceptance).where(
            Acceptance.handoff_id == item.id,
            Acceptance.token_digest == token_hash(data.token),
            Acceptance.expires_at > now(),
        )
    )
    if invite is None:
        raise HTTPException(404, "This handoff invitation is unavailable.")
    if invite.accepted_at is None:
        invite.accepted_at = now()
    path = f"/api/v1/handoffs/{handoff_id}/accept"
    set_cookie(
        response,
        ACCEPTANCE_COOKIE,
        data.token,
        path,
        max(0, int((invite.expires_at - now()).total_seconds())),
    )
    return {"accepted_at": invite.accepted_at}
