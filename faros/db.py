"""Conexión y esquema de AgenticOS (SPEC §3, v3).

Esquema v3 (2-sep): tickets con campos temporales; agent_jobs como entidad
propia (ticket_id nullable, name, status); runs con veredicto; settings,
decisions (bisagras) y schema_version. Las bases v1/v2 desplegadas migran de
forma idempotente en _migrate — con copia de seguridad ANTES de alterar nada.
"""

from __future__ import annotations

import logging
import os
import sqlite3
from datetime import date, datetime
from pathlib import Path

from . import env as _env

log = logging.getLogger("faros.db")

# FAROS_HOME / AGENTICOS_HOME mandan (daemon desechable = casa aparte). Si no,
# %LOCALAPPDATA%: se prefiere FarOS y se CAE a AgenticOS si la nueva no existe.
#
# EL FALLBACK NO ES CORTESIA, ES LO QUE IMPIDE UNA CATASTROFE SILENCIOSA. Una
# instalacion viva tiene su casa en %LOCALAPPDATA%\AgenticOS y su base se llama
# agenticos.db. Si el codigo renombrado busca FarOS/faros.db y no los encuentra,
# NO falla: crea una base nueva y vacia, y el duenyo abre la app y ve un tablero
# sin nada. Los datos siguen intactos al lado y el parece que lo ha perdido todo.
#
# Se descubrio a los diez minutos del rename (#286) porque la sustitucion global
# cambio `agenticos.db` por `faros.db` sin que nadie lo pidiera, y la suite no lo
# vio: los tests usan casas temporales donde el fichero se crea nuevo, asi que el
# unico entorno donde el fallo existe es el unico que los tests no tocan.


def _fichero_db(d: Path) -> Path:
    nueva, vieja = d / "faros.db", d / "agenticos.db"
    if nueva.exists():
        return nueva
    if vieja.exists():
        return vieja  # instalacion anterior al rename: se usa la suya
    return nueva


DATA_DIR = _env.data_dir()
DEFAULT_DB = _fichero_db(DATA_DIR)


def es_la_casa(db_file: str | os.PathLike) -> bool:
    """#1534: ¿esta base es la de la casa de verdad (la de %LOCALAPPDATA% sin FAROS_HOME)? Una copia, una e2e o
    una base de pruebas no lo es, aunque su FAROS_HOME la haga parecer la de por defecto."""
    try:
        return os.path.normcase(Path(db_file).resolve()) == os.path.normcase(
            _fichero_db(_env.casa_por_defecto()).resolve()
        )
    except OSError:
        return False


SCHEMA_VERSION = 22  # v22 (#1547, 10-dic): tickets.autocompleta, la tarea que se repite y se completa sola al acabar su hora, sin verificación (Pepe: los descansos); v21 (#1505, 7-dic): las tareas que se repiten son PLANTILLAS con una ficha por día (ticket_instances y su historial); tickets.tipo (tarea | franja), dias_semana (máscara L-D), serie_desde (el ancla fija de la serie) y serie_hasta (dejar de repetirla); v20 (#1435, 2-dic): ticket_edits, el valor de antes y el de después de cada edición del título, la descripción o el criterio; v19 (#1346, 25-nov): la huella de las tareas con etiquetas en la misma línea se vuelve a tomar con la partición nueva, sin contar como cambio de criterio; v18 (#1346, 23-nov): tickets.piezas_huella, la huella del criterio en piezas al pasar a in_progress (y la de las que ya estaban en curso, al migrar); v17 (#1098, 18-nov): fuera la decisions_fts vieja y sus triggers (temporales de la v16), la vigentes usa los tramos sobre decisions_fts2 tras pasar el set ciego de Prima (70f0dc57); v16 (#1098, 18-nov, Prima): vuelve decisions_fts (title, context) al lado de la nueva, para que la vigentes de FarOS sea la de la 3.3.41 mientras el arreglo se mide a ciegas; v15 (#1098, 18-nov): decisions_fts2 indexa también la respuesta y su motivo; v14 (#1279, 17-nov): library_items.clase admite 'informe' (tabla reconstruida); v13 (#1078, 11-nov): credential_changes (quién cambió qué de una clave, nunca el valor); v12 (#919, 9-nov): decisions.superseded_by/supersede_kind/supersede_reason/marked_by/decidido_por/valid_until; v11 (#866, 4-nov): Biblioteca (library_items, library_links, library_fts), copia previa forzada; v10 (#666, 29-oct): las rechazadas no guardan fecha; v9 (#657, 22-oct): decision_history.surface; v8 (#377, 16-oct): ticket_history.provenance; v7 (#451, 8-oct): runs.verdict admite 'uncertain'; v6 (#460, 7-oct): credentials (Claves); v5 (T1.1, 7-sep): tickets.weekday

# Definición v3 de las dos tablas que se RECONSTRUYEN al migrar desde v2
# (SQLite no permite quitar NOT NULL con ALTER). Se usan tanto en SCHEMA
# (base nueva) como en _rebuild (base vieja).
AGENT_JOBS_V3 = """
CREATE TABLE IF NOT EXISTS agent_jobs (
  id              INTEGER PRIMARY KEY,
  ticket_id       INTEGER UNIQUE REFERENCES tickets(id),
  project_id      INTEGER REFERENCES projects(id),
  name            TEXT NOT NULL DEFAULT '',
  status          TEXT NOT NULL DEFAULT 'active'
                  CHECK (status IN ('active','paused','archived')),
  harness         TEXT NOT NULL DEFAULT 'claude-cli',
  model           TEXT NOT NULL DEFAULT 'haiku',
  prompt          TEXT NOT NULL,
  cwd             TEXT,
  permission_mode TEXT NOT NULL DEFAULT 'dontAsk',
  allowed_tools   TEXT,
  mcp_config      TEXT,
  inherit_mcp     TEXT,
  mcp_servers     TEXT,
  strict_mcp      INTEGER NOT NULL DEFAULT 0,
  add_dirs        TEXT,
  effort          TEXT,
  fallback_model  TEXT,
  system_prompt   TEXT,
  json_schema     TEXT,
  max_budget_usd  REAL,
  billing_mode    TEXT,
  timeout_s       INTEGER NOT NULL DEFAULT 1800,
  schedule        TEXT NOT NULL DEFAULT '{"type":"manual"}',
  schedule_changed_at TEXT,
  verify_level    TEXT NOT NULL DEFAULT 'auto',
  verify_criteria TEXT,
  enabled         INTEGER NOT NULL DEFAULT 1,
  created_at      TEXT NOT NULL,
  updated_at      TEXT
);
"""

RUNS_V3 = """
CREATE TABLE IF NOT EXISTS runs (
  id             INTEGER PRIMARY KEY,
  job_id         INTEGER NOT NULL REFERENCES agent_jobs(id),
  ticket_id      INTEGER REFERENCES tickets(id),
  started_at     TEXT NOT NULL,
  finished_at    TEXT,
  status         TEXT NOT NULL DEFAULT 'running'
                 CHECK (status IN ('running','ok','error','timeout','cancelled')),
  exit_code      INTEGER,
  cost_usd       REAL,
  cost_kind      TEXT,
  session_id     TEXT,
  output_path    TEXT,
  result_summary TEXT,
  verdict        TEXT CHECK (verdict IN ('pass','fail','uncertain') OR verdict IS NULL),
  verdict_reason TEXT,
  verified_at    TEXT
);
"""

# v4 (4-sep, v3.1): workflows con cancelled/archived + archived_at + repo_root
# (el dueño, queja 4ª y §3). Se RECONSTRUYE al migrar (el CHECK de status no se altera con ALTER).
WORKFLOWS_V4 = """
CREATE TABLE IF NOT EXISTS workflows (
  id          INTEGER PRIMARY KEY,
  name        TEXT NOT NULL UNIQUE,
  project_id  INTEGER REFERENCES projects(id),
  kind        TEXT NOT NULL DEFAULT 'construccion',
  spec_path   TEXT,
  plan_path   TEXT,
  repo_root   TEXT,
  phases      TEXT NOT NULL DEFAULT '[]',
  coordinator TEXT NOT NULL,
  status      TEXT NOT NULL DEFAULT 'active'
              CHECK (status IN ('active','paused','closed','cancelled','archived')),
  created_at  TEXT NOT NULL,
  closed_at   TEXT,
  archived_at TEXT
);
"""

# v14 (#1279): la clase «informe» (Documents/Informes). Un CHECK no se cambia con ALTER: se RECONSTRUYE al migrar
# (los ids se copian, así que library_fts y library_links siguen apuntando a la misma fila).
LIBRARY_ITEMS_V14 = """
CREATE TABLE IF NOT EXISTS library_items (
  id INTEGER PRIMARY KEY,
  clase TEXT NOT NULL CHECK (clase IN ('revista','lectura','faro','resultado','documentacion','informe')),
  ruta TEXT NOT NULL UNIQUE,
  titulo TEXT NOT NULL,
  fecha TEXT,
  origen TEXT NOT NULL CHECK (origen IN ('scan','cierre','run','manual','publicar')),
  proyecto TEXT,
  tamano INTEGER,
  mtime REAL,
  estado TEXT NOT NULL DEFAULT 'presente' CHECK (estado IN ('presente','ausente')),
  faltas INTEGER NOT NULL DEFAULT 0,
  ultima_pasada TEXT,
  interactivo INTEGER NOT NULL DEFAULT 0,
  publicado TEXT,
  html_publicado TEXT,
  creado TEXT NOT NULL,
  actualizado TEXT NOT NULL
);
"""

SCHEMA = (
    """
CREATE TABLE IF NOT EXISTS projects (
  id         INTEGER PRIMARY KEY,
  name       TEXT NOT NULL UNIQUE,
  color      TEXT,
  position   INTEGER NOT NULL DEFAULT 0,
  archived   INTEGER NOT NULL DEFAULT 0,
  created_at TEXT NOT NULL
);

"""
    + WORKFLOWS_V4
    + """
CREATE TABLE IF NOT EXISTS mcp_servers (
  id         INTEGER PRIMARY KEY,
  name       TEXT NOT NULL UNIQUE,
  transport  TEXT NOT NULL DEFAULT 'stdio' CHECK (transport IN ('stdio','http','sse')),
  command    TEXT,
  args       TEXT NOT NULL DEFAULT '[]',
  url        TEXT,
  env        TEXT NOT NULL DEFAULT '{}',
  headers    TEXT NOT NULL DEFAULT '{}',
  enabled    INTEGER NOT NULL DEFAULT 1,
  note       TEXT NOT NULL DEFAULT '',
  source     TEXT NOT NULL DEFAULT 'manual' CHECK (source IN ('manual','local')),
  created_at TEXT NOT NULL,
  updated_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS tickets (
  id                 INTEGER PRIMARY KEY,
  project_id         INTEGER REFERENCES projects(id),
  workflow_id        INTEGER REFERENCES workflows(id),
  phase              TEXT,
  plan_key           TEXT,
  plan_data          TEXT,
  suggested_agent    TEXT,
  dispatched_to      TEXT,
  dispatched_at      TEXT,
  kind               TEXT NOT NULL DEFAULT 'manual'
                     CHECK (kind IN ('manual','agentic')),
  title              TEXT NOT NULL,
  description        TEXT NOT NULL DEFAULT '',
  owner              TEXT,
  source             TEXT NOT NULL DEFAULT 'proposed',
  status             TEXT NOT NULL DEFAULT 'proposed',
  priority           TEXT NOT NULL DEFAULT 'media',
  due_at             TEXT,
  scheduled_at       TEXT,
  duration_min       INTEGER,
  all_day            INTEGER NOT NULL DEFAULT 0,
  preferred_time     TEXT,
  next_due_override  TEXT,
  weekday            INTEGER CHECK (weekday IS NULL OR weekday BETWEEN 0 AND 6),
  verify_criteria    TEXT,
  blocked_reason     TEXT,
  verification_level TEXT NOT NULL DEFAULT 'self',
  evidence_type      TEXT,
  evidence           TEXT,
  verified_by        TEXT,
  verify_claimed_by  TEXT,
  verify_claimed_at  TEXT,
  piezas_huella      TEXT,
  expires_at         TEXT,
  cadence_days       INTEGER,
  last_done_at       TEXT,
  created_by         TEXT NOT NULL,
  created_at         TEXT NOT NULL,
  closed_at          TEXT,
  tipo               TEXT NOT NULL DEFAULT 'tarea' CHECK (tipo IN ('tarea','franja')),
  autocompleta       INTEGER NOT NULL DEFAULT 0,
  dias_semana        TEXT,
  serie_desde        TEXT,
  serie_hasta        TEXT
);

CREATE TABLE IF NOT EXISTS ticket_history (
  id         INTEGER PRIMARY KEY,
  ticket_id  INTEGER NOT NULL REFERENCES tickets(id),
  old_status TEXT,
  new_status TEXT NOT NULL,
  changed_by TEXT NOT NULL,
  changed_at TEXT NOT NULL,
  note       TEXT,
  provenance TEXT
);
"""
    + AGENT_JOBS_V3
    + RUNS_V3
    + """
CREATE TABLE IF NOT EXISTS ticket_deps (
  ticket_id  INTEGER NOT NULL REFERENCES tickets(id),
  depends_on INTEGER NOT NULL REFERENCES tickets(id),
  PRIMARY KEY (ticket_id, depends_on)
);

CREATE TABLE IF NOT EXISTS findings (
  id                   INTEGER PRIMARY KEY,
  workflow_id          INTEGER NOT NULL REFERENCES workflows(id),
  ticket_id            INTEGER REFERENCES tickets(id),
  severity             TEXT NOT NULL
                       CHECK (severity IN ('critical','high','medium','low')),
  category             TEXT NOT NULL DEFAULT 'bug'
                       CHECK (category IN ('bug','gap','degradation','concern')),
  title                TEXT NOT NULL,
  detail               TEXT NOT NULL DEFAULT '',
  suggestion           TEXT NOT NULL DEFAULT '',
  found_by             TEXT NOT NULL,
  status               TEXT NOT NULL DEFAULT 'open'
                       CHECK (status IN ('open','dispatched','fixed','dismissed')),
  correction_ticket_id INTEGER REFERENCES tickets(id),
  created_at           TEXT NOT NULL,
  resolved_at          TEXT,
  resolved_note        TEXT
);

CREATE TABLE IF NOT EXISTS handoffs (
  id          INTEGER PRIMARY KEY,
  workflow_id INTEGER NOT NULL REFERENCES workflows(id),
  content     TEXT NOT NULL,
  created_by  TEXT NOT NULL,
  created_at  TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS milestones (
  id          INTEGER PRIMARY KEY,
  workflow_id INTEGER NOT NULL REFERENCES workflows(id),
  kind        TEXT NOT NULL CHECK (kind IN ('phase_done','workflow_closed')),
  phase       TEXT,
  created_at  TEXT NOT NULL,
  ecodb_saved INTEGER NOT NULL DEFAULT 0,
  memory_id   TEXT
);

-- v3: ajustes de la app (secretos enmascarados al leer por la API).
CREATE TABLE IF NOT EXISTS settings (
  key        TEXT PRIMARY KEY,
  value      TEXT,
  secret     INTEGER NOT NULL DEFAULT 0,
  updated_at TEXT NOT NULL
);

-- v6 (#460): Claves, una lista abierta de secretos (varias de cada tipo). La marcada
-- in_use de cada tipo se copia en su ajuste (deepseek_api_key...). test_ok NULL = sin probar.
CREATE TABLE IF NOT EXISTS credentials (
  id          INTEGER PRIMARY KEY,
  name        TEXT NOT NULL UNIQUE COLLATE NOCASE,
  kind        TEXT NOT NULL CHECK (kind IN ('deepseek','anthropic','telegram','otra')),
  value       TEXT NOT NULL,
  origin      TEXT NOT NULL DEFAULT '',
  in_use      INTEGER NOT NULL DEFAULT 0 CHECK (in_use = 0 OR kind <> 'otra'),
  tested_at   TEXT,
  test_ok     INTEGER,
  test_detail TEXT NOT NULL DEFAULT '',
  created_by  TEXT NOT NULL,
  created_at  TEXT NOT NULL,
  updated_at  TEXT NOT NULL,
  deliverable INTEGER NOT NULL DEFAULT 0
);
CREATE UNIQUE INDEX IF NOT EXISTS one_credential_in_use_per_kind
  ON credentials(kind) WHERE in_use = 1;

-- v8 (#499): cada petición de una clave, dada o negada. NUNCA el valor.
CREATE TABLE IF NOT EXISTS credential_deliveries (
  id            INTEGER PRIMARY KEY,
  credential_id INTEGER REFERENCES credentials(id) ON DELETE SET NULL,
  name          TEXT NOT NULL,
  requested_by  TEXT NOT NULL,
  purpose       TEXT NOT NULL,
  at            TEXT NOT NULL,
  ok            INTEGER NOT NULL,
  reason        TEXT NOT NULL DEFAULT ''
);

-- v13 (#1078): cada cambio de una clave (alta, nombre, origen, valor, en uso, entregable, borrada) con quién
-- y cuándo. NUNCA el valor: de un cambio de valor solo queda que cambió. Sin FK: el rastro sobrevive al borrado.
CREATE TABLE IF NOT EXISTS credential_changes (
  id            INTEGER PRIMARY KEY,
  credential_id INTEGER,
  name          TEXT NOT NULL,
  field         TEXT NOT NULL,
  antes         TEXT,
  despues       TEXT,
  changed_by    TEXT NOT NULL,
  at            TEXT NOT NULL
);

-- v20 (#1435): el valor de antes y el de después de cada edición del título, la descripción o el criterio
-- de una tarea (ticket_history solo dice «editado: description»; el 27-nov una descripción pisada se sacó
-- de la copia diaria). Append-only.
CREATE TABLE IF NOT EXISTS ticket_edits (
  id         INTEGER PRIMARY KEY,
  ticket_id  INTEGER NOT NULL REFERENCES tickets(id),
  field      TEXT NOT NULL,
  antes      TEXT,
  despues    TEXT,
  changed_by TEXT NOT NULL,
  changed_at TEXT NOT NULL
);

-- v21 (#1505, encargo de Pepe del 3-dic, #1485): una FICHA por día de cada tarea que se repite. La plantilla es
-- la fila de tickets. (template_id, fecha_plantilla) es único: el día que le dio la plantilla. La ficha puede
-- estar en otra fecha (movida a mano). Una ficha quitada se ANULA y no se borra: si se borrara, el generador la
-- volvería a crear. titulo/descripcion/criterio vacíos = los de la plantilla; rellenos = solo ese día.
CREATE TABLE IF NOT EXISTS ticket_instances (
  id              INTEGER PRIMARY KEY,
  template_id     INTEGER NOT NULL REFERENCES tickets(id),
  fecha_plantilla TEXT NOT NULL,
  fecha           TEXT NOT NULL,
  hora            TEXT,
  duracion_min    INTEGER,
  owner           TEXT,
  titulo          TEXT,
  descripcion     TEXT,
  criterio        TEXT,
  estado          TEXT NOT NULL DEFAULT 'pendiente'
                  CHECK (estado IN ('pendiente','hecha','no_cumplida','anulada')),
  tocada          INTEGER NOT NULL DEFAULT 0,
  hecha_at        TEXT,
  hecha_por       TEXT,
  evidencia       TEXT,
  creada_at       TEXT NOT NULL,
  cambiada_at     TEXT,
  cambiada_por    TEXT,
  UNIQUE (template_id, fecha_plantilla)
);
CREATE INDEX IF NOT EXISTS ix_ticket_instances_fecha ON ticket_instances(fecha);

-- v21: qué le pasó a cada ficha, quién y cuándo (append-only). antes/despues en JSON.
CREATE TABLE IF NOT EXISTS ticket_instance_history (
  id          INTEGER PRIMARY KEY,
  instance_id INTEGER NOT NULL REFERENCES ticket_instances(id),
  accion      TEXT NOT NULL,
  antes       TEXT,
  despues     TEXT,
  por         TEXT NOT NULL,
  at          TEXT NOT NULL
);

-- v3: bisagras. Opciones LITERALES en JSON [{label, text}], nunca A/B/C.
CREATE TABLE IF NOT EXISTS decisions (
  id             INTEGER PRIMARY KEY,
  workflow_id    INTEGER REFERENCES workflows(id),
  project_id     INTEGER REFERENCES projects(id),
  title          TEXT NOT NULL,
  context        TEXT NOT NULL DEFAULT '',
  options        TEXT NOT NULL DEFAULT '[]',
  asked_by       TEXT NOT NULL,
  status         TEXT NOT NULL DEFAULT 'pending'
                 CHECK (status IN ('pending','decided','deferred')),
  decided_by     TEXT,
  decision       TEXT,
  rationale      TEXT,
  deferred_until TEXT,
  created_at     TEXT NOT NULL,
  decided_at     TEXT,
  superseded_by  INTEGER REFERENCES decisions(id),
  supersede_kind TEXT,
  supersede_reason TEXT,
  marked_by      TEXT,
  decidido_por   TEXT,
  valid_until    TEXT
);

CREATE TABLE IF NOT EXISTS decision_history (
  id          INTEGER PRIMARY KEY,
  decision_id INTEGER NOT NULL REFERENCES decisions(id),
  event       TEXT NOT NULL,
  actor       TEXT NOT NULL,
  changed_at  TEXT NOT NULL,
  note        TEXT,
  surface     TEXT
);

CREATE TABLE IF NOT EXISTS schema_version (
  version    INTEGER PRIMARY KEY,
  applied_at TEXT NOT NULL
);

-- Garantía a nivel de DB del anti-solape (review Prima F6): como mucho un run
-- 'running' por job, gane quien gane la carrera scheduler-vs-botón.
CREATE UNIQUE INDEX IF NOT EXISTS one_running_per_job
  ON runs(job_id) WHERE status = 'running';

-- T0.5: índices para evitar N+1 en board/workflow_status/calendar.

CREATE VIRTUAL TABLE IF NOT EXISTS tickets_fts USING fts5(title, description);

-- T3.9: búsqueda global. Se mantienen sincronizadas por triggers (jobs y decisiones
-- se escriben solo desde jobs.py/decisions.py, pero los triggers no dependen de eso).
CREATE VIRTUAL TABLE IF NOT EXISTS jobs_fts USING fts5(name, prompt);
-- v15 (#1098): la FTS de decisiones mira también la respuesta y su motivo (la 53 dice «nano» solo en la
-- respuesta). Una FTS5 no admite columnas nuevas: tabla nueva.
CREATE VIRTUAL TABLE IF NOT EXISTS decisions_fts2 USING fts5(title, context, decision, rationale);
-- (La decisions_fts vieja de la v16 era temporal: la quita _v17_sin_fts_vieja.)
CREATE TRIGGER IF NOT EXISTS jobs_fts_ai AFTER INSERT ON agent_jobs BEGIN
  INSERT INTO jobs_fts (rowid, name, prompt) VALUES (new.id, new.name, new.prompt);
END;
CREATE TRIGGER IF NOT EXISTS jobs_fts_au AFTER UPDATE OF name, prompt ON agent_jobs BEGIN
  DELETE FROM jobs_fts WHERE rowid = old.id;
  INSERT INTO jobs_fts (rowid, name, prompt) VALUES (new.id, new.name, new.prompt);
END;
CREATE TRIGGER IF NOT EXISTS jobs_fts_ad AFTER DELETE ON agent_jobs BEGIN
  DELETE FROM jobs_fts WHERE rowid = old.id;
END;
CREATE TRIGGER IF NOT EXISTS decisions_fts2_ai AFTER INSERT ON decisions BEGIN
  INSERT INTO decisions_fts2 (rowid, title, context, decision, rationale)
  VALUES (new.id, new.title, new.context, coalesce(new.decision, ''), coalesce(new.rationale, ''));
END;
CREATE TRIGGER IF NOT EXISTS decisions_fts2_au AFTER UPDATE OF title, context, decision, rationale ON decisions BEGIN
  DELETE FROM decisions_fts2 WHERE rowid = old.id;
  INSERT INTO decisions_fts2 (rowid, title, context, decision, rationale)
  VALUES (new.id, new.title, new.context, coalesce(new.decision, ''), coalesce(new.rationale, ''));
END;

-- v11 (#850, Biblioteca): Spec v2 §1. v14 (#1279): la clase «informe».
"""
    + LIBRARY_ITEMS_V14
    + """
CREATE TABLE IF NOT EXISTS library_links (
  item_id INTEGER NOT NULL REFERENCES library_items(id) ON DELETE CASCADE,
  ticket_id INTEGER,
  job_id INTEGER,
  run_id INTEGER
);
CREATE VIRTUAL TABLE IF NOT EXISTS library_fts USING fts5(titulo, extracto);
"""
)


INDEXES = """
-- T0.5 (Prima): índices de lectura. Se crean DESPUÉS de migrar: en una base
-- v2 las columnas nuevas (scheduled_at...) aún no existen cuando corre SCHEMA.
CREATE INDEX IF NOT EXISTS idx_tickets_status ON tickets(status);
CREATE INDEX IF NOT EXISTS idx_tickets_project_id ON tickets(project_id);
CREATE INDEX IF NOT EXISTS idx_tickets_workflow_id ON tickets(workflow_id);
CREATE INDEX IF NOT EXISTS idx_tickets_owner ON tickets(owner);
CREATE INDEX IF NOT EXISTS idx_tickets_scheduled_at ON tickets(scheduled_at);
CREATE INDEX IF NOT EXISTS idx_tickets_closed_at ON tickets(closed_at);
CREATE INDEX IF NOT EXISTS idx_th_ticket_id ON ticket_history(ticket_id, id);
CREATE INDEX IF NOT EXISTS idx_runs_job_id ON runs(job_id, id);
CREATE INDEX IF NOT EXISTS idx_findings_wf_status ON findings(workflow_id, status);
CREATE UNIQUE INDEX IF NOT EXISTS library_links_u
  ON library_links(item_id, ifnull(ticket_id,-1), ifnull(job_id,-1), ifnull(run_id,-1));
"""


class BackupFallido(RuntimeError):
    """La copia previa a una migración no se pudo hacer: la migración NO se ha aplicado."""


class HouseMigrationRefused(RuntimeError):
    """#157: la base de la casa necesita migrar y quien la abre no es el daemon."""


def _es_la_casa(path: Path) -> bool:
    try:
        p = path.resolve()
        return any(p == (DATA_DIR / n).resolve() for n in ("faros.db", "agenticos.db"))
    except OSError:
        return False


def _version_en_disco(path: Path) -> int | None:
    """Esquema de una base que ya existe, sin tocarla (solo lectura). None = no hay base."""
    if not path.exists() or path.stat().st_size == 0:
        return None
    # as_uri() codifica '#', '%', '?' y espacios; f"file:{path}" no (con 'a#b.db' abría otro fichero).
    c = sqlite3.connect(path.resolve().as_uri() + "?mode=ro", uri=True, timeout=5.0)
    try:
        if not c.execute("SELECT 1 FROM sqlite_master WHERE name='schema_version'").fetchone():
            return 0
        return int(c.execute("SELECT MAX(version) FROM schema_version").fetchone()[0] or 0)
    finally:
        c.close()


def connect(db_path: str | os.PathLike | None = None, *, house_migration_ok: bool = False) -> sqlite3.Connection:
    """Abre (creando si hace falta) la base y garantiza el esquema v3.
    #157: la base de LA CASA solo la migra el daemon (house_migration_ok=True). El 2-sep una
    verificación la abrió con el db.py nuevo y la migró en vivo bajo el daemon viejo. El orden
    es probar sobre una copia, reiniciar el daemon y que migre él."""
    path = Path(db_path or _env.get("DB") or DEFAULT_DB)
    in_memory = str(path) == ":memory:"
    if not in_memory and not house_migration_ok and _es_la_casa(path):
        v = _version_en_disco(path)
        if v is not None and v < SCHEMA_VERSION:
            raise HouseMigrationRefused(
                f"{path} es la base de la casa y está en el esquema {v}; este código es del "
                f"{SCHEMA_VERSION}. Solo la migra el daemon al arrancar. Para probar, usa una "
                "copia (sqlite3 backup API), no la base viva."
            )
    if not in_memory:
        path.parent.mkdir(parents=True, exist_ok=True)
    # v11 (#866): la versión en disco se lee ANTES de abrir en escritura (sqlite3.connect crea el
    # fichero). v>0 y < SCHEMA_VERSION = hay una base anterior: copia forzada antes de tocarla.
    v_previa = None if in_memory else _version_en_disco(path)
    conn = sqlite3.connect(str(path), timeout=5.0)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA busy_timeout = 5000")
    if not in_memory:
        conn.execute("PRAGMA journal_mode = WAL")
    # foreign_keys se activa DESPUÉS de migrar: la reconstrucción de tablas
    # (agent_jobs/runs) exige FK off y el pragma no se puede cambiar dentro de
    # una transacción.
    conn.execute("PRAGMA foreign_keys = OFF")
    copia_hecha = False
    if v_previa and v_previa < SCHEMA_VERSION:
        # Antes de executescript(SCHEMA): que la copia no lleve ya las tablas nuevas. v==0 (sin
        # schema_version) es una base v1/v2: su rama estructural ya copia.
        try:
            copia = backup_before_migration(conn, path)
        except BackupFallido:
            conn.close()
            raise
        log.info("copia previa a la migración v%s -> v%s de %s: %s", v_previa, SCHEMA_VERSION, path, copia)
        copia_hecha = True
    conn.executescript(SCHEMA)
    try:
        _migrate(conn, None if in_memory else path, copia_hecha)
    except BackupFallido:
        conn.close()
        raise
    conn.executescript(INDEXES)
    conn.execute("PRAGMA foreign_keys = ON")
    return conn


# ------------------------------------------------------------------ migración

# Columnas añadidas sobre bases ya desplegadas. CREATE IF NOT EXISTS no altera
# tablas existentes; esto sí, de forma idempotente (tabla → {col: decl}).
_ADDED_COLUMNS = {
    # v12 (#919, decisiones vigentes): la marca «superada por» y quién decidió de verdad.
    "decisions": {
        "superseded_by": "INTEGER REFERENCES decisions(id)",
        "supersede_kind": "TEXT",
        "supersede_reason": "TEXT",
        "marked_by": "TEXT",
        "decidido_por": "TEXT",
        "valid_until": "TEXT",
    },
    "tickets": {
        # v2
        "workflow_id": "INTEGER REFERENCES workflows(id)",
        "phase": "TEXT",
        "plan_key": "TEXT",
        "plan_data": "TEXT",
        "suggested_agent": "TEXT",
        "dispatched_to": "TEXT",
        "dispatched_at": "TEXT",
        # v3 — capa temporal (T0.3)
        "scheduled_at": "TEXT",
        "duration_min": "INTEGER",
        "all_day": "INTEGER NOT NULL DEFAULT 0",
        "preferred_time": "TEXT",
        "next_due_override": "TEXT",
        # v5 (T1.1): día de la semana de una recurrente semanal (0=lunes … 6)
        "weekday": "INTEGER CHECK (weekday IS NULL OR weekday BETWEEN 0 AND 6)",
        # v8 (#481, decisión 47): quién se ha apuntado a verificarla (el segundo recibe «ya la tiene X»)
        "verify_claimed_by": "TEXT",
        "verify_claimed_at": "TEXT",
        # v18 (#1346): huella del criterio en piezas al pasar a in_progress (JSON {etiqueta: sha256})
        "piezas_huella": "TEXT",
        # v21 (#1505): plantilla + ficha por día
        "tipo": "TEXT NOT NULL DEFAULT 'tarea' CHECK (tipo IN ('tarea','franja'))",
        "dias_semana": "TEXT",
        "serie_desde": "TEXT",
        "serie_hasta": "TEXT",
        # v22 (#1547): se completa sola al acabar su hora (una columna, sin reconstruir la tabla por el CHECK de tipo)
        "autocompleta": "INTEGER NOT NULL DEFAULT 0",
    },
    # v4 (T5.6): nombres del registro MCP que usa el job (JSON lista)
    "agent_jobs": {
        "mcp_servers": "TEXT",
        # v8 (#431): cuándo cambió el calendario; un disparo anterior no es «perdido»
        "schedule_changed_at": "TEXT",
    },
    # v8 (#377): de dónde viene cada verificación (external / same-family[:self] / deterministic:<herramienta>)
    "ticket_history": {
        "provenance": "TEXT",
    },
    # v8 (#499): la clave se puede entregar bajo demanda (solo la marca el dueño de la casa)
    "credentials": {
        "deliverable": "INTEGER NOT NULL DEFAULT 0",
    },  # v9 (#657): desde qué superficie se decidió (desktop | mobile | mcp); vacía = no lo dijo, NUNCA escritorio
    "decision_history": {
        "surface": "TEXT",
    },
}

# Columnas que deben existir tras la reconstrucción (para detectar bases v2).
_REBUILD_MARKERS = {"agent_jobs": "name", "runs": "verdict", "workflows": "archived_at"}


def _columns(conn, table) -> dict[str, sqlite3.Row]:
    return {r["name"]: r for r in conn.execute(f"PRAGMA table_info({table})")}


def _needs_structural_migration(conn) -> bool:
    """True si hay que ALTERAR tablas (base v1/v2). Una base recién creada por
    SCHEMA ya es v3: solo le falta la fila de schema_version, sin backup."""
    for table, cols in _ADDED_COLUMNS.items():
        existing = _columns(conn, table)
        if any(c not in existing for c in cols):
            return True
    for table, marker in _REBUILD_MARKERS.items():
        if marker not in _columns(conn, table):
            return True
    return _runs_sin_incierto(conn) or _biblioteca_sin_informe(conn)


def _biblioteca_sin_informe(conn) -> bool:
    """v14 (#1279): el CHECK de library_items.clase de antes no admite 'informe'."""
    r = conn.execute("SELECT sql FROM sqlite_master WHERE type = 'table' AND name = 'library_items'").fetchone()
    return r is not None and "'informe'" not in r["sql"]


def _runs_sin_incierto(conn) -> bool:
    """v7 (#451): el CHECK de runs.verdict de antes no admite 'uncertain', y un CHECK
    no se cambia con ALTER: hay que reconstruir la tabla."""
    r = conn.execute("SELECT sql FROM sqlite_master WHERE type = 'table' AND name = 'runs'").fetchone()
    return r is not None and "'uncertain'" not in r["sql"]


def backup_before_migration(conn, path: Path) -> Path | None:
    """Copia consistente de la base (sqlite backup API) antes de alterar nada.
    Devuelve la ruta de la copia, o None si la base aún no existe en disco."""
    if not path.exists():
        return None
    dest_dir = path.parent / "backups"
    # Microsegundos: dos copias en el mismo segundo no se pisan (la segunda sería la ya migrada).
    ts = datetime.now().strftime("%Y%m%d_%H%M%S_%f")
    dest = dest_dir / f"faros_pre_migration_{ts}.db"
    try:
        dest_dir.mkdir(parents=True, exist_ok=True)
        n = 1
        while dest.exists():
            dest = dest_dir / f"faros_pre_migration_{ts}_{n}.db"
            n += 1
        out = sqlite3.connect(str(dest))
        try:
            conn.backup(out)
        finally:
            out.close()
    except (OSError, sqlite3.Error) as e:
        try:
            dest.unlink()
        except OSError:
            pass
        raise BackupFallido(
            f"No se pudo hacer la copia previa a la migración en {dest}: {e}. "
            f"La migración NO se ha aplicado; la base {path} sigue como estaba."
        ) from e
    return dest


def _rebuild(conn, table: str, create_sql: str) -> None:
    """Recrea `table` con la definición v3 copiando las columnas comunes.
    Llamar con foreign_keys=OFF (fuera de transacción) — el DROP de la tabla
    vieja con FK on dispararía el borrado implícito de sus hijos.
    #471 (pasos 3 y 8 de sqlite.org/lang_altertable.html): el DROP se lleva los
    índices y triggers de la tabla; se apuntan antes y se recrean después."""
    extras = [
        r["sql"]
        for r in conn.execute(
            "SELECT sql FROM sqlite_master WHERE tbl_name = ? AND type IN ('index', 'trigger') AND sql IS NOT NULL",
            (table,),
        )
    ]
    old_cols = list(_columns(conn, table))
    tmp = f"{table}__v3"
    conn.execute(f"DROP TABLE IF EXISTS {tmp}")
    conn.execute(create_sql.replace(f"CREATE TABLE IF NOT EXISTS {table} ", f"CREATE TABLE {tmp} ", 1))
    new_cols = list(_columns(conn, tmp))
    common = [c for c in old_cols if c in new_cols]
    cols_sql = ", ".join(common)
    conn.execute(f"INSERT INTO {tmp} ({cols_sql}) SELECT {cols_sql} FROM {table}")
    conn.execute(f"DROP TABLE {table}")
    conn.execute(f"ALTER TABLE {tmp} RENAME TO {table}")
    for sql in extras:
        conn.execute(sql)


def _v10_rechazadas_sin_fecha(conn) -> None:
    """v10 (#666): las rechazadas de antes del arreglo seguían con hora y pintaban citas fantasma
    (58 en la casa el 29-oct). Se vacía la fecha y lo que tenía queda en una fila del historial
    («faros», rejected → rejected). Idempotente: una rechazada sin fecha no se toca."""
    now = datetime.now().isoformat(timespec="seconds")
    filas = conn.execute(
        "SELECT id, scheduled_at, duration_min, preferred_time FROM tickets WHERE status='rejected'"
        " AND (scheduled_at IS NOT NULL OR duration_min IS NOT NULL OR preferred_time IS NOT NULL)"
    ).fetchall()
    for t in filas:
        fecha = ", ".join(f"{k}={t[k]}" for k in ("scheduled_at", "duration_min", "preferred_time") if t[k] is not None)
        conn.execute(
            "INSERT INTO ticket_history (ticket_id, old_status, new_status, changed_by, changed_at, note)"
            " VALUES (?, 'rejected', 'rejected', 'faros', ?, ?)",
            (t["id"], now, f"#666, esquema 10: fecha vaciada (estaba rechazada con {fecha})"),
        )
        conn.execute(
            "UPDATE tickets SET scheduled_at=NULL, duration_min=NULL, preferred_time=NULL WHERE id=?", (t["id"],)
        )


def _v15_decisions_fts2(conn) -> None:
    """v15 (#1098): la FTS nueva se llena desde decisions. Idempotente: si ya tiene tantas filas como decisions,
    no se toca."""
    n_fts = conn.execute("SELECT COUNT(*) FROM decisions_fts2").fetchone()[0]
    n = conn.execute("SELECT COUNT(*) FROM decisions").fetchone()[0]
    if n_fts != n:
        conn.execute("DELETE FROM decisions_fts2")
        conn.execute(
            "INSERT INTO decisions_fts2 (rowid, title, context, decision, rationale) SELECT id, title,"
            " context, coalesce(decision, ''), coalesce(rationale, '') FROM decisions"
        )


def _v17_sin_fts_vieja(conn) -> None:
    """v17 (#1098): la decisions_fts vieja y sus triggers volvieron en la v16 solo mientras el arreglo se medía a
    ciegas; pasó el set de Prima (70f0dc57) y se quitan. Idempotente."""
    for t in ("decisions_fts_ai", "decisions_fts_au", "decisions_fts_ad"):
        conn.execute(f"DROP TRIGGER IF EXISTS {t}")
    conn.execute("DROP TABLE IF EXISTS decisions_fts")


def _v6_claves(conn) -> None:
    """v6 (#460): las claves que ya están en los ajustes entran en la lista de Claves,
    marcadas en uso. Solo AÑADE filas (no toca los ajustes: un daemon anterior sigue
    leyéndolos igual). Idempotente: un tipo que ya tiene marcada no se toca."""
    import json

    for kind, key, nombre in (
        ("deepseek", "deepseek_api_key", "DeepSeek"),
        ("anthropic", "anthropic_api_key", "Anthropic"),
        ("telegram", "telegram_token", "Telegram"),
    ):
        r = conn.execute("SELECT value FROM settings WHERE key = ?", (key,)).fetchone()
        value = json.loads(r["value"]) if r and r["value"] is not None else ""
        if not value or conn.execute("SELECT 1 FROM credentials WHERE kind = ? AND in_use = 1", (kind,)).fetchone():
            continue
        now = datetime.now().isoformat(timespec="seconds")
        conn.execute(
            "INSERT INTO credentials (name, kind, value, origin, in_use, created_by, created_at, updated_at)"
            " VALUES (?, ?, ?, 'estaba en los ajustes (esquema 6)', 1, 'faros', ?, ?)",
            (nombre, kind, value, now, now),
        )


def _migrate(conn: sqlite3.Connection, path: Path | None, copia_hecha: bool = False) -> None:
    structural = _needs_structural_migration(conn)
    if not structural:
        if schema_version(conn) < SCHEMA_VERSION:
            _v6_claves(conn)
            _v10_rechazadas_sin_fecha(conn)
            _v15_decisions_fts2(conn)
            _v17_sin_fts_vieja(conn)
            _v18_huella_en_curso(conn)
            _v19_huella_en_linea(conn)
            _v21_series(conn)
            conn.execute(
                "INSERT OR IGNORE INTO schema_version (version, applied_at) VALUES (?, ?)",
                (SCHEMA_VERSION, datetime.now().isoformat(timespec="seconds")),
            )
            conn.commit()
        return
    if path is not None and not copia_hecha:
        backup_before_migration(conn, path)

    conn.execute("BEGIN")
    try:
        for table, cols in _ADDED_COLUMNS.items():
            existing = _columns(conn, table)
            for col, decl in cols.items():
                if col not in existing:
                    conn.execute(f"ALTER TABLE {table} ADD COLUMN {col} {decl}")
        if "name" not in _columns(conn, "agent_jobs"):
            _rebuild(conn, "agent_jobs", AGENT_JOBS_V3)
            # Los jobs v1/v2 vivían dentro de un ticket: heredan su título como nombre.
            conn.execute(
                "UPDATE agent_jobs SET name = COALESCE("
                " (SELECT title FROM tickets WHERE tickets.id = agent_jobs.ticket_id), ''),"
                " status = CASE WHEN enabled = 1 THEN 'active' ELSE 'paused' END"
                " WHERE name = ''"
            )
        if "archived_at" not in _columns(conn, "workflows"):
            # v4: cancelled/archived en el CHECK, archived_at, repo_root.
            _rebuild(conn, "workflows", WORKFLOWS_V4)
            _fill_repo_root(conn)
        if "verdict" not in _columns(conn, "runs") or _runs_sin_incierto(conn):
            _rebuild(conn, "runs", RUNS_V3)
            conn.execute(
                "CREATE UNIQUE INDEX IF NOT EXISTS one_running_per_job ON runs(job_id) WHERE status = 'running'"
            )
        if _biblioteca_sin_informe(conn):
            _rebuild(conn, "library_items", LIBRARY_ITEMS_V14)
        _v6_claves(conn)
        _v10_rechazadas_sin_fecha(conn)
        _v15_decisions_fts2(conn)
        _v17_sin_fts_vieja(conn)
        _v18_huella_en_curso(conn)
        _v19_huella_en_linea(conn)
        _v21_series(conn)
        conn.execute(
            "INSERT OR IGNORE INTO schema_version (version, applied_at) VALUES (?, ?)",
            (SCHEMA_VERSION, datetime.now().isoformat(timespec="seconds")),
        )
        # Integridad referencial ANTES del COMMIT (#471, paso 10): si falla, ROLLBACK.
        bad = conn.execute("PRAGMA foreign_key_check").fetchall()
        if bad:
            raise RuntimeError(
                f"migración v3: foreign_key_check devolvió {len(bad)} fila(s): {[tuple(b) for b in bad[:5]]}"
            )
        conn.execute("COMMIT")
    except Exception:
        conn.execute("ROLLBACK")
        raise


def _v18_huella_en_curso(conn) -> None:
    """v18 (#1346, duda 1a acordada con Prima): las tareas que ya estaban en curso cuando llega la
    regla de las piezas se quedan con la huella de su criterio de ahora, apuntada en su historial;
    así un cambio posterior también se ve. Idempotente: solo las que no la tienen."""
    import json

    from .piezas import PiezasError, huella

    filas = conn.execute(
        "SELECT id, verify_criteria FROM tickets WHERE status = 'in_progress' AND piezas_huella IS NULL"
        " AND verify_criteria IS NOT NULL AND TRIM(verify_criteria) != ''"
    ).fetchall()
    ahora = datetime.now().isoformat(timespec="seconds")
    for r in filas:
        try:
            h = huella(r["verify_criteria"])
        except PiezasError:
            continue  # etiquetas repetidas: sin huella; el verify dará el error al llegar
        conn.execute("UPDATE tickets SET piezas_huella = ? WHERE id = ?", (json.dumps(h), r["id"]))
        conn.execute(
            "INSERT INTO ticket_history (ticket_id, old_status, new_status, changed_by, changed_at, note)"
            " VALUES (?, 'in_progress', 'in_progress', 'system', ?, ?)",
            (r["id"], ahora, f"[piezas] huella del criterio tomada al instalar la regla (#1346): {', '.join(h)}"),
        )


def _v21_series(conn) -> None:
    """v21 (#1505): cada tarea que se repite y sigue viva recibe su ancla fija (serie_desde), para que las fichas
    salgan siempre en los mismos días aunque luego cambie last_done_at. Idempotente: no toca las que ya la tienen."""
    from . import instancias

    hoy = date.today()
    for t in conn.execute(
        "SELECT * FROM tickets WHERE cadence_days > 0 AND serie_desde IS NULL AND status NOT IN (%s)"
        % ",".join("?" * len(instancias.CERRADOS)),
        instancias.CERRADOS,
    ).fetchall():
        conn.execute("UPDATE tickets SET serie_desde = ? WHERE id = ?", (instancias.ancla(dict(t), hoy), t["id"]))


def _v19_huella_en_linea(conn) -> None:
    """v19 (#1346, 25-nov, Prima e Hilo): partir() reconoce ahora etiquetas detrás de «. » o «; ». Las
    tareas que tomaron la huella con la partición de la 3.3.54 la vuelven a tomar, SOLO si su texto
    sigue siendo el que era al empezar (su huella coincide con huella_v18 del criterio de ahora): así
    no cuenta como «el criterio cambió» y nadie tiene que escribir un porqué falso. Si el texto sí
    cambió, la huella vieja se queda y el pass pedirá sus porqués, como antes. Idempotente."""
    import json

    from .piezas import PiezasError, huella, huella_v18

    filas = conn.execute(
        "SELECT id, verify_criteria, piezas_huella FROM tickets WHERE piezas_huella IS NOT NULL"
        " AND verify_criteria IS NOT NULL AND TRIM(verify_criteria) != ''"
    ).fetchall()
    ahora = datetime.now().isoformat(timespec="seconds")
    for r in filas:
        try:
            vieja = json.loads(r["piezas_huella"])
            nueva = huella(r["verify_criteria"])
            if nueva == vieja or huella_v18(r["verify_criteria"]) != vieja:
                continue
        except (PiezasError, ValueError):
            continue
        conn.execute("UPDATE tickets SET piezas_huella = ? WHERE id = ?", (json.dumps(nueva), r["id"]))
        conn.execute(
            "INSERT INTO ticket_history (ticket_id, old_status, new_status, changed_by, changed_at, note)"
            " SELECT id, status, status, 'system', ?, ? FROM tickets WHERE id = ?",
            (
                ahora,
                f"[piezas] criterio partida de nuevo (etiquetas en la misma línea, #1346): {', '.join(nueva)}",
                r["id"],
            ),
        )


def _fill_repo_root(conn) -> None:
    """v4: los workflows importados antes no sabían su raíz de repo. Si el repo de
    desarrollo (este paquete) contiene su plan_path relativo, es esa; si no, queda
    NULL y documents() cae a settings.repo_root_default (PATCH /api/workflows lo fija)."""
    dev_root = Path(__file__).resolve().parent.parent
    for r in conn.execute("SELECT id, plan_path FROM workflows WHERE repo_root IS NULL").fetchall():
        pp = r["plan_path"]
        if pp and not Path(pp).is_absolute() and (dev_root / pp).exists():
            conn.execute("UPDATE workflows SET repo_root=? WHERE id=?", (str(dev_root), r["id"]))


def schema_version(conn) -> int:
    row = conn.execute("SELECT MAX(version) AS v FROM schema_version").fetchone()
    return int(row["v"] or 0)
