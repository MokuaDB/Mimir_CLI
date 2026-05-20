Tengo el mapa completo. Déjame darte el análisis arquitectónico.

---

## Estado arquitectónico actual — mimir

### Mapa de capas

```
cli.py          → entry point, comandos Typer
flows.py        → orquestación de fases + lógica de flujo
├─ memory.py    → QdrantContextProvider (retrieval semántico + estructural)
│   └─ context.py  → extract_smart_context (chunking estructural)
├─ config.py    → singleton cfg, rutas derivadas
├─ phases.py    → PHASE_MAP, configuración de fases
├─ runtime.py   → run_claude / run_model
├─ patching.py  → apply_patch, save_artifacts
└─ locks.py     → acquire_lock, update_todo_locked
```

### Scope B — estado real (post-revisión)

| Archivo | Estado |
|---|---|
| `config.py` | Limpio — sin referencias Obsidian |
| `context.py` | Limpio — solo `ContextProvider` protocol + `extract_smart_context` |
| `flows.py` | Limpio — `QdrantContextProvider()` como default |
| `cli.py` | Limpio — sin prompt vault, sin symlinks |
| `memory.py` | Implementado — upsert idempotente, mtime guard, fallback silencioso |

**Scope B está esencialmente completo.** El CONTEXT del sistema describe tareas pendientes que ya fueron ejecutadas.

---

### Bug crítico detectado — `AttributeError` en runtime

`Config.__post_init__` solo define `self.state_dir`. Pero estos atributos son usados en todo el codebase:

| Atributo | Usado en |
|---|---|
| `cfg.state_note` | `flows.py:152`, `flows.py:300`, `memory.py:229`, `cli.py:60` |
| `cfg.adr_dir` | `flows.py:300`, `flows.py:334`, `cli.py:58` |
| `cfg.todo_file` | `cli.py:62`, `cli.py:103`, `locks.py` (probablemente) |

**Cualquier comando que toque archivos de estado falla con `AttributeError`.** Los atributos faltantes son:

```python
self.state_note = self.state_dir / "Estado_Actual.md"
self.todo_file  = self.state_dir / "TODO.md"
self.adr_dir    = self.state_dir / "ADR"
```

¿Quieres que aplique el fix ahora?