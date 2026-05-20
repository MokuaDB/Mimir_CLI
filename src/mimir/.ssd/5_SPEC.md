Estado del Scope B en código: **completado**. `config.py`, `flows.py`, `cli.py`, `context.py` y `memory.py` ya no tienen referencias Obsidian. Lo que queda son los **tests automatizados de `memory.py`**.

---

## Especificaciones — Tests `memory.py`

**Archivo:** `tests/test_memory.py`
**Framework:** `pytest` + `unittest.mock`
**Sin dependencias externas en tiempo de test** — Qdrant y fastembed se mockean.

---

### Criterios de aceptación

**CA-01 — `chunk_state_note`: archivo inexistente**
- Input: `Path` que no existe
- Expected: lista vacía `[]`
- Sin excepción

**CA-02 — `chunk_state_note`: secciones H2 bien formadas**
- Input: estado con 3 secciones H2 con contenido
- Expected: 3 `Chunk`, `section` = header exacto, `chunk_idx` secuencial `0,1,2`, `text` = `"{header}\n{body}"`

**CA-03 — `chunk_state_note`: sección H2 vacía se descarta**
- Input: estado con una sección H2 sin cuerpo entre dos secciones con contenido
- Expected: 2 `Chunk`, la sección vacía no aparece

**CA-04 — `chunk_state_note`: solo H1, sin H2**
- Input: `# Título\nTexto plano`
- Expected: `[]` — sin secciones H2, no hay chunks

**CA-05 — `index_state_note`: mtime guard evita re-indexado**
- Setup: sidecar `.state_mtime` existe y contiene el mtime actual del archivo
- Mock: `QdrantClient.upsert` patched
- Assert: `upsert` NOT called — guard cortocircuita antes de tocar Qdrant

**CA-06 — `index_state_note`: primer indexado crea colección y hace upsert**
- Setup: sidecar no existe, archivo con 2 secciones H2
- Mock: `QdrantClient`, `TextEmbedding.embed` → retorna vectores dummy `[[0.1]*384]`
- Assert: `create_collection` called once, `upsert` called once con 2 points

**CA-07 — `index_state_note`: upsert idempotente — IDs deterministas**
- Setup: mismos chunks, llamada doble (sidecar se borra entre llamadas)
- Mock: `upsert` captura arguments
- Assert: IDs de los points son idénticos en ambas llamadas (`uuid5` del texto)

**CA-08 — `index_state_note`: actualiza sidecar tras indexado exitoso**
- Assert: `sidecar.read_text()` == `str(path.stat().st_mtime_ns)` después de `index_state_note`

**CA-09 — `semantic_search`: fallback silencioso sin deps**
- Setup: `_QDRANT_OK = False` (monkeypatched)
- Expected: retorna `""` sin lanzar excepción

**CA-10 — `semantic_search`: colección inexistente retorna `""`**
- Mock: `client.collection_exists` → `False`
- Expected: `""`, sin llamar a `query_points`

**CA-11 — `semantic_search`: retorna contexto formateado**
- Mock: `query_points` → 2 results con payload `{section, text}`
- Expected: string con `"---"` como separador, sections presentes

**CA-12 — `QdrantContextProvider.retrieve`: combina contexto estructural + semántico**
- Mock: `extract_smart_context` → `"STRUCT"`, `semantic_search` → `"SEM"`
- Expected: output contiene `"CONTEXTO ESTRUCTURAL:\nSTRUCT"` y `"CONTEXTO SEMÁNTICO:\nSEM"`

**CA-13 — `index_state_note`: no-op si archivo no existe**
- Input: path que no existe, sidecar no existe
- Mock: `upsert` patched
- Assert: `upsert` NOT called

**CA-14 — `index_state_note`: no-op silencioso si deps no disponibles**
- Setup: `_QDRANT_OK = False`
- Assert: sin excepción, retorna `None`

---

### Contrato de fixtures

```python
@pytest.fixture
def state_file(tmp_path) -> Path:
    f = tmp_path / "estado_actual.md"
    f.write_text(
        "# Estado\n\n"
        "## Stack técnico\nPython + FastAPI\n\n"
        "## Pendiente\nImplementar auth\n\n"
        "## Vacía\n"   # sección sin cuerpo
    )
    return f
```

`cfg` se parchea en cada test vía `monkeypatch` para apuntar `state_dir` a `tmp_path`.

---

### Riesgos Blue Team relevantes a los tests

| Riesgo | Cobertura |
|---|---|
| Silent fallback oculta degradación | CA-09, CA-14 — se verifica que retorna `""` / `None` sin excepción ni output falso |
| IDs no deterministas generan duplicados | CA-07 — verifica `uuid5` idempotente |
| Sidecar stale causa skip indefinido | CA-05 + CA-08 — verifica escritura de mtime tras upsert |

---

¿Procedemos con la implementación de `tests/test_memory.py`?