Verificación directa en el código: los 4 módulos fuente de Scope B (`config.py`, `flows.py`, `cli.py`, `context.py`) **ya están limpios** de referencias Obsidian/vault/symlink. El `.ssd/1_ORCHESTRATOR.md` de sesiones previas lo confirma. Esto contradice el listado de "Pendiente" en tu contexto — probablemente el contexto está desactualizado respecto al working tree.

**Anti-Drift detectado:** Si ejecuto los cambios de `config.py` → `flows.py` → `cli.py` → `context.py` sobre el código actual, no habría diff. La migración fuente ya está cerrada.

---

## PROPUESTA TÉCNICA — Cierre Scope B (items reales pendientes)

### 1. Fallback explícito en `memory.py` (deuda técnica activa)
**Problema:** `warnings.warn` en import opcional (líneas 33, 45) no es visible en terminal Rich/Typer. El usuario no se entera de que la memoria semántica está degradada.

**Cambio propuesto:**  
Reemplazar los `warnings.warn` por `console.print(..., style="yellow")` con emoji ⚠️ en `memory.py` cuando `_QDRANT_OK` o `_FASTEMBED_OK` son `False`. Esto cumple el principio de visibilidad del Manifiesto (Blue Team: detectar degradación).

### 2. Tests automatizados `memory.py` (único item sin completar del Scope B)
**Ubicación:** `tests/test_memory.py` (pytest, sin dependencias de Qdrant/fastembed en CI; todo via mocks).

| # | Criterio de aceptación |
|---|------------------------|
| 1 | `test_chunk_state_note`: divide `estado_actual.md` de prueba por H2, salta vacíos, índices secuenciales correctos. |
| 2 | `test_chunk_idempotencia`: IDs deterministas `uuid5(chunk.text)`; re-upsert no duplica puntos en mock de colección. |
| 3 | `test_mtime_guard`: sidecar `.state_mtime` bloquea re-indexado si `st_mtime_ns` no cambió. |
| 4 | `test_semantic_search_mock`: mock de `QdrantClient.query_points` + embedder; validar formato de retorno con separadores `\n\n---\n\n`. |
| 5 | `test_silent_fallback`: con `_QDRANT_OK = False`, `semantic_search("")` retorna `""` sin excepción. |

**Estrategia de mocks:**  
Monkeypatch de `_QdrantClient`, `_TextEmbedding`, y `_qm` en tiempo de importación para romper la dependencia real en test runner.

---

**Orden de implementación propuesto:**

1. **B** — Warning explícito (2 líneas, impacto inmediato en UX).  
2. **A** — Tests (bloque más grande, valida comportamiento post-B).

---

**¿Aprobado para implementar en este orden, o prefieres que priorice solo uno de los dos items?**
