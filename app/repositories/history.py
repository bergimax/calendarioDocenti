"""
Change history of a weekly schedule: the audit log of every change and the
temporary snapshots that let the admin go back.

A snapshot is taken *before* each change (generate over an existing draft,
assign/modify a slot, approve/reject a conflict, quick actions, restore) and
is committed together with the change, so a failed change leaves nothing
behind. Approving the schedule deletes the week's snapshots; the audit log is
kept. Snapshots hold ids only (no names), like the audit log.
"""
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional

from sqlalchemy.orm import Session

from app.security import current_admin_id
from app.models import Admin, AuditLog, ConflittoGestito, OrarioSettimanale, OrarioSnapshot, SlotLezione

def _now() -> datetime:
    """Naive UTC with microseconds: the column's default has second resolution, which
    cannot order several changes made within the same second."""
    return datetime.now(timezone.utc).replace(tzinfo=None)


_SLOT_FIELDS = (
    "classe_id", "docente_id", "materia_id", "giorno", "ora_inizio", "ora_fine",
    "accoppiata", "classe_accoppiata_id",
)


def capture_state(db: Session, orario: OrarioSettimanale) -> Dict[str, Any]:
    """The week as it is right now (call before changing it)."""
    slots = db.query(SlotLezione).filter(SlotLezione.orario_settimanale_id == orario.id).all()
    handled = db.query(ConflittoGestito).filter(ConflittoGestito.orario_settimanale_id == orario.id).all()
    return {
        "slots": [{f: getattr(s, f) for f in _SLOT_FIELDS} for s in slots],
        "conflitti_gestiti": [{"chiave": c.chiave, "azione": c.azione} for c in handled],
        "quality_score": orario.quality_score,
        "quality_level": orario.quality_level,
        "n_conflitti_soft": orario.n_conflitti_soft,
    }


def record_change(
    db: Session, scuola_id: str, orario: OrarioSettimanale, azione: str,
    dettagli: Optional[Dict[str, Any]] = None, before: Optional[Dict[str, Any]] = None,
) -> None:
    """
    Add the audit entry (and the snapshot of `before`, if given) to the
    session; the caller commits. The entry's dettagli carry `snapshot_id` so
    the log shows which snapshot undoes that change.
    """
    dettagli = dict(dettagli or {})
    if before is not None:
        snap = OrarioSnapshot(orario_settimanale_id=orario.id, azione=azione, stato=before, created_at=_now())
        db.add(snap)
        db.flush()
        dettagli["snapshot_id"] = snap.id
    db.add(AuditLog(
        scuola_id=scuola_id, orario_settimanale_id=orario.id, azione=azione, dettagli=dettagli,
        admin_id=current_admin_id.get(), timestamp=_now(),
    ))


def list_log(db: Session, orario: OrarioSettimanale) -> List[Dict[str, Any]]:
    """Every recorded change of the week, newest first."""
    rows = db.query(AuditLog).filter(AuditLog.orario_settimanale_id == orario.id).order_by(
        AuditLog.timestamp.desc(), AuditLog.id,
    ).all()
    emails = {
        a.id: a.email for a in db.query(Admin).filter(
            Admin.id.in_({r.admin_id for r in rows if r.admin_id}),
        ).all()
    }
    return [
        {
            "id": r.id, "azione": r.azione, "admin_id": r.admin_id, "admin": emails.get(r.admin_id),
            "dettagli": r.dettagli or {},
            "timestamp": r.timestamp.isoformat() if r.timestamp else None,
            "snapshot_id": (r.dettagli or {}).get("snapshot_id"),
        }
        for r in rows
    ]


def list_snapshots(db: Session, orario: OrarioSettimanale) -> List[Dict[str, Any]]:
    rows = db.query(OrarioSnapshot).filter(
        OrarioSnapshot.orario_settimanale_id == orario.id,
    ).order_by(OrarioSnapshot.created_at.desc(), OrarioSnapshot.id).all()
    return [
        {
            "id": r.id, "azione": r.azione,
            "created_at": r.created_at.isoformat() if r.created_at else None,
            "n_slots": len(r.stato.get("slots", [])),
            "quality_level": r.stato.get("quality_level"),
        }
        for r in rows
    ]


def restore_snapshot(db: Session, scuola_id: str, orario: OrarioSettimanale, snapshot_id: str) -> bool:
    """
    Put the week back as it was in the snapshot. The current state is
    snapshotted first, so a restore can itself be undone. False if the
    snapshot does not belong to this week. The caller commits.
    """
    snap = db.query(OrarioSnapshot).filter(
        OrarioSnapshot.id == snapshot_id, OrarioSnapshot.orario_settimanale_id == orario.id,
    ).first()
    if not snap:
        return False
    before = capture_state(db, orario)
    state = snap.stato
    db.query(SlotLezione).filter(SlotLezione.orario_settimanale_id == orario.id).delete(synchronize_session=False)
    db.query(ConflittoGestito).filter(
        ConflittoGestito.orario_settimanale_id == orario.id,
    ).delete(synchronize_session=False)
    for s in state["slots"]:
        db.add(SlotLezione(orario_settimanale_id=orario.id, **s))
    for c in state.get("conflitti_gestiti", []):
        db.add(ConflittoGestito(orario_settimanale_id=orario.id, chiave=c["chiave"], azione=c["azione"]))
    orario.quality_score = state.get("quality_score")
    orario.quality_level = state.get("quality_level")
    orario.n_conflitti_soft = state.get("n_conflitti_soft", 0)
    record_change(db, scuola_id, orario, "RESTORE_SNAPSHOT",
                  {"ripristinato": snapshot_id, "azione_annullata": snap.azione}, before)
    return True


def purge_snapshots(db: Session, orario: OrarioSettimanale) -> int:
    """Delete the week's snapshots (on approval). The caller commits."""
    return db.query(OrarioSnapshot).filter(
        OrarioSnapshot.orario_settimanale_id == orario.id,
    ).delete(synchronize_session=False)
