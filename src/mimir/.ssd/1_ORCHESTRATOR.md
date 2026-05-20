He leído todos los archivos. El estado real difiere del contexto guardado — actualizaré memoria y presento el plan.

---

## Estado real del codebase (2026-05-17)

**Scope B — Verificación:**

| Archivo | Pendiente en contexto | Estado real |
|---|---|---|
| `config.py` | eliminar vault_* | ✅ Limpio — sin referencias Obsidian |
| `flows.py` | importar QdrantContextProvider | ✅ Hecho — línea 22, provider default en ambos flows |
| `cli.py` | eliminar vault, symlinks | ✅ Limpio |
| `context.py` | eliminar ObsidianContextProvider, get_full_context | ✅ Limpio — solo `ContextProvider` protocol + `extract_smart_context` |
| `memory.py` tests | 5 tests automatizados | ❌ **No existe ningún test** |

**Conclusión: Scope B 1–4 ya está implementado.** El contexto guardado estaba desactualizado.

---

## Plan de sesión

**Objetivo único:** Tests automatizados para `memory.py`

Los 5 tests del spec:

1. **`test_chunk_state_note`** — verifica chunking por H2, skip secciones vacías, retorna `[]` si el archivo no existe
2. **`test_semantic_search_mock`** — mockea `QdrantClient` + `TextEmbedding`, verifica que `semantic_search()` retorna string con secciones correctas
3. **`test_upsert_idempotent`** — indexar dos veces el mismo archivo produce el mismo set de IDs (uuid5 determinista)
4. **`test_mtime_guard`** — `index_state_note` no llama a Qdrant si el archivo no cambió (sidecar coincide)
5. **`test_silent_fallback`** — sin qdrant-client instalado (mock del import), `semantic_search()` retorna `""` sin lanzar excepción

**Deuda técnica menor** (¿incluir en esta sesión?):
- `warnings.warn` en `memory.py:33,45` no visible en terminal Rich → agregar `console.print` al fallback
- `write_toml_config` no escribe sección `[mimir]` con `embedding_model` → el usuario tendría que añadirla a mano

¿Procedo con los tests? ¿Incluyo también los dos ítems de deuda o los dejamos para otra sesión?