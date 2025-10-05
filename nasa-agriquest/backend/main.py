from fastapi import FastAPI, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel
from typing import Dict, Any, Optional, List
import datetime as dt
import sqlite3, os, json, math, secrets
import requests

DB_PATH = os.getenv("DB_PATH", "agriquest.db")

app = FastAPI(
    title="NASA AgriQuest API",
    description="Juego educativo sobre agricultura sostenible con datos de NASA POWER + GIBS",
    version="1.0.0",
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

# ---------- DB ----------
def get_conn():
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row
    return conn

def init_db():
    conn = get_conn()
    with conn:
        conn.executescript(
            """
            CREATE TABLE IF NOT EXISTS sessions(
                id TEXT PRIMARY KEY,
                created TEXT NOT NULL,
                state_json TEXT NOT NULL
            );
            """
        )
    conn.close()

@app.on_event("startup")
def startup():
    init_db()

# ---------- DATA + MODELS ----------
CROPS = {
    "maiz": {"kc": 1.15, "n_need_kg_ha": 160},
    "trigo": {"kc": 1.05, "n_need_kg_ha": 120},
    "soya": {"kc": 0.9,  "n_need_kg_ha": 40},
    "hortalizas": {"kc": 1.05, "n_need_kg_ha": 140},
    "alfalfa": {"kc": 0.95, "n_need_kg_ha": 60},
}

ACTIONS = ["irrigate","fertilize","graze","rest"]

class InitGameIn(BaseModel):
    lat: float
    lon: float
    area_m2: float = 1000.0
    crop: str = "maiz"

class StepIn(BaseModel):
    session_id: str
    action: str
    amount: Optional[float] = None  # irrigate: litros; fertilize: kgN/ha; graze: animales/ha

# ---------- NASA POWER ----------
def nasa_power_daily(lat: float, lon: float, start: str, end: str) -> Dict[str, Any]:
    """
    Daily POWER API con community=AG (obligatorio para agricultura).
    """
    params = ",".join(["T2M_MAX","T2M_MIN","PRECTOTCORR","RH2M","ALLSKY_SFC_SW_DWN"])
    url = (
        "https://power.larc.nasa.gov/api/temporal/daily/point"
        f"?parameters={params}"
        f"&community=AG"
        f"&latitude={lat}"
        f"&longitude={lon}"
        f"&start={start}"
        f"&end={end}"
        f"&format=JSON"
    )
    r = requests.get(url, timeout=25)
    if r.status_code != 200:
        raise HTTPException(status_code=502, detail=f"NASA POWER error: {r.text[:160]}")
    return r.json()

def eto_hargreaves(tmin: float, tmax: float, lat: float, day_of_year: int) -> float:
    tmean = (tmax + tmin)/2.0
    Gsc = 0.0820
    phi = math.radians(lat)
    dr = 1 + 0.033 * math.cos(2 * math.pi / 365 * day_of_year)
    delta = 0.409 * math.sin(2 * math.pi / 365 * day_of_year - 1.39)
    omega_s = math.acos(-math.tan(phi) * math.tan(delta))
    Ra = (24 * 60 / math.pi) * Gsc * dr * (omega_s * math.sin(phi) * math.sin(delta) + math.cos(phi) * math.cos(delta) * math.sin(omega_s))
    Ra_mm = Ra / 2.45
    eto = 0.0023 * (tmean + 17.8) * math.sqrt(max(tmax - tmin, 0)) * Ra_mm
    return max(0.0, eto)

def fallback_climate(lat: float, lon: float, days: int = 10) -> List[Dict[str, Any]]:
    """
    Serie climática sintética si NASA falla o no hay días válidos (evita que el juego se frene).
    """
    today = dt.date.today()
    out: List[Dict[str, Any]] = []
    for d in range(days):
        date = today - dt.timedelta(days=days - d)
        tmax = 27 + 4*math.sin(d/3.0)
        tmin = 15 + 3*math.sin(d/4.0)
        rain = max(0.0, 8*math.sin(d/2.5)) if d % 3 == 0 else 0.0
        eto = round(eto_hargreaves(tmin, tmax, lat, date.timetuple().tm_yday), 2)
        out.append({
            "date": str(date),
            "tmax": round(tmax,2),
            "tmin": round(tmin,2),
            "rain_mm": round(rain,2),
            "eto_mm": eto
        })
    return out

# ---------- GAME STATE ----------
def new_session(lat: float, lon: float, area_m2: float, crop: str) -> Dict[str, Any]:
    today = dt.date.today()
    start = (today - dt.timedelta(days=10)).strftime("%Y%m%d")
    end = today.strftime("%Y%m%d")

    # Intenta con POWER; si falla o queda vacío tras filtrar, usa fallback
    climate: List[Dict[str, Any]] = []
    try:
        data = nasa_power_daily(lat, lon, start, end)
        p = data.get("properties", {}).get("parameter", {})
        tmax_d = p.get("T2M_MAX", {}); tmin_d = p.get("T2M_MIN", {})
        pr_d = p.get("PRECTOTCORR", {})
        if not tmax_d or not tmin_d:
            raise ValueError("Datos climáticos insuficientes")

        for k in sorted(tmax_d.keys()):
            d = dt.datetime.strptime(k, "%Y%m%d").date()
            tmax = float(tmax_d[k]); tmin = float(tmin_d[k]); pr = float(pr_d.get(k, 0.0))
            # filtra -999 (faltantes)
            if tmax <= -900 or tmin <= -900 or pr <= -900:
                continue
            eto = eto_hargreaves(tmin, tmax, lat, d.timetuple().tm_yday)
            climate.append({
                "date": str(d),
                "tmax": tmax,
                "tmin": tmin,
                "rain_mm": pr,
                "eto_mm": round(eto, 2)
            })

        if not climate:
            raise ValueError("Sin días válidos tras filtrar -999")
    except Exception:
        climate = fallback_climate(lat, lon, days=10)

    # Arranca cerca del presente (evita días muy viejos)
    start_idx = max(0, len(climate) - 3)

    kc = CROPS.get(crop, CROPS["maiz"])["kc"]
    session_id = secrets.token_hex(8)
    state = {
        "id": session_id,
        "created": dt.datetime.utcnow().isoformat()+"Z",
        "lat": lat, "lon": lon, "area_m2": area_m2, "crop": crop,
        "kc": kc,
        "day_index": start_idx,
        "soil_mm": 40.0,
        "n_kg_ha": 0.0,
        "biomass_idx": 50.0,
        "climate": climate,
        "history": []
    }
    conn = get_conn()
    with conn:
        conn.execute(
            "INSERT INTO sessions(id, created, state_json) VALUES(?,?,?)",
            (session_id, state["created"], json.dumps(state))
        )
    conn.close()
    return state

def load_state(session_id: str) -> Dict[str, Any]:
    conn = get_conn()
    cur = conn.execute("SELECT state_json FROM sessions WHERE id = ?", (session_id,))
    row = cur.fetchone()
    conn.close()
    if not row:
        raise HTTPException(status_code=404, detail="Sesión no encontrada")
    return json.loads(row["state_json"])

def save_state(state: Dict[str, Any]):
    conn = get_conn()
    with conn:
        conn.execute("UPDATE sessions SET state_json = ? WHERE id = ?", (json.dumps(state), state["id"]))
    conn.close()

def step(state: Dict[str, Any], action: str, amount: Optional[float]) -> Dict[str, Any]:
    if action not in ACTIONS:
        raise HTTPException(status_code=400, detail="Acción inválida")

    i = state["day_index"]
    climate = state["climate"][i]
    eto = climate["eto_mm"] * state["kc"]   # demanda del cultivo
    rain = climate["rain_mm"]
    msg = []

    # acciones
    if action == "irrigate":
        liters = float(amount or 0)
        mm = liters / max(state["area_m2"], 1.0)
        state["soil_mm"] += mm
        msg.append(f"Aplicaste {liters:.0f} L (~{mm:.1f} mm).")
    elif action == "fertilize":
        n = float(amount or 0)
        state["n_kg_ha"] += n
        msg.append(f"Agregaste {n:.1f} kgN/ha.")
    elif action == "graze":
        density = float(amount or 0)
        state["n_kg_ha"] += 5 * min(density, 3)
        penalty = max(0, density-2) * 2
        state["biomass_idx"] -= penalty
        msg.append(f"Pastoreo {density:.1f} u/ha. Nutrientes +, sobrepastoreo -{penalty:.1f} salud.")
    else:
        msg.append("Descanso del sistema (observación).")

    # balance hídrico
    delta = rain - eto
    state["soil_mm"] = max(0.0, min(80.0, state["soil_mm"] + delta))

    # respuesta de biomasa (simple)
    target_soil = 30.0
    water_stress = abs(state["soil_mm"] - target_soil) / target_soil
    n_need = CROPS.get(state["crop"], CROPS["maiz"])["n_need_kg_ha"]
    n_ratio = min(state["n_kg_ha"]/max(n_need,1), 1.0)
    gain = max(0.0, 2.0 * (1.0 - water_stress)) + 1.5 * n_ratio
    loss = 2.5 * max(0.0, water_stress - 0.5)
    state["biomass_idx"] = max(0.0, min(100.0, state["biomass_idx"] + gain - loss))

    # consumo de N
    state["n_kg_ha"] = max(0.0, state["n_kg_ha"] - 5.0)

    # historial
    state["history"].append({
        "date": climate["date"],
        "action": action, "amount": amount,
        "eto_mm": round(eto,2), "rain_mm": round(rain,2),
        "soil_mm": round(state["soil_mm"],2),
        "biomass_idx": round(state["biomass_idx"],2),
        "n_kg_ha": round(state["n_kg_ha"],2),
        "notes": "; ".join(msg)
    })

    # siguiente día
    if state["day_index"] < len(state["climate"])-1:
        state["day_index"] += 1
    return state

# ---------- API ----------
@app.get("/api/health")
def health():
    return {"status":"ok","time":dt.datetime.utcnow().isoformat()+"Z"}

@app.post("/api/init")
def api_init(payload: InitGameIn):
    st = new_session(payload.lat, payload.lon, payload.area_m2, payload.crop)
    return {"session": st}

@app.post("/api/step")
def api_step(payload: StepIn):
    st = load_state(payload.session_id)
    st = step(st, payload.action, payload.amount)
    save_state(st)
    return {"session": st}

@app.get("/api/state")
def api_state(session_id: str):
    st = load_state(session_id)
    return {"session": st}

@app.get("/api/resources")
def resources():
    return {
        "datasets": [
            {"name":"NASA POWER (Clima diario)","url":"https://power.larc.nasa.gov/","notes":"Temperatura, precipitación, radiación; útil para ETo."},
            {"name":"NASA GIBS (Mapas satelitales)","url":"https://gibs.earthdata.nasa.gov/","notes":"Capas visuales (VIIRS, MODIS, SMAP) para contexto."}
        ],
        "limitations": [
            "Resolución espacial de POWER ~0.5° – útil para clima regional, no microclima.",
            "ETo Hargreaves es una estimación; idealmente usar Penman-Monteith con más variables.",
            "SMAP y NDVI reflejan condiciones de superficie; interpretación requiere escalas y fases fenológicas."
        ]
    }
