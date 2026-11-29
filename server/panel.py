"""Panel web de control y endpoints de configuracion."""
from pathlib import Path

from fastapi import APIRouter, Body, Depends, HTTPException
from fastapi.responses import HTMLResponse, Response

from auth import verify_token
from state import state

router = APIRouter()
PANEL_HTML = Path(__file__).resolve().parent / "static" / "panel.html"


@router.get("/panel", response_class=HTMLResponse)
def panel():
    # La pagina no contiene secretos: el token se escribe en el navegador
    return PANEL_HTML.read_text(encoding="utf-8")


@router.get("/state", dependencies=[Depends(verify_token)])
def get_state():
    return state.snapshot()


@router.get("/last-image", dependencies=[Depends(verify_token)])
def last_image():
    data = state.get_image()
    if not data:
        raise HTTPException(status_code=404, detail="Aun no hay fotos")
    return Response(content=data, media_type="image/jpeg", headers={"Cache-Control": "no-store"})


@router.get("/config", dependencies=[Depends(verify_token)])
def poll_config():
    return state.poll_for_glasses()


@router.post("/config", dependencies=[Depends(verify_token)])
def set_config(changes: dict = Body(...)):
    try:
        return state.update_config(changes)
    except (ValueError, TypeError) as error:
        raise HTTPException(status_code=400, detail=str(error))
