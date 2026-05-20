Voy a analizar el código de `config.py` para eliminar las referencias a `obsidian_vault` y atributos `vault_*`.

Primero, leeré el contenido de `config.py`.
He analizado `config.py`. La función `write_toml_config` ya cumple con no tener el parámetro `vault` ni escribir `obsidian_vault`.

El cambio principal se centrará en el m\u00e9todo `__post_init__` de la clase `Config`. Eliminar\u00e9 las l\u00edneas que establecen `self.state_note`, `self.adr_dir`, y `self.todo_file` directamente en `Config`, ya que estos atributos deben derivarse de `self.state_dir` en el lugar donde se necesiten, y no ser parte del objeto de configuraci\u00f3n.

Procedo a editar `config.py`.
He terminado la modificaci\u00f3n en `config.py`. El siguiente paso es trabajar en `flows.py`, seg\u00fan la lista de tareas de "Scope B".

Voy a leer `flows.py` para entender su contenido y luego planificar\u00e9 la eliminaci\u00f3n de `make_symlink`, la importaci\u00f3n de `QdrantContextProvider` y la actualizaci\u00f3n de `run_full_flow` y `run_resume_flow`.
He revisado `flows.py` y parece que ya cumple con todos los requisitos de la tarea "Scope B". La función o importaci\u00f3n `make_symlink` no est\u00e1 presente, `QdrantContextProvider` ya est\u00e1 importado, y `run_full_flow` y `run_resume_flow` ya instancian `QdrantContextProvider` como proveedor por defecto.

Por lo tanto, no se necesitan cambios en `flows.py`.

Ahora, pasar\u00e9 a la siguiente tarea:

"- [ ] `cli.py`: eliminar prompt vault, bloque symlinks, `import make_symlink`, display vault en `init` y `config`; llamar `write_toml_config` sin argumento vault"

Mi plan para `cli.py` es:
1. Leer `cli.py`.
2. Analizar el c\u00f3digo para identificar las secciones a modificar.
3. Proponer los cambios espec\u00edficos.
He revisado `cli.py` para cumplir con los puntos de la tarea.

1.  No hay `prompt vault` que eliminar, los prompts existentes son para `mimir_home` y `project_id`.
2.  No hay `bloque symlinks` que eliminar.
3.  No hay `import make_symlink` que eliminar.
4.  En la funci\u00f3n `init`, las l\u00edneas 69, 70 y 71 que muestran `cfg.state_note`, `cfg.todo_file` y `cfg.adr_dir` deben ser eliminadas, ya que representan el "display vault" y ya no son atributos directos de `Config`. La funci\u00f3n `config` no necesita cambios.
5.  `write_toml_config` ya se llama sin argumento `vault`.

Por lo tanto, solo necesito eliminar las tres l\u00edneas de `console.print` en el comando `init`. Procedo a editar `cli.py`.
He terminado los cambios en `cli.py`.

Ahora, me enfocar\u00e9 en `context.py`, siguiendo el orden de "Scope B". La tarea es:

"- [ ] `context.py`: eliminar `get_full_context`, `ObsidianContextProvider`, `import subprocess`, `default_provider` a nivel de m\u00f3dulo"

Procedo a:
1. Leer `context.py`.
2. Identificar `get_full_context`, `ObsidianContextProvider`, `import subprocess` y `default_provider`.
3. Proponer los cambios necesarios.
He revisado `context.py` y he confirmado que ninguno de los elementos a eliminar (`get_full_context`, `ObsidianContextProvider`, `import subprocess`, `default_provider`) est\u00e1 presente. Por lo tanto, `context.py` ya se encuentra en el estado deseado y no requiere modificaciones.

Ahora, continuar\u00e9 con la siguiente tarea de "Scope B": "Tests automatizados `memory.py`: `chunk_state_note`, semantic search mock, idempotencia upsert, mtime guard, fallback silencioso".

Para ello, seguir\u00e9 estos pasos:
1. Leer `memory.py` para comprender su funcionalidad.
2. Identificar la ubicaci\u00f3n y las convenciones de los tests existentes en el proyecto.
3. Dise\u00f1ar tests unitarios espec\u00edficos.
4. Escribir los tests.
5. Ejecutar los tests para verificar.

Comenzar\u00e9 leyendo `memory.py`.
He leído `memory.py`. Ahora, para la tarea de "Tests automatizados `memory.py`: `chunk_state_note`, semantic search mock, idempotencia upsert, mtime guard, fallback silencioso", buscaré los archivos de prueba existentes usando `glob` para entender la estructura y luego planificaré los tests.
No se encontraron archivos de prueba, y el `CONTEXTO` confirma la ausencia de tests autom\u00e1ticos para `memory.py`. Por lo tanto, crear\u00e9 el archivo `tests/test_memory.py` y usar\u00e9 `pytest`.

El plan incluye las siguientes pruebas para `memory.py`:

**`chunk_state_note`**:
- Archivo vac\u00edo o inexistente.
- Archivo sin secciones H2.
- Archivo con m\u00faltiple secciones H2 y contenido.
- Archivo con secciones H2 y contenido vac\u00edo.
- Archivo con encabezados H2 duplicados.

**`semantic_search mock`**:
- `semantic_search` cuando `qdrant-client` o `fastembed` no est\u00e1n instalados (fallback silencioso).
- `QdrantClient.collection_exists` retorna `False`.
- `_get_embedder().embed` y `QdrantClient.query_points` con datos simulados.
- Cadena de consulta vac\u00eda.

**`idempotencia upsert`**:
- `index_state_note` cuando `_mtime_changed` es `False`.
- `index_state_note` dos veces con el mismo contenido y `_mtime_changed` es `True`.

**`mtime guard`**:
- `_mtime_changed` sin archivo sidecar.
- `_mtime_changed` con archivo sidecar y `mtime` cambiado.
- `_mtime_changed` con archivo sidecar y el mismo `mtime`.
- `index_state_note` llamando a `_record_mtime`.

**`fallback silencioso`**:
- `index_state_note` retorna silenciosamente si las dependencias no est\u00e1n instaladas.
- `semantic_search` retorna silenciosamente si las dependencias no est\u00e1n instaladas.

Primero, crear\u00e9 el directorio `tests`.
Directorio `tests` creado. Ahora escribiré `test_memory.py` con los casos de prueba planificados. Será un bloque de código considerable.
