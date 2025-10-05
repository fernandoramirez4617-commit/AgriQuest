
# NASA AgriQuest — Juego educativo (FastAPI + Vanilla JS + Leaflet)

**Objetivo:** Aprender prácticas agrícolas sostenibles usando datos reales de **NASA POWER** (clima) y **GIBS** (mapas satelitales).  
Simula decisiones de **irrigación**, **fertilización** y **pastoreo** y observa su impacto en el estado del cultivo.

## Requisitos
- Python 3.10+
- Conexión a Internet (para consultar NASA POWER y mosaicos GIBS)

## Cómo ejecutar
### Backend
```bash
cd backend
python -m venv .venv
# Windows
.\.venv\Scripts\activate
# macOS/Linux
# source .venv/bin/activate
pip install -r requirements.txt
uvicorn main:app --host 0.0.0.0 --port 8000 --reload
```
- Salud: http://localhost:8000/api/health
- Docs:  http://localhost:8000/docs

### Frontend (estático)
```bash
cd frontend
python -m http.server 5173

cmd /c "npx vite --port 5173 --host 127.0.0.1"
Need to install the following packages:
vite@7.1.9
Ok to proceed? (y) y


  VITE v7.1.9  ready in 519 ms

  ➜  Local:   http://127.0.0.1:5173/
  ➜  press h + enter to show help
```
Luego abre **http://localhost:5173**

## Mecánica del juego
1. Selecciona ubicación en el mapa (arrastrando pin) y define cultivo + área.
2. Inicia partida: el backend descarga el clima reciente de **NASA POWER** y calcula **ETo** (Hargreaves).
3. Cada día decide una acción:
   - **Irrigar (L):** aumenta mm de agua en suelo (1 mm = 1 L/m²).
   - **Fertilizar (kg N/ha):** incrementa N disponible (se consume diariamente).
   - **Pastoreo (anim/ha):** aporta nutrientes pero puede bajar salud si hay sobrepastoreo.
   - **Descanso:** sin cambios directos.
4. El modelo actualiza **balance hídrico** (lluvia vs ETo*kc), **N** y **salud del cultivo** (0–100).

## Datos y limitaciones
- **POWER** (~0.5°): útil para clima regional, no mide microclima de parcela.
- **ETo Hargreaves:** aproximación. Con más variables, usar FAO Penman-Monteith.
- **GIBS**: capas visuales (VIIRS); su interpretación depende de resolución y fase fenológica.

## Estructura
```
backend/
  main.py
  requirements.txt
  run.bat / run.sh
frontend/
  index.html
  styles.css
  app.js
README.md
```
