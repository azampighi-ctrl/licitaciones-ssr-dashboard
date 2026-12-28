#!/usr/bin/env python3
"""Mantiene una base SQLite con TODAS las licitaciones activas de Mercado Público.

Pide el listado de activas (1 petición), actualiza la base y deja marcadas las que dejaron de
estar activas. No pide fichas ni toca data/: es independiente del barrido y del dashboard.

Uso: MP_TICKET=xxx python3 scripts/base_activas.py --db licitaciones.db [--archivo listado.json]
(--archivo usa un listado local en lugar de llamar a la API; sirve para pruebas)
"""
import argparse, json, os, sqlite3, sys, urllib.parse, urllib.request
from datetime import datetime
from zoneinfo import ZoneInfo

API = "https://api.mercadopublico.cl/servicios/v1/publico/licitaciones.json"
ESTADOS = {5: "Publicada", 6: "Cerrada", 7: "Desierta", 8: "Adjudicada", 18: "Revocada", 19: "Suspendida"}

ESQUEMA = """
CREATE TABLE IF NOT EXISTS licitaciones (
  codigo       TEXT PRIMARY KEY,   -- CodigoExterno, ej. 2490-113-LR26
  nombre       TEXT,
  estado_cod   INTEGER,
  estado       TEXT,
  fecha_cierre TEXT,               -- tal como la entrega la API
  primera_vez  TEXT NOT NULL,      -- fecha (Chile) en que apareció como activa
  ultima_vez   TEXT NOT NULL,      -- última fecha (Chile) en que seguía activa
  activa       INTEGER NOT NULL    -- 1 si estaba en el último listado de activas
);
CREATE INDEX IF NOT EXISTS ix_lic_activa ON licitaciones(activa);
CREATE INDEX IF NOT EXISTS ix_lic_primera ON licitaciones(primera_vez);
-- Para otras tareas: aquí se guardan las fichas que se pidan a la API (una fila por licitación).
CREATE TABLE IF NOT EXISTS fichas (
  codigo TEXT PRIMARY KEY REFERENCES licitaciones(codigo),
  obtenida TEXT NOT NULL,
  organismo TEXT, unidad TEXT, region TEXT, comuna TEXT,
  tipo TEXT, monto_estimado REAL, fecha_publicacion TEXT, descripcion TEXT,
  json TEXT NOT NULL               -- ficha completa tal como la entrega la API
);
CREATE TABLE IF NOT EXISTS corridas (
  fecha TEXT PRIMARY KEY, activas INTEGER, nuevas INTEGER, dejaron_de_estar_activas INTEGER, reaparecidas INTEGER
);
"""

def campo(o, *ks):
    for k in ks:
        if o.get(k) not in (None, ""):
            return o[k]

def listado(args):
    if args.archivo:
        return json.load(open(args.archivo, encoding="utf-8"))
    ticket = os.environ.get("MP_TICKET", "")
    if not ticket:
        sys.exit("Falta MP_TICKET")
    q = urllib.parse.urlencode({"estado": "activas", "ticket": ticket})
    req = urllib.request.Request(f"{API}?{q}", headers={"Accept": "application/json"})
    for intento in range(1, 5):
        try:
            with urllib.request.urlopen(req, timeout=120) as r:
                j = json.loads(r.read().decode("utf-8"))
            if not j.get("Codigo"):
                return j
            err = j.get("Mensaje")
        except Exception as e:
            err = str(e)
        if intento == 4:
            sys.exit(f"La API no entregó el listado: {err}")
        import time; time.sleep(5 * intento)

def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--db", required=True)
    ap.add_argument("--archivo")
    args = ap.parse_args()
    lista = listado(args).get("Listado") or []
    if len(lista) < 500:  # una respuesta anormalmente corta no debe marcar todo como «ya no activa»
        sys.exit(f"Listado sospechosamente corto ({len(lista)}): no se actualiza la base")
    hoy = datetime.now(ZoneInfo("America/Santiago")).strftime("%Y-%m-%d")
    db = sqlite3.connect(args.db)
    db.executescript(ESQUEMA)
    existentes = {c: a for c, a in db.execute("SELECT codigo, activa FROM licitaciones")}
    vistas, nuevas, reaparecidas = set(), 0, 0
    for l in lista:
        cod = campo(l, "CodigoExterno")
        if not cod:
            continue
        vistas.add(cod)
        est = campo(l, "CodigoEstado")
        fila = (campo(l, "Nombre"), est, ESTADOS.get(est, str(est) if est is not None else None), campo(l, "FechaCierre"))
        if cod in existentes:
            reaparecidas += 1 if existentes[cod] == 0 else 0
            db.execute("UPDATE licitaciones SET nombre=?, estado_cod=?, estado=?, fecha_cierre=?, ultima_vez=?, activa=1 WHERE codigo=?",
                       (*fila, hoy, cod))
        else:
            nuevas += 1
            db.execute("INSERT INTO licitaciones VALUES (?,?,?,?,?,?,?,1)", (cod, *fila, hoy, hoy))
    salieron = [c for c, a in existentes.items() if a == 1 and c not in vistas]
    db.executemany("UPDATE licitaciones SET activa=0 WHERE codigo=?", [(c,) for c in salieron])
    db.execute("INSERT OR REPLACE INTO corridas VALUES (?,?,?,?,?)", (hoy, len(vistas), nuevas, len(salieron), reaparecidas))
    db.commit()
    total = db.execute("SELECT COUNT(*) FROM licitaciones").fetchone()[0]
    db.execute("VACUUM")
    db.close()
    print(f"{hoy}: {len(vistas)} activas · {nuevas} nuevas · {len(salieron)} dejaron de estar activas · "
          f"{reaparecidas} reaparecidas · {total} licitaciones en la base")

if __name__ == "__main__":
    main()
