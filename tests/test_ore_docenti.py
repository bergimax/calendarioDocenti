"""Pagina «Ore docenti»: residuo, ritmo, ore necessarie a settimana e raggiungibilità del target."""
from datetime import date

import pytest

from app.services import ore_docenti as oh


# ---- pure rules -------------------------------------------------------------------------

def test_done_when_nothing_is_left():
    assert oh.classifica(0, 10, 30, None)[0] == oh.COMPLETATO


def test_not_reachable_when_needed_hours_exceed_availability():
    stato, necessarie, msg = oh.classifica(residuo=120, utili=10, capacita=10, ritmo=12)
    assert stato == oh.NON_RAGGIUNGIBILE
    assert necessarie == 12
    assert "mancano 2.0h a settimana" in msg and "20h in tutto" in msg


def test_not_reachable_without_weeks_left():
    assert oh.classifica(residuo=5, utili=0, capacita=30, ritmo=None)[0] == oh.NON_RAGGIUNGIBILE


def test_pace_against_needed_hours_within_tolerance():
    assert oh.classifica(100, 10, 30, 10)[0] == oh.IN_LINEA        # needs 10, does 10
    assert oh.classifica(100, 10, 30, 9)[0] == oh.IN_LINEA         # -1h is the tolerated deviation
    assert oh.classifica(100, 10, 30, 7)[0] == oh.IN_RITARDO
    assert oh.classifica(100, 10, 30, 13)[0] == oh.IN_ANTICIPO


def test_no_approved_week_yet_is_in_line_with_a_note():
    stato, _, msg = oh.classifica(100, 10, 30, None)
    assert stato == oh.IN_LINEA and "non ancora misurabile" in msg


def test_capacity_counts_available_hours_and_defaults_to_the_full_grid():
    grid = {"lunedi": [{"disponibile": True}, {"disponibile": False}], "martedi": [{"disponibile": True}]}
    assert oh.capacita_settimanale(grid) == 2
    assert oh.capacita_settimanale(None) == 30


# ---- calendar ---------------------------------------------------------------------------

def test_closed_weeks_are_not_useful_weeks(client, school_setup):
    from app.database import SessionLocal
    from app.models import CalendarioAnnuale, Scuola

    with SessionLocal() as db:
        scuola = db.query(Scuola).filter_by(id="sch_1").first()
        da = date(2026, 5, 4)  # Monday
        before = oh.settimane_utili(db, scuola, da)
        for i in range(5):  # the whole week of 2026-05-11 closed for the school
            db.add(CalendarioAnnuale(scuola_id="sch_1", data=date(2026, 5, 11 + i), flag_chiusura=True))
        db.commit()
        assert oh.settimane_utili(db, scuola, da) == before - 1


# ---- API --------------------------------------------------------------------------------

@pytest.fixture(autouse=True)
def fixed_today(monkeypatch):
    """The fixture school runs 2026-01-01..2026-06-30: pin "today" inside it."""
    monkeypatch.setattr(oh, "_oggi", lambda: date(2026, 1, 5))


def _riepilogo(client):
    r = client.get("/api/docenti/ore")
    assert r.status_code == 200, r.text
    return r.json()


def _per_nome(body, nome):
    return next(d for d in body["docenti"] if d["nome"] == nome)


def test_endpoint_lists_every_active_docente_with_residual_and_needed_pace(client, school_setup):
    body = _riepilogo(client)
    assert body["settimana_riferimento"] is not None
    assert body["settimane_utili"] > 0
    alfa = _per_nome(body, "Prof Alfa")
    assert alfa["residuo"] == 180          # 90h in 1A + 90h in 1B ("Singola": no pairing yet)
    assert alfa["necessarie_settimana"] == round(180 / body["settimane_utili"], 1)
    assert alfa["capacita_settimana"] == 30
    assert {a["classe"] for a in alfa["assegnazioni"]} == {"1A", "1B"}


def test_joint_hours_count_once_for_the_docente(client, paired_school_setup):
    alfa = _per_nome(_riepilogo(client), "Prof Alfa")
    assert alfa["residuo"] == 90           # the 1A+1B pair shares one monte ore


def test_not_reachable_flagged_with_the_availability_limit(client, school_setup):
    from app.database import SessionLocal
    from app.models import DisponibilitaSettimanale

    beta = school_setup["teachers_by_name"]["Prof Beta"]
    grid = {g: [] for g in ("lunedi", "martedi", "mercoledi", "giovedi", "venerdi")}
    grid["lunedi"] = [{"ora_inizio": "08:00", "ora_fine": "09:00", "disponibile": True}]
    with SessionLocal() as db:
        db.add(DisponibilitaSettimanale(scuola_id="sch_1", docente_id=beta,
                                        settimana_inizio=date(2026, 1, 5), giorni_fasce=grid))
        db.commit()
    body = _riepilogo(client)
    b = _per_nome(body, "Prof Beta")
    assert b["capacita_settimana"] == 1
    assert b["stato"] == oh.NON_RAGGIUNGIBILE and "mancano" in b["messaggio"]
    assert body["n_problemi"] >= 1
    assert body["docenti"][0]["nome"] == "Prof Beta"   # problems first


def test_approval_stores_the_week_with_the_target_of_the_moment(client, school_setup):
    week = school_setup["week_start"]
    assert client.post("/api/schedule/generate", json={"week_start": week}).json()["status"] == "generated"
    prima = _per_nome(_riepilogo(client), "Prof Alfa")["residuo"]
    assert client.post(f"/api/schedule/{week}/approve").json()["status"] == "approved"

    from app.database import SessionLocal
    from app.models import DocenteOreSettimana
    with SessionLocal() as db:
        rows = db.query(DocenteOreSettimana).filter_by(settimana_inizio=date.fromisoformat(week)).all()
    assert rows, "approval must write the per-docente week"
    alfa_id = school_setup["teachers_by_name"]["Prof Alfa"]
    riga = next(r for r in rows if r.docente_id == alfa_id)
    assert riga.residuo_dopo == prima - riga.ore_fatte
    assert riga.ore_target and riga.ore_target > 0

    serie = {s["settimana"]: s for s in _per_nome(_riepilogo(client), "Prof Alfa")["serie"]}
    assert serie[week]["stato"] == "APPROVATO"
    assert serie[week]["ore"] == riga.ore_fatte
    assert serie[week]["target"] == round(riga.ore_target, 1)


def test_draft_week_appears_in_the_series_but_not_in_the_pace(client, school_setup):
    week = school_setup["week_start"]
    client.post("/api/schedule/generate", json={"week_start": week})
    alfa = _per_nome(_riepilogo(client), "Prof Alfa")
    assert [s["stato"] for s in alfa["serie"]] == ["BOZZA"]
    assert alfa["ritmo_recente"] is None and alfa["ore_erogate"] == 0


def test_segreteria_can_read(client, school_setup):
    from app.main import app
    from app.models import Admin
    from app.security import get_current_admin
    app.dependency_overrides[get_current_admin] = lambda: Admin(id="seg", email="s@x.it", role="SEGRETERIA")
    assert client.get("/api/docenti/ore").status_code == 200


def test_requires_login():
    from fastapi.testclient import TestClient
    from app.main import app
    assert TestClient(app).get("/api/docenti/ore").status_code == 401


def test_reference_week_follows_the_work_not_the_start_of_the_year(client, school_setup):
    from app.database import SessionLocal
    from app.models import OrarioSettimanale, Scuola

    with SessionLocal() as db:
        scuola = db.query(Scuola).filter_by(id="sch_1").first()
        assert oh.settimana_di_riferimento(db, scuola, oggi=date(2026, 3, 11)) == date(2026, 3, 9)
        db.add(OrarioSettimanale(scuola_id="sch_1", settimana_inizio=date(2026, 4, 6), stato="BOZZA"))
        db.add(OrarioSettimanale(scuola_id="sch_1", settimana_inizio=date(2026, 4, 13), stato="APPROVATO"))
        db.commit()
        # the week after the last approved one
        assert oh.settimana_di_riferimento(db, scuola) == date(2026, 4, 20)
