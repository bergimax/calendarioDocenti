"""Ore del docente in più/in meno: non colorano più la cella (si vedono nella pagina «Ore docenti»)."""

from app.domain.solver import AVVISO_KINDS
from app.services.schedule import ScheduleService


def _conflict(kind, chiave, avviso, **kw):
    return {"kind": kind, "chiave": chiave, "avviso": avviso, "classe_id": "c1", "docente_id": "d1", **kw}


def test_avviso_kinds_are_hours_off_target_only():
    assert AVVISO_KINDS == {"ore_target_deviation", "monte_ore_exceeded"}


def test_hours_off_target_leaves_the_cell_untouched():
    slots = [{"classe_id": "c1", "docente_id": "d1", "giorno": "LUNEDI", "ora_inizio": 8}]
    ScheduleService._mark_slot_conflicts(slots, [_conflict("ore_target_deviation", "k1", True)])
    assert slots[0]["conflitto"] is False
    assert slots[0]["avviso"] is False
    assert slots[0]["conflitto_chiavi"] == []


def test_real_conflict_stays_red_and_ignores_the_avviso_on_the_same_cell():
    slots = [{"classe_id": "c1", "docente_id": "d1", "giorno": "LUNEDI", "ora_inizio": 8}]
    ScheduleService._mark_slot_conflicts(slots, [
        _conflict("ore_target_deviation", "k1", True),
        _conflict("teoria_consecutive", "k2", False, giorno="LUNEDI"),
    ])
    assert slots[0]["conflitto"] is True
    assert slots[0]["avviso"] is False
    assert slots[0]["conflitto_chiavi"] == ["k2"]


def test_paired_lesson_highlights_both_classes_for_real_conflicts_only():
    """Un conflitto vero di una classe accoppiata evidenzia le celle di entrambe le classi."""
    slots = [
        {"classe_id": "c1", "classe_accoppiata_id": "c2", "docente_id": "d1", "giorno": "LUNEDI", "ora_inizio": 8},
        {"classe_id": "c2", "classe_accoppiata_id": "c1", "docente_id": "d1", "giorno": "LUNEDI", "ora_inizio": 8},
        {"classe_id": "c3", "docente_id": "d2", "giorno": "LUNEDI", "ora_inizio": 8},
    ]
    ScheduleService._mark_slot_conflicts(slots, [_conflict("teoria_consecutive", "k1", False, classe_id="c2", giorno="LUNEDI")])
    assert [s["conflitto"] for s in slots] == [True, True, False]
    ScheduleService._mark_slot_conflicts(slots, [_conflict("ore_target_deviation", "k2", True, classe_id="c2")])
    assert [s["conflitto"] for s in slots] == [False, False, False]
