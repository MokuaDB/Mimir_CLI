# Plan de Tareas — Scope B

## Estado Actual

Revisando el código, los primeros 4 ítems del Scope B **ya están completados**:

| Tarea | Estado | Evidencia |
|-------|--------|-----------|
| `config.py` sin Obsidian | ✅ | Sin `obsidian_vault`, `vault_*`; `write_toml_config` sin parámetro `vault` |
| `flows.py` con Qdrant | ✅ | Importa `QdrantContextProvider` de `.memory`, instanciación por defecto en `run_full_flow`/`run_resume_flow` |
| `cli.py` limpio | ✅ | Sin prompt vault, sin symlinks, sin display vault |
| `context.py` limpio | ✅ | Sin `ObsidianContextProvider`, sin `get_full_context`, sin `subprocess`, sin `default_provider` |

## Pendiente Real

### Tarea 1: Tests automatizados `memory.py`

**Cobertura requerida (5 tests):**

1. **`chunk_state_note`** — Verifica que divide `Estado_Actual.md` por secciones H2 correctamente, salta secciones vacías, preserva orden
2. **Semantic search mock** — Mock de `qdrant_client` y `fastembed` para validar `semantic_search` retorna resultados formateados sin deps reales
3. **Idempotencia upsert** — Llamar `index_state_note` 2 veces sobre el mismo archivo → misma cantidad de puntos en colección (uuid5 determinista)
4. **mtime guard** — `index_state_note` no toca Qdrant si `.state_mtime` coincide con `st_mtime_ns` actual
5. **Fallback silencioso** — Con `qdrant-client` y/o `fastembed` no instalados, las funciones retornan `None`/`""`/`[]` sin lanzar excepciones

**Stack de tests:**
- `pytest` como framework
- `unittest.mock` para mocking de `qdrant_client` y `fastembed`
- `tmp_path` de pytest para directorios temporales aislados

**Orden de implementación:**
1. Configurar `tests/` con `conftest.py` (fixtures de cfg mock, tmp dirs)
2. Test `chunk_state_note` (sin dependencias externas)
3. Test fallback silencioso (validar imports condicionales)
4. Test mtime guard (lógica de sidecar)
5. Test idempotencia upsert (mock QdrantClient)
6. Test semantic search mock (mock embedder + query_points)

**Deuda técnica a resolver durante tests:**
- Warning explícito de degradación cuando qdrant/fastembed no están disponibles (ya implementado con `warnings.warn`)
- Import circular `memory.py` → `context.py` → `extract_smart_context` (resuelto: import diferido dentro de `QdrantContextProvider.retrieve`)

---

¿Procedo con la implementación de los tests?
