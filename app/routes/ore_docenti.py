from fastapi import APIRouter, Depends
from sqlalchemy.orm import Session
from typing import Any, Dict

from app.database import get_db
from app.security import get_current_admin
from app.services import ore_docenti

router = APIRouter(dependencies=[Depends(get_current_admin)])


@router.get("/docenti/ore")
def get_ore_docenti(db: Session = Depends(get_db)) -> Dict[str, Any]:
    """How each docente's monte ore is going: residual, weekly series, needed pace, status.
    Read-only: any logged-in user (also SEGRETERIA) may read it."""
    return ore_docenti.riepilogo(db, "sch_1")
