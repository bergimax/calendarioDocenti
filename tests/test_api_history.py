"""Change log + temporary snapshots of a weekly schedule (go back until approval)."""


def _generate(client, week):
    r = client.post("/api/schedule/generate", json={"week_start": week}).json()
    assert r["status"] == "generated", r
    return r


def _cells(client, week):
    slots = client.get(f"/api/schedule/{week}").json()["slots"]
    return sorted((s["classe_id"], s["giorno"], s["ora_inizio"], s["docente_id"], s["materia_id"]) for s in slots)


def _history(client, week):
    r = client.get(f"/api/schedule/{week}/history")
    assert r.status_code == 200, r.text
    return r.json()


def test_history_of_week_without_schedule_is_404(client, school_setup):
    assert client.get(f"/api/schedule/{school_setup['week_start']}/history").status_code == 404


def test_first_generation_is_logged_without_snapshot(client, school_setup):
    week = school_setup["week_start"]
    _generate(client, week)
    h = _history(client, week)
    assert [e["azione"] for e in h["log"]] == ["GENERATE"]
    assert h["snapshots"] == []


def test_regeneration_snapshots_the_previous_draft_and_can_be_restored(client, school_setup):
    week = school_setup["week_start"]
    _generate(client, week)
    first = _cells(client, week)

    _generate(client, week)  # replaces the draft
    h = _history(client, week)
    assert [e["azione"] for e in h["log"]] == ["GENERATE", "GENERATE"]
    assert len(h["snapshots"]) == 1
    snap = h["snapshots"][0]
    assert snap["n_slots"] == len(first)
    assert h["log"][0]["snapshot_id"] == snap["id"]  # the newest entry names the snapshot that undoes it

    # make the draft differ, then go back to the first one
    client.post(f"/api/schedule/{week}/conflicts/reject", json={
        "classe_id": first[0][0], "giorno": first[0][1], "ora_inizio": first[0][2],
    })
    assert _cells(client, week) != first

    r = client.post(f"/api/schedule/{week}/snapshots/{snap['id']}/restore")
    assert r.status_code == 200 and r.json()["status"] == "restored"
    assert _cells(client, week) == first


def test_restore_is_itself_logged_and_undoable(client, school_setup):
    week = school_setup["week_start"]
    _generate(client, week)
    first = _cells(client, week)
    _generate(client, week)
    second = _cells(client, week)
    snap = _history(client, week)["snapshots"][0]

    client.post(f"/api/schedule/{week}/snapshots/{snap['id']}/restore")
    h = _history(client, week)
    assert h["log"][0]["azione"] == "RESTORE_SNAPSHOT"
    undo = next(s for s in h["snapshots"] if s["id"] == h["log"][0]["snapshot_id"])

    client.post(f"/api/schedule/{week}/snapshots/{undo['id']}/restore")
    assert _cells(client, week) == second
    assert first is not None


def test_modify_slot_is_logged_with_snapshot(client, school_setup):
    week = school_setup["week_start"]
    _generate(client, week)
    slot = client.get(f"/api/schedule/{week}").json()["slots"][0]
    r = client.post(f"/api/schedule/{week}/modify-slot", json={
        "slot_id": slot["slot_id"], "changes": {"docente_id": slot["docente_id"]},
    })
    assert r.json()["status"] == "modified"
    h = _history(client, week)
    assert h["log"][0]["azione"] == "MODIFY_SLOT"
    assert h["log"][0]["snapshot_id"] == h["snapshots"][0]["id"]


def test_failed_change_leaves_no_snapshot(client, school_setup):
    week = school_setup["week_start"]
    _generate(client, week)
    r = client.post(f"/api/schedule/{week}/modify-slot", json={"slot_id": "nope", "changes": {"giorno": "MARTEDI"}})
    assert r.json()["status"] == "error"
    h = _history(client, week)
    assert h["snapshots"] == []
    assert [e["azione"] for e in h["log"]] == ["GENERATE"]


def test_approval_deletes_snapshots_but_keeps_the_log(client, school_setup):
    week = school_setup["week_start"]
    _generate(client, week)
    _generate(client, week)
    snap = _history(client, week)["snapshots"][0]

    assert client.post(f"/api/schedule/{week}/approve").json()["status"] == "approved"
    h = _history(client, week)
    assert h["snapshots"] == []
    assert h["log"][0]["azione"] == "SCHEDULE_APPROVED"
    assert h["log"][0]["dettagli"]["snapshot_eliminati"] == 1
    assert len(h["log"]) == 3

    r = client.post(f"/api/schedule/{week}/snapshots/{snap['id']}/restore")
    assert r.status_code == 200 and r.json()["status"] == "error"  # locked


def test_restore_unknown_snapshot_is_404(client, school_setup):
    week = school_setup["week_start"]
    _generate(client, week)
    assert client.post(f"/api/schedule/{week}/snapshots/nope/restore").status_code == 404


def test_log_records_who_made_each_change(client, school_setup):
    week = school_setup["week_start"]
    _generate(client, week)
    _generate(client, week)
    client.post(f"/api/schedule/{week}/approve")
    log = _history(client, week)["log"]
    assert [e["azione"] for e in log] == ["SCHEDULE_APPROVED", "GENERATE", "GENERATE"]
    # the `client` fixture logs in as Admin(id="admin_test"), which has no DB row: id only
    assert {e["admin_id"] for e in log} == {"admin_test"}


def test_log_shows_the_admin_email_when_the_admin_exists(client, school_setup):
    from app.database import SessionLocal
    from app.main import app
    from app.models import Admin
    from app.security import get_current_admin

    db = SessionLocal()
    db.add(Admin(id="adm_1", scuola_id="sch_1", email="chi@example.com", password_hash="x"))
    db.commit()
    db.close()
    app.dependency_overrides[get_current_admin] = lambda: Admin(id="adm_1", email="chi@example.com")

    week = school_setup["week_start"]
    _generate(client, week)
    entry = _history(client, week)["log"][0]
    assert entry["admin_id"] == "adm_1" and entry["admin"] == "chi@example.com"
