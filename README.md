# Banco de Proyectos de Grado — API (back)

API REST del banco de temas de grado: los **profesores publican temas**, los **estudiantes se postulan sin duplicar temas ya tomados** y el **asesor hace seguimiento de los hitos de avance**. Incluye un **asistente de IA (API de Claude)** que detecta temas duplicados por significado, recomienda temas y ayuda al asesor con planes de hitos y retroalimentación.

La interfaz web está en otro repositorio: **[Banco_Front](https://github.com/saris19/Banco_Front)**.

**Tecnología:** Python 3.10+ · FastAPI · SQLAlchemy · SQLite (local) / PostgreSQL (producción) · SDK `anthropic`

**Idioma del código:** todo en inglés (variables, funciones, comentarios y mensajes de la API). Los errores se devuelven con un código estable, por ejemplo `{"code": "topic_unavailable", "message": "..."}`, y la interfaz los traduce al español.

---

## 1. Cómo ejecutarlo

```bash
python -m venv .venv
source .venv/bin/activate          # Windows: .venv\Scripts\activate
pip install -r requirements.txt

# (Opcional) activar la IA
export ANTHROPIC_API_KEY="tu-clave"

uvicorn app.main:app --reload
```

- Documentación interactiva (Swagger): **http://localhost:8000/docs**
- La primera vez se crea `thesis_bank.db` con datos de demostración.
- Sin clave de API todo funciona: la detección de duplicados usa solo TF-IDF y las funciones de IA responden `503 ai_disabled`.

### Probar con la interfaz en local

Clona el repositorio del front junto a este y apunta `FRONTEND_DIR` a esa carpeta. La API servirá la interfaz en el mismo puerto:

```bash
git clone https://github.com/saris19/Banco_Front.git ../Banco_Front
FRONTEND_DIR=../Banco_Front uvicorn app.main:app --reload
```

Abre **http://localhost:8000**. Todas las cuentas de prueba usan la contraseña **`demo1234`**:

| Rol | Correo |
|---|---|
| Coordinación (admin) | `admin@demo.edu.co` |
| Profesora | `laura.benavides@demo.edu.co` |
| Profesor asesor (con asesorado) | `andres.munoz@demo.edu.co` |
| Estudiante | `camila.ortiz@demo.edu.co` |
| Estudiante con tema e hitos | `juan.erazo@demo.edu.co` |
| Estudiante con postulación pendiente | `valentina.chamorro@demo.edu.co` |

### Pruebas automáticas

```bash
pytest -q
```

Son 20 pruebas de punta a punta: reglas de negocio, ciclo de vida de los hitos y asistente de IA. Las pruebas de IA usan un modelo simulado, así que no necesitan clave ni internet.

---

## 2. Cumplimiento del caso de estudio

| Requisito | Cómo se cumple |
|---|---|
| Los profesores publican temas disponibles | Publicar, editar, cerrar y reabrir temas con cupos (1 a 3), línea de investigación y palabras clave. |
| Los estudiantes se postulan sin duplicar temas tomados | Un estudiante = un tema; no se puede postular a temas asignados o cerrados; cupos sin sobreasignación; máximo 3 postulaciones pendientes; detección de duplicados por palabras y por significado. |
| Seguimiento de hitos con el asesor | Al aceptar una postulación el profesor queda como asesor. Define hitos con fecha; el estudiante entrega; el asesor aprueba o pide ajustes. Se calcula el % de avance y se marcan los hitos vencidos. |

## 3. Estructura

```
app/
├── main.py            # Crea la app, sesiones y rutas
├── config.py          # Variables de entorno
├── database.py        # Conexión y creación/actualización del esquema
├── models.py          # User, Topic, Application, Milestone
├── schemas.py         # Validación de entrada/salida (Pydantic)
├── errors.py          # Errores con código estable
├── security.py        # Hash de contraseñas (PBKDF2) y control de roles
├── similarity.py      # Duplicados por palabras (TF-IDF + coseno)
├── ai_assistant.py    # Asistente de IA (API de Claude)
├── serializers.py     # Modelos → respuestas JSON
├── seed.py            # Datos de demostración
└── routers/           # auth, topics, applications, milestones, ai, admin
tests/test_flows.py    # Pruebas automáticas
render.yaml            # Despliegue en Render (API + PostgreSQL)
```

### Modelo de datos

```
users ──< topics ──< applications ──< milestones
(una postulación aceptada = un trabajo de grado con su asesor)
```

- Tema: `available` → `assigned` (cupos llenos) · `closed`.
- Postulación: `pending` → `accepted` | `rejected` | `withdrawn` (con `closure_reason` si el sistema la cerró).
- Hito: `pending` → `submitted` → `approved` | `needs_changes` → `submitted`… Está **vencido** si pasó su fecha y sigue esperando entrega.

## 4. Reglas de negocio

1. **Sin temas duplicados:** similitud ≥ 75 % bloquea la publicación; entre 35 % y 75 % se advierte.
2. **No se puede postular a temas asignados o cerrados.**
3. **Un estudiante = un tema:** al ser aceptado se retiran sus otras postulaciones.
4. **Sin sobreasignación:** la fila del tema se bloquea al aceptar (PostgreSQL).
5. **Máximo 3 postulaciones pendientes** y una por tema.
6. **Hitos:** solo el asesor (o coordinación) los define y revisa; solo el estudiante entrega; sin fechas pasadas; pedir ajustes exige retroalimentación.

## 5. Inteligencia artificial

| Función | Endpoint |
|---|---|
| Duplicados por significado (se combina con TF-IDF) | `POST /api/topics/similarity`, y al publicar/editar/reabrir |
| Recomendar temas según intereses del estudiante | `POST /api/ai/recommendations` |
| Proponer plan de hitos para un trabajo de grado | `POST /api/ai/tracks/{id}/milestone-plan` |
| Borrador de retroalimentación de una entrega | `POST /api/ai/milestones/{id}/feedback-draft` |

- Modelo: Claude Opus 5.5 (`claude-opus-5-5`), configurable con `AI_MODEL`.
- Salida estructurada con `client.messages.parse` y modelos Pydantic.
- Los textos de usuarios van en etiquetas XML y se tratan como datos (defensa contra *prompt injection*).
- La IA no decide sola: el asesor confirma planes y retroalimentación.

## 6. Endpoints principales

| Método | Ruta | Quién |
|---|---|---|
| POST | `/api/auth/register` · `/login` · `/logout` | Todos |
| GET | `/api/topics` · `/api/topics/{id}` · `/api/topics/filters` | Autenticados |
| POST / PUT | `/api/topics` · `/api/topics/{id}` | Profesor, admin |
| POST | `/api/topics/{id}/close` · `/reopen` | Profesor dueño |
| POST / GET | `/api/applications` · `/api/applications/mine` | Estudiante |
| GET / POST | `/api/applications/received` · `/{id}/review` | Profesor, admin |
| GET | `/api/milestones/tracks` · `/tracks/{id}` | Según rol |
| POST / PUT / DELETE | `/api/milestones` · `/api/milestones/{id}` | Asesor, admin |
| POST | `/api/milestones/{id}/submit` · `/review` | Estudiante · asesor |
| GET / POST | `/api/ai/status` · `/api/ai/*` | Según rol |
| GET / POST | `/api/admin/stats` · `/users` · `/professors` | Admin (stats: todos) |

## 7. Variables de entorno

| Variable | Uso | Por defecto |
|---|---|---|
| `DATABASE_URL` | Base de datos | `sqlite:///./thesis_bank.db` |
| `SECRET_KEY` | Firma de la cookie de sesión | `dev-only-change-me` |
| `COOKIE_SECURE` | `1` en producción (HTTPS) | `0` |
| `SEED_DEMO_DATA` | `0` para iniciar sin datos de demostración | `1` |
| `DEFAULT_PROGRAM` | Programa académico por defecto | `Ingeniería de Software` |
| `FRONTEND_DIR` | Carpeta del front para servirlo en local | — |
| `ANTHROPIC_API_KEY` | Clave de la API de Claude | — |
| `AI_ENABLED` · `AI_MODEL` · `AI_TIMEOUT_SECONDS` | Ajustes de la IA | `1` · `claude-opus-5-5` · `45` |

## 8. Despliegue en Render

1. En https://dashboard.render.com → **New → Blueprint** → elige este repositorio.
2. Render lee `render.yaml` y crea el servicio `banco-proyectos-grado-api` y la base PostgreSQL `banco-proyectos-grado-db`.
3. Pega tu `ANTHROPIC_API_KEY` cuando te la pida (o déjala vacía para usarlo sin IA).
4. Cuando esté **Live**, verifica `https://<tu-servicio>.onrender.com/api/health` → `{"status":"ok"}`.
5. Si la URL es distinta de `banco-proyectos-grado-api.onrender.com`, actualízala en el `vercel.json` del repositorio del front.

Si la base de datos ya existía, al arrancar se agregan solas las columnas nuevas. En el plan gratuito el servicio se duerme tras 15 minutos sin uso y la primera petición tarda cerca de un minuto.
