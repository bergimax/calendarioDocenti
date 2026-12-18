"""
"Ore docenti": per docente, how the monte ore is going.

Everything is derived from data the app already keeps (monte ore, the lessons
of the weekly schedules, the saved availability, the calendar); the only thing
stored is the target of the moment, written when a week is approved
(DocenteOreSettimana), because the residual of past weeks cannot be rebuilt.

Vocabulary: *residuo* = ore_totali - ore_erogate; *necessarie/sett* = residuo
divided by the useful weeks left (those with at least one open day);
*capacità/sett* = hours the docente marked available in the latest saved week.
"""
from collections import defaultdict
from datetime import date, timedelta
from typing import Any, Dict, List, Optional, Tuple

from sqlalchemy.orm import Session

from app.domain.solver import TARGET_TOLERANCE_HOURS
from app.models import (
    Assegnazione, CalendarioAnnuale, Classe, DisponibilitaSettimanale, Docente, DocenteOreSettimana,
    MonteOreAnnuale, OrarioSettimanale, Scuola, SlotLezione,
)
from app.services.tipo_lezione import gruppi_coppia, tipo_materie

DEFAULT_CAPACITY = 30  # the default grid: 6 hours a day, 5 days
RECENT_WEEKS = 3       # the pace is the average of the last approved weeks

IN_LINEA = "IN_LINEA"
IN_RITARDO = "IN_RITARDO"
IN_ANTICIPO = "IN_ANTICIPO"
NON_RAGGIUNGIBILE = "NON_RAGGIUNGIBILE"
COMPLETATO = "COMPLETATO"
STATI_PROBLEMA = (NON_RAGGIUNGIBILE, IN_RITARDO, IN_ANTICIPO)


def _mondays(start: date, end: date) -> List[date]:
    current = start + timedelta(days=(7 - start.weekday()) % 7)
    out = []
    while current <= end:
        out.append(current)
        current += timedelta(days=7)
    return out


def settimane_utili(db: Session, scuola: Scuola, da: date) -> int:
    """Weeks from `da` (a Monday) to the end of the year with at least one open weekday.
    A day is closed when the calendar marks it as flag_chiusura for the whole school."""
    chiusi = {
        c.data for c in db.query(CalendarioAnnuale).filter(
            CalendarioAnnuale.scuola_id == scuola.id, CalendarioAnnuale.flag_chiusura.is_(True),
            CalendarioAnnuale.gruppo.is_(None), CalendarioAnnuale.data >= da,
        ).all()
    }
    n = 0
    for monday in _mondays(da, scuola.data_fine_anno):
        if any((monday + timedelta(days=i)) not in chiusi for i in range(5)):
            n += 1
    return n


def residuo_per_docente(db: Session, scuola_id: str) -> Dict[str, int]:
    """Residual hours of each docente. A joint (in coppia) group shares one monte ore, so it
    counts once, not once per classe (same rule as ScheduleService.scale_monte_ore)."""
    coppia, _ = tipo_materie(db, scuola_id)
    righe = db.query(MonteOreAnnuale).filter_by(scuola_id=scuola_id).all()
    per_docente: Dict[str, List[MonteOreAnnuale]] = defaultdict(list)
    for r in righe:
        per_docente[r.docente_id].append(r)
    out: Dict[str, int] = {}
    for docente_id, rows in per_docente.items():
        totale = 0
        gruppi = gruppi_coppia(db, scuola_id, docente_id)
        in_gruppo = {c for g in gruppi for c in g}
        for r in rows:
            res = max(0, (r.ore_totali or 0) - (r.ore_erogate or 0))
            if r.materia_id == coppia and r.classe_id in in_gruppo:
                continue  # counted below, once per group
            totale += res
        for g in gruppi:
            del_gruppo = [
                max(0, (r.ore_totali or 0) - (r.ore_erogate or 0))
                for r in rows if r.materia_id == coppia and r.classe_id in g
            ]
            if del_gruppo:
                totale += max(del_gruppo)
        out[docente_id] = totale
    return out


def ore_per_docente(db: Session, orario_id: str) -> Dict[str, int]:
    """Hours a docente holds in a week: distinct (day, hour), because a joint lesson in several
    classi is one hour of the docente."""
    ore: Dict[str, set] = defaultdict(set)
    for s in db.query(SlotLezione).filter(SlotLezione.orario_settimanale_id == orario_id).all():
        ore[s.docente_id].add((s.giorno, s.ora_inizio))
    return {d: len(v) for d, v in ore.items()}


def capacita_settimanale(giorni_fasce: Optional[Dict[str, Any]]) -> int:
    """Hours marked available in a weekly availability grid."""
    if not giorni_fasce:
        return DEFAULT_CAPACITY
    return sum(1 for fasce in giorni_fasce.values() for f in fasce if f.get("disponibile"))


def classifica(
    residuo: int, utili: int, capacita: float, ritmo: Optional[float],
) -> Tuple[str, Optional[float], Optional[str]]:
    """(stato, ore necessarie a settimana, messaggio) for one docente."""
    if residuo <= 0:
        return COMPLETATO, 0.0, "Monte ore completato."
    if utili <= 0:
        return NON_RAGGIUNGIBILE, None, f"Restano {residuo}h ma non ci sono più settimane utili."
    necessarie = residuo / utili
    if necessarie > capacita + 1e-9:
        manca_sett = necessarie - capacita
        manca_tot = residuo - capacita * utili
        return NON_RAGGIUNGIBILE, necessarie, (
            f"Servono {necessarie:.1f}h a settimana, la disponibilità ne dà {capacita:g}: "
            f"mancano {manca_sett:.1f}h a settimana, circa {manca_tot:.0f}h in tutto."
        )
    if ritmo is None:
        return IN_LINEA, necessarie, "Nessuna settimana approvata: ritmo non ancora misurabile."
    if ritmo < necessarie - TARGET_TOLERANCE_HOURS:
        return IN_RITARDO, necessarie, (
            f"Ritmo recente {ritmo:.1f}h a settimana, ne servono {necessarie:.1f}h."
        )
    if ritmo > necessarie + TARGET_TOLERANCE_HOURS:
        return IN_ANTICIPO, necessarie, (
            f"Ritmo recente {ritmo:.1f}h a settimana, ne bastano {necessarie:.1f}h."
        )
    return IN_LINEA, necessarie, None


def _oggi() -> date:
    return date.today()  # a function so tests can fix the day


def settimana_di_riferimento(db: Session, scuola: Scuola, oggi: Optional[date] = None) -> Optional[date]:
    """The week where the work continues: the one after the last approved week; with none
    approved yet, the first week that has a schedule, else this week (kept inside the year).
    Weeks before it are not counted as "useful": they were never part of the managed period."""
    orari = db.query(OrarioSettimanale).filter_by(scuola_id=scuola.id).all()
    approvate = sorted(o.settimana_inizio for o in orari if o.stato == "APPROVATO")
    if approvate:
        ref = approvate[-1] + timedelta(days=7)
    elif orari:
        ref = min(o.settimana_inizio for o in orari)
    else:
        oggi = oggi or _oggi()
        ref = oggi - timedelta(days=oggi.weekday())
        ref = min(max(ref, scuola.data_inizio_anno), scuola.data_fine_anno)
        ref = ref + timedelta(days=(7 - ref.weekday()) % 7)
    return ref if ref <= scuola.data_fine_anno else None


def riepilogo(db: Session, scuola_id: str) -> Dict[str, Any]:
    scuola = db.query(Scuola).filter_by(id=scuola_id).first()
    if not scuola:
        return {"settimana_riferimento": None, "settimane_utili": 0, "docenti": []}
    ref = settimana_di_riferimento(db, scuola)
    utili = settimane_utili(db, scuola, ref) if ref else 0

    residui = residuo_per_docente(db, scuola_id)
    docenti = db.query(Docente).filter_by(scuola_id=scuola_id, active=True).order_by(Docente.nome).all()

    orari = db.query(OrarioSettimanale).filter_by(scuola_id=scuola_id).order_by(
        OrarioSettimanale.settimana_inizio,
    ).all()
    ore_sett = {o.id: ore_per_docente(db, o.id) for o in orari}
    storico = {
        (r.docente_id, r.settimana_inizio): r
        for r in db.query(DocenteOreSettimana).filter_by(scuola_id=scuola_id).all()
    }

    ultima_disp: Dict[str, DisponibilitaSettimanale] = {}
    for d in db.query(DisponibilitaSettimanale).filter_by(scuola_id=scuola_id).order_by(
        DisponibilitaSettimanale.settimana_inizio,
    ).all():
        ultima_disp[d.docente_id] = d  # ascending: the last one wins

    asg_rows = db.query(Assegnazione).filter_by(scuola_id=scuola_id).all()
    monte = {(m.docente_id, m.classe_id, m.materia_id): m for m in db.query(MonteOreAnnuale).filter_by(
        scuola_id=scuola_id).all()}
    classi = {c.id: c.nome for c in db.query(Classe).filter_by(scuola_id=scuola_id).all()}
    coppia, _ = tipo_materie(db, scuola_id)

    out = []
    for doc in docenti:
        serie = []
        for o in orari:
            ore = ore_sett[o.id].get(doc.id, 0)
            h = storico.get((doc.id, o.settimana_inizio))
            serie.append({
                "settimana": o.settimana_inizio.isoformat(), "stato": o.stato, "ore": ore,
                "target": round(h.ore_target, 1) if h and h.ore_target is not None else None,
            })
        approvate = [s["ore"] for s in serie if s["stato"] == "APPROVATO"]
        recenti = approvate[-RECENT_WEEKS:]
        ritmo = sum(recenti) / len(recenti) if recenti else None

        disp = ultima_disp.get(doc.id)
        capacita = capacita_settimanale(disp.giorni_fasce if disp else None)
        residuo = residui.get(doc.id, 0)
        stato, necessarie, messaggio = classifica(residuo, utili, capacita, ritmo)

        dettaglio = []
        for a in asg_rows:
            if a.docente_id != doc.id:
                continue
            m = monte.get((a.docente_id, a.classe_id, a.materia_id))
            dettaglio.append({
                "classe": classi.get(a.classe_id, ""),
                "tipo": "In coppia" if a.materia_id == coppia else "Singola",
                "ore_totali": m.ore_totali if m else 0,
                "ore_erogate": m.ore_erogate if m else 0,
                "residuo": max(0, (m.ore_totali - m.ore_erogate)) if m else 0,
            })
        dettaglio.sort(key=lambda d: (d["classe"], d["tipo"]))

        out.append({
            "docente_id": doc.id, "nome": doc.nome, "tipo": doc.tipo,
            "ore_erogate": sum(approvate), "residuo": residuo,
            "necessarie_settimana": round(necessarie, 1) if necessarie is not None else None,
            "capacita_settimana": capacita, "ritmo_recente": round(ritmo, 1) if ritmo is not None else None,
            "stato": stato, "messaggio": messaggio, "serie": serie, "assegnazioni": dettaglio,
        })

    ordine = {s: i for i, s in enumerate((NON_RAGGIUNGIBILE, IN_RITARDO, IN_ANTICIPO, IN_LINEA, COMPLETATO))}
    out.sort(key=lambda d: (ordine[d["stato"]], d["nome"]))
    return {
        "settimana_riferimento": ref.isoformat() if ref else None,
        "settimane_utili": utili,
        "n_problemi": sum(1 for d in out if d["stato"] in STATI_PROBLEMA),
        "docenti": out,
    }


def registra_settimana(
    db: Session, scuola_id: str, orario: OrarioSettimanale, residuo_prima: Dict[str, int],
) -> None:
    """Called by approve_schedule after the hours were scaled: store, per docente, the hours
    held this week, the target of the moment and the residual left. Caller commits."""
    scuola = db.query(Scuola).filter_by(id=scuola_id).first()
    utili = settimane_utili(db, scuola, orario.settimana_inizio) if scuola else 0
    residuo_dopo = residuo_per_docente(db, scuola_id)
    ore = ore_per_docente(db, orario.id)
    db.query(DocenteOreSettimana).filter_by(
        scuola_id=scuola_id, settimana_inizio=orario.settimana_inizio,
    ).delete(synchronize_session=False)
    for docente_id in set(residuo_prima) | set(ore):
        prima = residuo_prima.get(docente_id, 0)
        db.add(DocenteOreSettimana(
            scuola_id=scuola_id, docente_id=docente_id, settimana_inizio=orario.settimana_inizio,
            ore_fatte=ore.get(docente_id, 0),
            ore_target=(prima / utili) if utili > 0 and prima > 0 else None,
            residuo_dopo=residuo_dopo.get(docente_id, 0),
        ))
