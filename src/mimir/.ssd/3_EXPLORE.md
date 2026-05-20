Basado en el **Manifiesto del Ingeniero** y el estado actual del proyecto **Mimir** (Scope B), se identifican los siguientes riesgos críticos categorizados por impacto:

### 1. Riesgos de Arquitectura y Diseño (Clean Architecture / SOLID)
*   **Acoplamiento Circular Latente:** La dependencia entre `memory.py` y `context.py` (importación diferida de `extract_smart_context`) indica una violación de los límites de capa. Si no se resuelve mediante la inyección de dependencias en `flows.py`, se compromete la testabilidad y se genera fragilidad en el despliegue.
*   **Deriva de Configuración (Config Drift):** La permanencia de atributos `vault_*` y referencias a Obsidian en `config.py` genera una carga cognitiva innecesaria y aumenta la probabilidad de errores en la persistencia del archivo `config.toml`. Esto contradice el principio **DRY** y **Clean Code**.

### 2. Riesgos de Seguridad (Blue Team Protocol)
*   **Degradación Silenciosa (Silent Fallback):** El mecanismo actual oculta fallos críticos en Qdrant o Fastembed. Desde una perspectiva de seguridad, esto es inaceptable: un atacante o un fallo de sistema podría deshabilitar la recuperación de contexto, y el operador no recibiría alertas, operando "a ciegas" con información incompleta.
*   **Exposición de Datos Local (Data Leakage):** Los vectores almacenados en `mimir_home/projects/<id>/qdrant/` contienen fragmentos del conocimiento del proyecto. Sin una verificación de permisos de archivo restrictivos (chmod 600/700) en la creación del directorio del proyecto, existe riesgo de exfiltración de PII o propiedad intelectual por otros procesos locales.

### 3. Riesgos Operacionales y de Integridad
*   **Inconsistencia de Índice (Stale Index):** El uso de un "sidecar" `.state_mtime` para evitar re-indexado es eficiente pero peligroso si no hay tests de idempotencia. Un fallo en la escritura del sidecar o un cambio manual en el archivo de estado sin actualización de mtime resultaría en un índice vectorial desfasado con la realidad del proyecto.
*   **Riesgo de "Cold Start" y Dependencias:** La necesidad de `pip install` manual para `qdrant-client` y `fastembed` rompe la orquestación automática. En un escenario de recuperación ante desastres o escalado de infraestructura, esto introduce retrasos y posibles fallos de versión.
*   **Fragmentación de Contexto:** El chunking basado estrictamente en H2 sin solapamiento (overlap) corre el riesgo de perder la continuidad semántica si una entidad o relación se describe a través de la frontera de dos secciones.

### 4. Cuestionamiento Activo (Protocolo Blue Team)
**¿Por qué se permite un fallback silencioso en un componente crítico de BI/Contexto?**
*   *Recomendación:* Implementar un `Logger.warning` explícito o una excepción interceptada que informe al usuario: *"Advertencia: Recuperación semántica no disponible. Usando fallback básico."* para cumplir con el principio de visibilidad.

**¿Se ha validado la sanitización de los inputs antes de generar el embedding?**
*   *Riesgo:* Inyección de prompt a través de los chunks indexados que podrían alterar el comportamiento del modelo en la fase de "GGA".
