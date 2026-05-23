# Mimir — Documentación técnica

> Runtime de agentes IA para proyectos persistentes. Orquesta un pipeline de fases sobre `opencode` y `claude`, manteniendo memoria semántica entre sesiones.

---

## Tabla de contenidos

1. [Qué es Mimir](#qué-es-mimir)
2. [Arquitectura general](#arquitectura-general)
3. [Instalación y configuración](#instalación-y-configuración)
4. [Comandos disponibles](#comandos-disponibles)
5. [El pipeline de fases](#el-pipeline-de-fases)
6. [El sistema de memoria](#el-sistema-de-memoria)
7. [El Guardian Angel (GGA)](#el-gentleman-guardian-angel-gga)
8. [Seguridad en git](#seguridad-en-git)
9. [El dashboard](#el-dashboard)
10. [Ficheros y directorios generados](#ficheros-y-directorios-generados)
11. [Flujo de una sesión completa](#flujo-de-una-sesión-completa)

---

## Qué es Mimir

Mimir es una herramienta de línea de comandos que actúa como **orquestador de agentes IA** para el desarrollo de software. En lugar de pedirle a un modelo que haga todo a la vez, Mimir divide el trabajo en fases especializadas (análisis, diseño, implementación, auditoría…), ejecuta cada fase con el modelo adecuado, y acumula el resultado como memoria persistente que se reutiliza en sesiones futuras.

**Problema que resuelve:** los LLM son stateless por naturaleza. Mimir añade estado persistente entre sesiones mediante un fichero de notas (`Estado_Actual.md`) indexado en una base de datos vectorial local (Qdrant), de forma que el contexto relevante se recupera automáticamente en cada nueva sesión.

**Dependencias de runtime:**
- `opencode` — ejecuta la mayoría de las fases de análisis e implementación.
- `claude` (CLI de Claude Code) — ejecuta las fases de planificación y diseño.
- `qdrant-client` + `fastembed` (Python) — memoria semántica local (opcionales; sin ellos la memoria funciona en modo texto plano).

---

## Arquitectura general

```
cli.py                     ← Punto de entrada Typer (comandos de usuario)
│
├── flows/
│   ├── orchestrator.py    ← Flujos de alto nivel (full, resume, audit)
│   ├── runners.py         ← Ejecución individual de cada fase
│   └── interactive.py     ← Pausas humanas (editor, checkpoints, pager)
│
├── runtime.py             ← Gestión de subprocesos (opencode / claude)
├── phases.py              ← Declaración del pipeline (lista de PhaseConfig)
├── context.py             ← Extracción de contexto desde Estado_Actual.md
├── memory.py              ← Indexación y búsqueda semántica (Qdrant)
├── config.py              ← Configuración TOML + rutas de almacenamiento
├── git_ops.py             ← Commit/push con escaneo de secretos
├── dashboard.py           ← Dashboard de sesión en tiempo real
├── patching.py            ← Aplica project_state.json → Estado_Actual.md
├── patch_generator.py     ← Genera el JSON de estado a partir de los logs
├── telemetry.py           ← Tiempos por fase y uso de tokens
├── timings.py             ← Estimaciones históricas de duración
└── locks.py               ← Mutex de fichero para operaciones atómicas
```

**Flujo de datos simplificado:**

```
mimir start "tarea"
    │
    ├─ Lee Estado_Actual.md → extrae contexto estructural
    ├─ Qdrant semantic search → contexto semántico relevante a la tarea
    │
    ├─ Fases 1-7 (planificación) ─── opencode / claude ──→ .ssd/*.md
    │
    ├─ Pausa: usuario revisa 6_DESIGN.md en su editor y añade feedback
    │
    ├─ GGA analiza el diseño (Guardian Angel)
    │
    ├─ Checkpoint: ¿proceder con la implementación?
    │
    ├─ Fase 8_APPLY (implementación) ──→ .ssd/8_APPLY.md
    ├─ Fase 9_VERIFY (auditoría Blue Team)
    │
    └─ _finalize: genera project_state.json → actualiza Estado_Actual.md
                  guarda ADR, timings y telemetría
```

---

## Instalación y configuración

### 1. Inicializar en un proyecto

```bash
cd ~/mi-proyecto
mimir init
```

Mimir pregunta dos cosas:

| Pregunta | Opción A | Opción B |
|----------|----------|----------|
| ID del proyecto | *(vacío)* → modo **CWD**: el estado se guarda en `.mimir/` dentro del directorio actual | `nombre` → modo **central**: el estado se guarda en `~/.local/share/mimir/projects/nombre` |

En modo CWD, Mimir ofrece añadir `.mimir/` al `.gitignore` automáticamente (recomendado).

### 2. Fichero de configuración

`~/.config/mimir/config.toml` — generado por `mimir init`, editable a mano:

```toml
[paths]
mimir_home = "/home/usuario/.local/share/mimir"

[opencode]
agent_conf     = "/home/usuario/.config/opencode/global_agents.json"
manifesto_file = "/home/usuario/.config/opencode/global_instructions.md"

[project]
id = "mi-proyecto"   # vacío = modo CWD
```

### 3. Configurar modelos por fase

`global_agents.json` mapea cada fase o rol a un modelo de opencode:

```json
{
  "agents": {
    "2_INIT":              { "model": "anthropic/claude-sonnet-4-5" },
    "3_EXPLORE":           { "model": "anthropic/claude-sonnet-4-5" },
    "4_PROPOSE":           { "model": "anthropic/claude-sonnet-4-5" },
    "7_TASK":              { "model": "anthropic/claude-sonnet-4-5" },
    "8_APPLY":             { "model": "anthropic/claude-opus-4-5" },
    "9_VERIFY":            { "model": "anthropic/claude-sonnet-4-5" },
    "11_SECURITY_PENTEST": { "model": "anthropic/claude-opus-4-5" },
    "GGA":                 { "model": "anthropic/claude-sonnet-4-5" }
  }
}
```

Las fases `1_ORCHESTRATOR`, `5_SPEC` y `6_DESIGN` usan siempre el CLI de Claude directamente (campo `uses_claude: true` en `phases.py`).

---

## Comandos disponibles

### `mimir init`
Inicializa Mimir en el directorio actual. Crea `.mimir/`, `Estado_Actual.md`, `TODO.md` y escribe `~/.config/mimir/config.toml`.

### `mimir start "tarea"`
Inicia una sesión nueva desde cero.
- Limpia `.ssd/` (resultados de la sesión anterior).
- Ejecuta todas las fases configuradas.
- `--full` activa las fases desactivadas por defecto (p.ej. `11_SECURITY_PENTEST`).

### `mimir resume`
Continúa una sesión interrumpida desde la última fase completada.
- Detecta qué archivos `.md` ya existen en `.ssd/` y salta esas fases.
- `--full` igual que en `start`.

### `mimir todo`
Lee el primer `- [ ] TODO: <tarea>` de `TODO.md` y lo ejecuta como sesión.
- Marca la tarea como `en progreso` antes de empezar.
- Marca como `completada` al terminar, o la revierte a pendiente si falla.

### `mimir git`
Commit + push con escaneo de seguridad integrado (ver sección [Seguridad en git](#seguridad-en-git)).

### `mimir audit [ruta]`
Audita código existente sin el pipeline completo.
- Ejecuta solo `9_VERIFY` + `11_SECURITY_PENTEST` + GGA.
- Sin argumento: audita `git diff HEAD`.
- Con argumento: audita el fichero o directorio indicado.

### `mimir patch`
Aplica manualmente `.ssd/project_state.json` al `Estado_Actual.md`.
Útil cuando el pipeline falla en la fase de finalización.

### `mimir status`
Lista las fases completadas en `.ssd/` de la sesión en curso.

### `mimir config`
Muestra la configuración activa (rutas, storage, manifesto, etc.).

### `mimir dashboard`
Dashboard interactivo en tiempo real (ver sección [El dashboard](#el-dashboard)).

---

## El pipeline de fases

Mimir ejecuta las fases en orden. Cada fase recibe un prompt compuesto de tres partes:

```
<MANIFESTO>  → contenido de global_instructions.md (instrucciones globales del proyecto)
<CONTEXT>    → contexto recuperado de Estado_Actual.md + búsqueda semántica
<TASK>       → la tarea o el output de tareas anteriores
```

| Fase | Nombre | Motor | Descripción |
|------|--------|-------|-------------|
| 1 | `1_ORCHESTRATOR` | Claude CLI | Plan de sesión: qué hacer y en qué orden |
| 2 | `2_INIT` | opencode | Análisis inicial del código relevante |
| 3 | `3_EXPLORE` | opencode | Identificación de riesgos y dependencias |
| 4 | `4_PROPOSE` | opencode | Propuestas de solución |
| 5 | `5_SPEC` | Claude CLI | Especificaciones detalladas |
| 6 | `6_DESIGN` | Claude CLI | Diseño de arquitectura (revisable por el usuario) |
| — | *pausa* | humano | El usuario revisa el diseño y añade feedback en su editor |
| — | GGA | opencode | Guardian Angel analiza el diseño |
| — | *checkpoint* | humano | Confirmación antes de implementar |
| 7 | `7_TASK` | opencode | Plan de tareas de implementación |
| 8 | `8_APPLY` | opencode | Implementación del código |
| 9 | `9_VERIFY` | opencode | Auditoría Blue Team del código generado |
| 11 | `11_SECURITY_PENTEST` | opencode | Pentest completo (OWASP Mobile + API Top 10) — desactivado por defecto |

Las fases `uses_claude=True` (1, 5, 6) se ejecutan via `claude -p <prompt> --output-format json`. Las demás usan `opencode run --model <modelo>`.

Cada fase tiene un timeout configurable. El pentest tiene 2 horas; el resto 30 minutos.

### Revisión del diseño (pausa interactiva)

Después de la fase 6, Mimir abre `6_DESIGN.md` en el editor del usuario (`$VISUAL` → `$EDITOR` → nvim → vi). El fichero incluye una sección `## FEEDBACK` al final. El usuario escribe sus correcciones ahí, guarda y sale. Mimir detecta si hay feedback y, si lo hay, ejecuta un pase de refinamiento con Claude para actualizar el diseño.

---

## El sistema de memoria

### Estado_Actual.md

El fichero central de memoria. Se actualiza al final de cada sesión mediante un JSON de parches (`project_state.json`). Contiene secciones como:

- `## Stack técnico`
- `## Siguiente paso`
- `## Pendiente`
- `## Deuda técnica`
- `## ADR YYYYMMDD-HHMM` — registro de cada sesión completada

### Recuperación de contexto

Al inicio de cada sesión, `QdrantContextProvider` hace dos cosas:

1. **Contexto estructural** — extrae las secciones relevantes de `Estado_Actual.md` directamente (stack, siguiente paso, pendiente, deuda técnica, último ADR).
2. **Contexto semántico** — indexa `Estado_Actual.md` en Qdrant (si el fichero cambió desde la última indexación) y hace una búsqueda por similitud coseno usando la tarea actual como query.

El embedding model por defecto es `sentence-transformers/paraphrase-multilingual-MiniLM-L12-v2` (multilingüe, liviano, funciona en local).

Los IDs de los chunks en Qdrant son UUID5 deterministas calculados sobre el texto del chunk, por lo que re-indexar es idempotente.

### Modo degradado

Si `qdrant-client` o `fastembed` no están instalados, la memoria funciona solo en modo texto plano (contexto estructural sin búsqueda semántica). Mimir emite un warning pero no falla.

---

## El Gentleman-Guardian-Angel (GGA)

El GGA es un agente de revisión que se ejecuta automáticamente después del diseño (o del código en modo audit) y antes de la implementación.

Analiza cinco dimensiones:

1. **Anti-Drift** — ¿contradice el diseño el historial del proyecto?
2. **Clean Police** — ¿hay lógica fuera de su capa arquitectónica?
3. **Blue Team Hardening** — RLS, secretos hardcodeados, inyecciones.
4. **Cognitive Load** — complejidad innecesaria.
5. **Violaciones de Clean Architecture**.

El GGA lee los últimos 100 líneas de `Estado_Actual.md` como historial y el diseño actual (`6_DESIGN.md`) o el código (`8_APPLY.md` si no hay diseño). El reporte se guarda en `.ssd/GGA_REPORT.md` y se muestra en un pager antes del checkpoint de implementación.

---

## Seguridad en git

`mimir git` es un wrapper de `git commit + push` con múltiples capas de protección:

### 1. Cobertura de .gitignore
Comprueba que `.gitignore` incluya entradas recomendadas (`.env`, `*.key`, `*.pem`, `.mimir/`, etc.) y ofrece añadirlas automáticamente.

### 2. Bloqueo de ficheros peligrosos
Si hay ficheros staged con nombres como `.env`, `.env.production`, o extensiones `.pem`, `.key`, `.p12`, `.pfx`, `.jks`, `.secret` — el commit se bloquea con un error claro.

### 3. Escaneo de secretos
Escanea el contenido de cada fichero staged buscando patrones de:
- API Keys y tokens genéricos
- Contraseñas y secretos
- Claves privadas (PEM)
- GitHub Tokens (`ghp_*`)
- GitLab Tokens (`glpat-*`)
- AWS Access Key IDs (`AKIA*`)
- URLs de bases de datos con credenciales

Si hay hallazgos, los muestra en una tabla y requiere confirmación explícita ("¿son falsos positivos?") para continuar.

### 4. Advertencia en rama principal
Si el commit va a `main` o `master`, muestra una advertencia y pide confirmación.

### 5. Creación de repositorio
Si no hay remote configurado y `gh` (GitHub CLI) está disponible y autenticado, ofrece crear el repositorio en GitHub directamente.

---

## El dashboard

`mimir dashboard` muestra en tiempo real:

- **Pipeline de fases** — estado de cada fase con el modelo asignado y los tiempos históricos de ejecución.
- **Uso de tokens** — tokens consumidos en la sesión actual con estimación de la ventana de rate-limit de Claude.
- **Último ADR** — registro de la sesión más reciente.
- **Árbol de ficheros** filtrado (excluye `__pycache__`, `build`, `.git`, etc.).
- **Ficheros modificados** recientemente.
- **Git status** compacto.

```bash
mimir dashboard                              # proyecto activo
mimir dashboard --project omnidex           # proyecto específico
mimir dashboard --project relik --cwd ~/code/relik   # con ruta manual
mimir dashboard --output-limit 50000 --window 8      # límites custom
```

---

## Ficheros y directorios generados

| Ruta | Descripción |
|------|-------------|
| `.ssd/` | Directorio de sesión activa (se limpia al inicio de `mimir start`) |
| `.ssd/1_ORCHESTRATOR.md` … `9_VERIFY.md` | Output de cada fase |
| `.ssd/GGA_REPORT.md` | Reporte del Guardian Angel |
| `.ssd/project_state.json` | JSON de parches para actualizar `Estado_Actual.md` |
| `.ssd/logs/` | Logs de stderr de cada subprocess |
| `.mimir/` | Estado persistente del proyecto (modo CWD) |
| `.mimir/Estado_Actual.md` | Memoria principal del proyecto |
| `.mimir/TODO.md` | Lista de tareas para `mimir todo` |
| `.mimir/ADR/` | Archivo histórico de cada sesión completada |
| `.mimir/qdrant/` | Base de datos vectorial local |
| `~/.config/mimir/config.toml` | Configuración global |
| `~/.local/share/mimir/projects/<id>/` | Estado en modo central |

---

## Flujo de una sesión completa

```
$ mimir start "Añadir autenticación JWT"

🧹 Nueva sesión
📡 Sincronizando memoria...

[🚀 1_ORCHESTRATOR]  ← Claude planifica
[🚀 2_INIT]          ← opencode analiza el código
[🚀 3_EXPLORE]       ← opencode identifica riesgos
[🚀 4_PROPOSE]       ← opencode propone soluciones
[🚀 5_SPEC]          ← Claude escribe especificaciones
[🚀 6_DESIGN]        ← Claude diseña la arquitectura

📐 Abriendo diseño en el editor...
  → el usuario escribe feedback en ## FEEDBACK, guarda y sale
🔄 Refinando diseño con tus instrucciones...

[📋 PLAN DE TAREAS — 7_TASK]   ← preview informativo

[👼 GGA]  ← Guardian Angel revisa el diseño

[👼 REPORTE GGA]  ← mostrado en pager (q para salir)

⚠️  ¿Proceder con la implementación? (s/n): s

[🚀 8_APPLY]  ← opencode implementa
[🚀 9_VERIFY] ← opencode audita

✅ Estado_Actual.md actualizado
✅ ADR guardado en .mimir/ADR/Estado_Backup-YYYYMMDD-HHMM.md
```

Si la sesión se interrumpe en cualquier punto, `mimir resume` la continúa desde la última fase completada sin repetir trabajo.
