# Roadmap: Cierre de pendientes post-paridad (`parity-close`)

- **Slug:** `parity-close`
- **Repo:** `/home/bruno/Code/personal/agent-tts`
- **Rama base:** `main` (`ca4342b` + commit de este roadmap)
- **Fleet (`herdr-fleet`):** `parity-close` (owner `w11:p3D`, reclamada 2026-12-10 10:53)
- **Worktree root:** `/home/bruno/Code/personal/agent-tts-worktrees/`
- **Política de integración:** `manual-per-milestone`. Verificar ≠ integrar ≠ publicar. Riesgo bajo/medio con verificador PASS: integración en `main` local autorizada. Riesgo alto (datos, seguridad, contratos, concurrencia, entorno/dependencias o sin tests): autorización del operador hito a hito. Push solo fuera de horario laboral y con «pushea» explícito.
- **Tracker:** misión `tasks` `5c9bb923`.
- **Última actualización:** `2026-12-10`

> **Regla Single-Writer:** SOLO la sesión Orquestador (`roadmap`) edita este archivo. Los workers escriben únicamente en su propio `odd/tasks/<slug>.md` (o informe de `research`) dentro de su rama/worktree.

---

## Objetivo y No-Objetivos

- **Objetivo:** cerrar lo que quedó pendiente tras `parity-post` y su lote 3 (triaje `081034b`, pin Playwright `ca4342b`): fallos e2e en entornos frescos, defectos de pairing y clasificación de `/call/*`, drift de dependencias (`pytest`, `av` yanked), comprobaciones locales T4 del triaje y documentación de cierre.
- **No-Objetivos:**
  - Windows como host, canales stable/edge, launcher/worktrees desde móvil (decididos en `parity-post`).
  - `POST-16` (UI de `/sent`): sigue estacionado (D5).
  - `f03cefeb` PRD-06 streaming LLM+TTS: roadmap aparte con kickoff propio (D6).
  - Validaciones externas T5, QA en teléfono y eval con modelo real: se llevan como `blocked` en el operador.

---

## Contratos transversales e invariantes

*(Heredados de `parity-post` C1–C6, más los propios de este roadmap.)*

1. **C1 — Enmascarado de secretos (`secrets_mask.py`):** salida HTTP/SSE y peticiones LLM se enmascaran ANTES de truncar; nunca persistir ni loguear credenciales.
2. **C2 — Digests PWA:** todo cambio de bytes en `hosts/herdr/brain/src/herdr_brain/static/` (salvo `sw.js`) re-pinea `EXPECTED_DIGESTS` en `tests/browser/test_karaoke_harness.py`. Lo que toca `static/` se serializa. Ningún hito del primer lote tiene `static/` en su zona.
3. **C3 — Tráfico fail-closed en boot:** sin `fetch()` nuevo en el arranque de la PWA sin ruta por defecto en `tests/browser/conftest.py`.
4. **C4 — Suites separadas:** unit/API (`--ignore=tests/browser --ignore=tests/e2e`), browser, e2e y JS (`node --test tests/js/`) en procesos separados desde `hosts/herdr/brain/` con `uv run --extra dev python -m pytest`. La browser completa (~20 min) se lanza detached con log y se espera con `wait-until`.
5. **C5 — Worktrees hermanos:** `/home/bruno/Code/personal/agent-tts-worktrees/<hito>`, nunca `/tmp`; `.codegraph/` propio si se usa.
6. **C6 — Modelo configurado:** workers con el modelo configurado (`zai-coding-plan/glm-5.3-flash` en `opencode`); nunca auto-escalan.
7. **C7 — Venv de `main` intocable:** el venv de `hosts/herdr/brain/.venv` del checkout principal es el que ejecuta `herdr-brain.service`. Ningún worker ejecuta `uv run`/`uv sync`/`pip` en el checkout principal. Suites solo en worktrees. Nada de reiniciar `herdr-brain.service`, tocar `~/.config` ni `~/.dotfiles`.
8. **C8 — SHAs viejos:** `git merge-base --is-ancestor` no prueba «sin integrar» (historial reescrito); usar `git cherry main <sha>` + subject.

---

## Tablero de hitos

**Estados válidos:** `backlog` → `ready` → `in_progress` → `in_review` → `verified` → `integrated` | `blocked` | `dropped`
**Tipos válidos:** `feature` | `bug` | `refactor` *(ODD + verificador independiente)* | `research` *(solo lectura)*

| ID | Título | Tipo | Estado | Depende de | Zona (`owns`) | Rama / Worktree | Worker | ODD / Evidencia |
|---|---|---|---|---|---|---|---|---|
| PC-01 | `e2e-research`: separar carga/timing de diferencia de entorno en los 4 fallos e2e (`c23d3725`) | `research` | `in_progress` | — | solo `odd/roadmaps/parity-close/research/PC-01-e2e.md`; suites en su worktree | `research/pc-01-e2e` · `pc-01-e2e-research` | `e2eres` | informe PC-01 |
| PC-02 | `e2e-fix`: corregir los 4 fallos e2e según PC-01 | `bug` | `backlog` | `PC-01` | `hosts/herdr/brain/tests/e2e/**` (+ código si PC-01 lo justifica) | — | — | `odd/tasks/pc-02-e2e-fix.md` · riesgo según PC-01 |
| PC-03 | `pairing-expiry`: etiqueta de dispositivo caducado reutilizable (`7b824ecd`, ficha 01 L10) | `bug` | `in_progress` | D1 ✅ | `hosts/herdr/brain/src/herdr_brain/pairing.py`, `tests/test_pairing.py`, `tests/test_pairing_api.py` | `fix/pc-03-pairing-expiry` · `pc-03-pairing-expiry` | `pairexp` | `odd/tasks/pc-03-pairing-expiry.md` · **alto (ítem 2)**: integración hito a hito |
| PC-04 | `call-routes`: `POST /call/start` y `/call/end` como escritura (`c049286f`, ficha 01 L12) | `bug` | `in_progress` | D2 ✅ | `hosts/herdr/brain/src/herdr_brain/access.py` (solo `_WRITE_RULES`/`classify` y docstrings), tests de access/security | `fix/pc-04-call-routes` · `pc-04-call-routes` | `callroutes` | `odd/tasks/pc-04-call-routes.md` · **alto (ítems 2, 3)** |
| PC-05 | `deps-dev`: pin exacto de `pytest`, `pytest-playwright`, `coverage` + piso `av>=18.1.1` (`374ce132`) | `refactor` | `backlog` | `PC-01`, D3 ✅, D4 ✅ | `hosts/herdr/brain/pyproject.toml`, `tests/test_dependency_pins.py` | — | — | `odd/tasks/pc-05-deps-dev.md` · **alto (ítem 5)**; upgrade del venv del servicio + reinicio = paso del operador |
| PC-06a | `t4-docs`: marcar 66 `YA_HECHO` y anotar 8 `OBSOLETO` en `docs/paridad/` (`c6fea0c2`) | `research` | `in_progress` | — | `/home/bruno/Code/personal/agent-tts/docs/paridad/**` (checkout principal, excluido de git) + informe `odd/roadmaps/parity-close/research/PC-06a-t4-docs.md` | `docs/pc-06a-t4-docs` · `pc-06a-t4-docs` | `t4docs` | informe PC-06a |
| PC-06b | `t4-checks`: 36 `CHECK_LOCAL` sin sesiones vivas (sin pairing ni `/call/*`); defectos → nuevos PC-xx | `research` | `backlog` | `PC-01` terminado (carga) | informe `PC-06b-t4-checks.md`; suites en su worktree | — | — | informe PC-06b |
| PC-06c | `t4-live`: sondas tmux/zellij live y sesiones desechables de harness | `research` | `blocked` | autorización del operador | informe | — | — | — |
| PC-07 | `single-select`: single-select real Claude Code v2.1.328 con descripciones en fila propia (`02310587`) | `bug` | `blocked` | captura ANSI del operador | `dialogs/adapters/claude.py`, `tests/fixtures/dialogs/claude-single*`, `tests/test_harness_dialogs.py` | — | — | — |
| PC-08 | `docs-close`: nota de baseline en `AGENTS.md` (re-medida) + nota e2e | `refactor` | `backlog` | `PC-02`, `PC-05` | `AGENTS.md` | — | — | `odd/tasks/pc-08-docs-close.md` |

### Bloqueado en el operador

1. Push de `main` (4 commits + commits de roadmap) — fuera de horario y con «pushea».
2. Captura ANSI para PC-07: `herdr agent read <pane-id> --format ansi` con el diálogo visible.
3. QA en teléfono real: `POST-04B` (temas), `POST-06B` (multiselect), `a3580900` (emparejar desde Ajustes + push en vivo), `a898a996` (HT-19 Android + knobs).
4. T5 externas: crew con dos máquinas, macOS `launchd`, rollback y corte.
5. Eval con modelo real `2f71ed37`: autorización de coste.
6. Pasar a done `e1db80cf` y `69c761a9` (ya implementadas en `main`).
7. Sondas live de PC-06c.
8. PC-05: subir `av` a 18.1.1 en el venv del servicio + reinicio de `herdr-brain.service`, fuera de horario.

---

## Decisiones del operador (2026-12-10, «dale» 10:52)

- **D1 (PC-03):** sí, un dispositivo caducado libera su etiqueta: al reemparejar se reemplaza atómicamente la entrada caducada, con auditoría; una etiqueta duplicada de un dispositivo vigente se sigue rechazando.
- **D2 (PC-04):** ambas rutas son escritura; `POST /call/context` sigue como lectura (L4). Condición: test browser con pairing enforced en verde y sin tocar `static/` (si hiciera falta, el worker para y escala por C2).
- **D3 (PC-05):** pin exacto (`==`) de `pytest`, `pytest-playwright` y `coverage`, en versiones que PC-01 pruebe verdes; `uv.lock` sigue sin versionar.
- **D4 (PC-05):** `av>=18.1.1` como piso de runtime del brain (`18.1.0` está yanked en PyPI; `18.1.1` no). El venv del servicio se actualiza fuera de horario con OK explícito del día.
- **D5:** `POST-16` sigue estacionado.
- **D6:** `f03cefeb` (PRD-06) va en roadmap aparte con kickoff propio.

---

## Relevo de sesión

- **Estado global (2026-12-10 10:55 CET):** 0/10 integrados. Primer lote lanzado: PC-01, PC-03, PC-04, PC-06a.
- **Workers activos:** `e2eres` (PC-01), `pairexp` (PC-03), `callroutes` (PC-04), `t4docs` (PC-06a).
- **Pendiente del operador:** lista «Bloqueado en el operador».
- **Siguiente lote `ready`:** PC-02 y PC-05 tras PC-01; PC-06b tras PC-01.
- **Para retomar en una pestaña nueva:** `Carga la skill roadmap y retoma odd/roadmaps/parity-close/ROADMAP.md` (`herdr-fleet init parity-close` + `claim`).

---

## Log de decisiones e integraciones

- **2026-12-10 10:52:** Roadmap inicializado con «dale» del operador. Hitos PC-01..PC-08 y contratos C1..C8 acordados; D1–D6 aceptadas con los defaults del kickoff. Verificado desde disco: `dd4d094`, `1114fe4`, `8cf971c`, `46fc0d0` ancestros de `main`; `feat/stt-prompt-style-toggle` (`5a803b6`) parche-equivalente a `b7ab3d4` (`git cherry`: `-`) → rama local eliminada. La PWA llama a `/call/start` y `/call/end` con `readFetch` (`app.js:10365`, `:10399`), mismo bearer que `writeFetch` (`:7570`, `:7581`). `av 18.1.0` en el `uv.lock` local de `main` (yanked). En el momento del kickoff había otras flotas activas en la máquina (`cp-alpha2`, `cp-ops-1209`), relevante para PC-01.
