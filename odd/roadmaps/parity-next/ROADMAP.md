# Roadmap: `parity-next` — corregir lo «hecho pero flojo» y validar antes del corte

- **Slug:** `parity-next`
- **Repo:** `/home/bruno/Code/personal/agent-tts`
- **Rama base:** `main` (código idéntico a `684d16a`; las ramas de la oleada 1 nacen de `main` con el commit de documentación encima)
- **Fleet (`herdr-fleet`):** `parity-next`
- **Worktree root:** `/home/bruno/Code/personal/agent-tts-worktrees/`
- **Política de integración:** `manual-per-milestone` (verificar ≠ integrar; merge solo bajo autorización explícita del operador)
- **Última actualización:** `2026-12-11`
- **Estado:** aprobado por el operador el 2026-12-11 («Aprobar y lanzar la oleada 1»); oleada 1 en curso.

> **Regla Single-Writer:** SOLO la sesión Orquestador (`roadmap`) edita este archivo. Los workers escriben únicamente en su propio `odd/tasks/<hito-slug>.md` dentro de su worktree.

---

## Objetivo y No-Objetivos

- **Objetivo:** cerrar los huecos que dejó la auditoría del 2026-12-11 (`docs/paridad/auditoria-2026-12-11/README.md`): que el teléfono pueda hacer de verdad el uso diario (primer arranque, emparejamiento, avisos, lectura, crew), corregir las carencias fail-closed de seguridad y dejar el corte con herramienta y con una sesión única de validación externa.
- **No-Objetivos:**
  - Advertencia hablada de comandos destructivos (D2), `watch()` de multiplexores (D14), Windows como host (D16), Steer por voz, launchers desde el móvil, canales stable/edge con rollback, POST-16.
  - Restos de diseño de la ficha 04 (`preview-select`, selectores `/resume` de Codex/Muse, tarjeta `unread`, botones ←/→): solo si aparece un diálogo real que hoy no se pueda responder (D8).
  - Diffs en las tarjetas de tool calls (V2 de D13).
  - El corte en vivo (tomar 443 y retirar Collie): lo ejecuta el operador, después de la validación externa.

---

## Contratos transversales e invariantes

1. **C1 — Un solo `static/` a la vez:** las unidades que tocan `hosts/herdr/brain/src/herdr_brain/static/` van en serie (carril S) y repinan `EXPECTED_DIGESTS` en `tests/browser/test_karaoke_harness.py`; solo un worker las posee en cada momento.
2. **C2 — Un solo `server.py` a la vez:** las unidades que tocan `server.py` van en serie (carril B). Las unidades sin `server.py` ni `static/` (carril C) corren en paralelo con `owns` disjuntos.
3. **C3 — Máximo 4 workers simultáneos** (el plan del modelo ha tenido 5 plazas; D6 de `parity-audit`).
4. **C4 — Fail-closed y enmascarado antes de persistir:** ninguna unidad relaja un rechazo existente ni escribe texto sin pasar por `secrets_mask`; todo campo nuevo en un payload es opcional y aditivo.
5. **C5 — Payloads aditivos:** ningún cliente PWA instalado puede romperse por un cambio de contrato (`/state`, `/push/key`, push, crew, `approval_payload`).
6. **C6 — Riesgo alto, commit propio y verificador:** cada unidad que toque auth, dispositivos, auditoría, datos persistidos, contratos o concurrencia va en su propio commit y pasa un verificador independiente antes de `verified`.
7. **C7 — ODD obligatorio:** todo hito `feature|bug` sigue ODD (`odd/tasks/<slug>.md`, RED→GREEN, ~400 líneas por commit de unidad de trabajo) más verificador.
8. **C8 — Sin push, sin reinicio del servicio, sin corte:** salvo autorización expresa del operador.

---

## Tablero de hitos

**Estados válidos:** `backlog` → `ready` → `in_progress` → `in_review` → `verified` → `integrated` | `blocked` | `dropped`
**Tipos válidos:** `feature` | `bug` | `refactor` *(exigen ODD + verificador)* | `research` *(solo lectura)*

T = tamaño · R = riesgo alto (C6). Los hitos de la oleada 1 tienen `owns` disjuntos entre sí.

| ID | Título | Tipo | Estado | Depende de | Zona (`owns`) | T | R | Worker |
|---|---|---|---|---|---|---|---|---|
| **Carril S — `static/`, en serie** | | | | | | | | |
| PN-01 | Primer arranque: estado «bloqueado/sin red» en la cabecera, retroceso del polling ante 403, textos honestos y Ajustes con la identidad primero (la oferta 403 lleva al formulario) · oleada 1 | `bug` | `in_review` | — | `static/{app.js,pairing.js,index.html,settings.js,i18n/*}`, `tests/js/*`, `tests/browser/*` (nuevo), digests | M | — | `pn-first` (`feat/pn-01-first-run` @ `11510ef`); verificador `pn-first-v` |
| PN-05 | Composer y feedback: pista visible de Steer con guarda de pulsación accidental, toast en el fallo del cambio de modelo, extracto del último turno en la fila, barras ≥44 px, entrada de diagnósticos, iconos PNG, barrido i18n | `feature` | `backlog` | PN-01 | `static/{app.js,index.html,dock.js,i18n/*}`, `manifest.webmanifest` + iconos, digests | M | — | — |
| PN-06 | Tarjeta propia de confirmación que reemplaza los 3 `window.confirm` + marcado `destructive_reason` del gate (D12) | `feature` | `backlog` | PN-05 | `static/{app.js,approval.js,confirm.js}`, `approval.py`, tests browser, digests | M | sí | — |
| PN-07 | Lectura: tarjetas tipadas de tool calls V1 (D13) + cargador de scrollback en Terminal (`/screen`) | `feature` | `backlog` | PN-06 | `static/{history.js,app.js,index.html}`, `transcript_readers/`, `reader.py`, digests | M | sí | — |
| PN-08 | Push en la interfaz: salud de suscripciones visible, supresión con la pestaña visible, preferencias por tipo, textos localizados | `feature` | `backlog` | PN-07, PN-10 | `static/{push.js,sw.js}`, `webpush/coordinator.py`, digests | M | — | — |
| PN-09 | Mux y crew en la interfaz: capacidades y explicación en la hoja, hijo caído localizado, `host` en eventos y deep link `?h=` | `feature` | `backlog` | PN-08, PN-11 | `static/{app.js,sw.js,i18n/*}`, digests | M | — | — |
| **Carril B — `server.py`, en serie** | | | | | | | | |
| PN-02 | Auditoría fail-closed: enmascarar el texto de `audit.log`, auditar `devices revoke` y `pair` por CLI, verbo `herdr-brain audit tail` · oleada 1 | `bug` | `integrated` | — | `audit.py`, `pairing_cli.py`, `ops_cli.py`, `bin/herdr-brain`, módulo lector nuevo, `tests/test_audit*`, `tests/test_pairing_cli*` | S | sí | `pn-audit` (`fix/pn-02-audit-trail` @ `65220a5`); verificado por `pn-audit-v`; merge `448d41e` |
| PN-03 | `herdr-brain qr` imprime un QR escaneable (codificador stdlib, fallback `qrencode`) | `feature` | `in_progress` | PN-02 | `ops_qr.py` (nuevo), `ops_cli.py`, `tests/test_cutover.py` | S | — | `pn-qr` (`feat/pn-03-qr`) |
| PN-10 | Un gate abierto produce exactamente un push con botones que funcionan | `feature` | `backlog` | PN-02 | `server.py` (apertura de gates), `webpush/service.py`, `tests/test_webpush_coordinator.py` | M | sí | — |
| PN-11 | Crew y mux en el backend: relevo de eventos peer→lead con `host`, barrido de peers fuera de la petición, versión de protocolo, capacidades en `/state` | `feature` | `backlog` | PN-10 | `crew/**`, `crew_runtime.py`, `watcher.py`, `server.py`, `mux/**` (solo lectura de capacidades), tests | L | sí | — |
| PN-12 | Límite de `/pair` por identidad Tailscale y ventana de verificación de Stop por harness | `bug` | `backlog` | PN-11 | `server.py`, `pairing.py`, `send_receipts.py`, `receipts.js` (solo textos), tests | S | sí | — |
| **Carril C — sin `static/` ni `server.py`, en paralelo** | | | | | | | | |
| PN-04 | Guardias: tmux < 3.7 fail-closed (D3) y Pi fuera del Steer hasta reacreditar (D15) · oleada 1 | `bug` | `integrated` | — | `mux/adapters/tmux.py`, `send_receipts.py`, `tests/test_mux_tmux.py`, `tests/test_send_receipts.py` | S | — | `pn-guards` (`fix/pn-04-guards` @ `185f8f7`); verificado por `pn-guards-v`; merge `ee68779` |
| PN-13 | Diálogos: opciones multi-dígito con receta honesta, footer del menú genérico anclado al final, test del pane fresco sin modelo · oleada 1 | `bug` | `integrated` | — | `dialogs/adapters/claude.py`, `tests/fixtures/dialogs/*`, `tests/test_harness_dialogs.py`, `tests/test_session_routes.py` | S | — | `pn-dialogs` (`fix/pn-13-dialogs` @ `35c3600`); verificado por `pn-dialogs-v`; merge `c16f5e2` |
| PN-14 | Harness de navegador del wizard (390×844) | `feature` | `backlog` | — | `tests/browser/test_wizard_stepper.py` | M | — | — |
| PN-15 | Re-pin en vivo de los 6 fixtures sintéticos de Claude | `bug` | `backlog` | PN-13 + autorización de captura en vivo | `tests/fixtures/dialogs/*`, `provenance.md`, `dialogs/adapters/claude.py` | M | — | — |
| PN-16 | Herramienta de corte: plantilla `launchd` solo con claves válidas, filas de corte en `doctor`, `front-door.json` y `unserve` que no retira lo ajeno | `bug` | `backlog` | PN-03 | `deploy/**`, `doctor.py`, `ops_cli.py`, `tests/test_cutover.py`, `tests/test_doctor*` | M | sí | — |
| PN-17 | Lanzamiento: el reintento retiene el `request_id`, y `oa` se comprueba antes de ofrecer opencode | `bug` | `backlog` | PN-01 | `static/app.js` (solo Nuevo/Retomar), `tools.py`, `session_launcher.py`, digests | S | sí | — |
| PN-19 | Multiselección con 10 o más casillas: receta honesta (hoy reclama `keys=("10",)`; falla cerrado, pero con el 422 mentiroso) | `bug` | `in_progress` | — | `dialogs/adapters/claude.py`, `tests/test_harness_dialogs.py` | S | — | `pn-msel` (`fix/pn-19-multiselect-digits`) |
| **Documentación (lead)** | | | | | | | | |
| PN-18 | Trasladar el registro en vivo de zellij 0.45.1 a `docs/multiplexer-live-probes.md` | `research` | `integrated` | — | `docs/multiplexer-live-probes.md` | S | — | lead (`docs/pn-18-zellij-record` @ `73f96ed`); merge `40d353a` |
| **P2 — en cola tras la validación externa** | | | | | | | | |
| PN-20 | Presets con `shift+tab`, alt+F1–F12; `confirm` en comandos y `danger` en presets | `feature` | `backlog` | PN-06 | `herdr.py`, `operator_config.py`, `dock.js` | M | sí | — |
| PN-21 | Paleta de comandos «/»; cursor de historial por frontera de turno; `feedback.focused` explícito | `feature` | `backlog` | PN-07 | `static/*`, `history_view.py`, `dialogs/model.py` | M | sí | — |
| PN-22 | Fase 1 del particionado de `app.js` (cockpit, rebaño, llamadas al patrón `window.X`) | `refactor` | `backlog` | PN-21 | `static/app.js` + módulos nuevos, digests | L | sí | — |
| **Validación externa y corte (operador)** | | | | | | | | |
| EXT-1 | Sesión en teléfono: emparejamiento por QR, push con deep link, suscripción, aviso retirado al atender | `research` | `backlog` | PN-01, PN-03, PN-08, PN-10 | — | — | — | operador |
| EXT-2 | Crew con dos máquinas reales: gate remoto, evento `blocked` con push, Stop en pane remoto, reacreditar Steer de Pi | `research` | `backlog` | PN-09, PN-11 | — | — | — | operador |
| EXT-3 | macOS: plantilla `launchd` con la clave de GLM presente | `research` | `backlog` | PN-16 | — | — | — | operador |
| EXT-4 | Ensayo de rollback aislado | `research` | `backlog` | PN-16 | — | — | — | operador |
| CORTE | Tomar 443, retirar Collie y desinstalar a los 30 días | — | `backlog` | EXT-1..EXT-4 | — | — | — | operador |

Briefs de los hitos de la oleada 1: `briefs/_COMMON.md` (entorno, método ODD, verificación, gobernanza) y `briefs/PN-01.md`, `PN-02.md`, `PN-04.md`, `PN-13.md`.

---

## Solicitudes al operador

1. **Aprobar el roadmap y lanzar la oleada 1** — hecho el 2026-12-11: aprobado y lanzado.
2. **Commits de los documentos de los roadmaps** — hecho el 2026-12-11: autorizado y aplicado (`docs/paridad/` está fuera de git y no entra).
3. **Reinicio de `herdr-brain.service`** — hecho el 2026-12-11 a las 13:15, con autorización: `/health` responde `status: ok`, `stt: ready`, `tts: ok`; PC-07 está en vivo.
4. **Captura en vivo de Claude Code** para PN-15: necesita una sesión del operador o su autorización explícita. No bloquea la oleada 1.
5. **Sesiones EXT-1..EXT-4:** se agendan cuando sus dependencias estén integradas.
6. **Merge de los hitos verificados** — autorizado el 2026-12-11 («Integrá cada hito verificado»): el lead integra en `main` local cada hito al pasar su verificador, commitea el índice del roadmap, cierra los workers y lanza el siguiente hito del carril sin volver a preguntar. Sin push y sin reinicio del servicio.

---

## Relevo de sesión

- **Estado global:** aprobado; 4/28 integrados (PN-04 `ee68779`, PN-18 `40d353a`, PN-02 `448d41e`, PN-13 `c16f5e2`). En revisión: PN-01. En curso: PN-03, PN-19.
- **Workers activos:** `pn-first-v` (verificador de PN-01), `pn-qr` (PN-03) y `pn-msel` (PN-19). Inactivos a la espera de cierre: `pn-first` (hasta integrar) y `pn-dialogs` (ya integrado; el cierre de flota espera a que la carga baje: horas y archivo ya registrados).
- **Pendiente del operador:** nada urgente; solicitudes 4 y 5 abiertas.
- **Siguiente lote `ready`:** PN-05 al integrar PN-01; PN-16 al integrar PN-03; PN-14 cuando el carril de `static/` esté libre; PN-17 detrás de PN-05 (también toca `static/app.js`).
- **Lead loop:** al llegar cada reporte `done`, verificar (diff, pruebas), lanzar verificador independiente, registrar la revisión verificada, integrar en `main` (autorizado), cerrar workers y lanzar el siguiente del carril.
- **Para retomar en una pestaña nueva:** `Carga la skill roadmap y retoma odd/roadmaps/parity-next/ROADMAP.md` (flota: `init` + `claim` desde la nueva pestaña; luego `herdr-fleet ls parity-next` e `inbox`).

---

## Log de decisiones e integraciones

- **2026-12-11:** Roadmap redactado por el lead a partir de la sección 7 de `docs/paridad/auditoria-2026-12-11/README.md` y de las decisiones D1–D16 de `parity-audit` (D11). Orden según D7: primer arranque y uso diario en el teléfono, seguridad fail-closed, capturas reales, validación externa agrupada. Se agrupan las 43 unidades propuestas en 17 hitos más documentación, organizados en tres carriles con archivos disjuntos (C1–C3). Forecast aproximado: 3.500–5.000 líneas autoradas en los hitos P1 y 2.000 en P2; estrategia de entrega `ask-on-risk`, que se aplica solo al publicar.
- **2026-12-11 — Aprobación del operador:** «Aprobar y lanzar la oleada 1», «Commitear los roadmaps» y «Reiniciá ahora». El lead reinició `herdr-brain.service` (13:15; `/health` ok), commitó los documentos de `parity-audit` y `parity-next`, creó los cuatro worktrees de la oleada 1 sobre `main` y lanzó la flota `parity-next` con PN-01, PN-02, PN-04 y PN-13.
- **2026-12-11 — Kickoffs perdidos:** `pn-audit` y `pn-dialogs` quedaron inactivos con kickoff sin confirmar (el TUI aún arrancaba); el lead reenvió el kickoff con `herdr-fleet send` (ruta del dossier más el token del propio worker) en lugar de relanzar.
- **2026-12-11 — Superficie de PN-04 ampliada (lead):** `pn-guards` pidió tres archivos de tests sin dueño entre los workers activos, consecuencia necesaria de S1 y S2: `tests/test_mux_recipe_keys.py`, `tests/test_server_reply.py` (solo setup: pre-siembra de tmux 3.8) y `tests/test_stop_capabilities.py` (Pi pasa a `can_steer: False`, D15). Aprobado solo para tests, sin tocar código de producción.
- **2026-12-11 — Reanudaciones:** `pn-audit` paró a las 13:21 a mitad de la investigación, sin commits; `pn-first` paró a las 13:37 con S1–S3 en dos commits (`6811b9b`, `4f1f8ad`) y S4 a medias. Ambos reanudados con `herdr-fleet resume-silent --force-silent` y volvieron a `working`.
- **2026-12-11 — PN-04 `in_review`:** rama `fix/pn-04-guards` @ `185f8f7` (5 commits sobre la base, +401/−20, worktree limpio): S1 `f0e8e24`, S2 `da8f21c`, S3 `244b1fc`, ajuste de tests `185f8f7`. El worker reporta unit/API 5487 passed / 0 failed (base 5466) y JS 927; spot check del lead: 166 passed en mux, recibos y capacidades. El worker enmendó su último commit (`7342718` → `185f8f7`) después de reportar. Su propio verificador murió por límite de uso: el lead lanzó `pn-guards-v` con el veredicto pendiente por `S#`.
- **2026-12-11 — PN-18 `verified` (lead):** `docs/multiplexer-live-probes.md` gana la sección fechada «zellij — 2026-12-10, zellij 0.45.1 (parity-close PC-06c, t4-live)» con las celdas medidas (probe, list-panes con `pane_cwd`/`is_plugin`, ruta de escritura, fallos) y conserva el estado anterior como historia. Rama `docs/pn-18-zellij-record` @ `73f96ed` (1 archivo, +25/−1); comprobación estructural del lead. Pendiente de integración con autorización del operador. Sin verificador: es documentación pasiva.
- **2026-12-11 — PN-04 `verified`:** verificador independiente `pn-guards-v`: S1, S2 y S3 MET en `185f8f7` frente a `5e4afa0`; pruebas focales 289 OK; unit/API 5478 passed / 0 failed (9 errores de entorno en el fixture de `tests/test_mux_zellij_live.py`, fuera del alcance de PN-04); JS 927 OK; sin bloqueantes. Aviso aplicado de inmediato: excluir `tests/test_mux_*_live.py` del comando del verificador. `herdr-fleet verify` registró `185f8f7`. El cierre de `pn-guards` y de `pn-guards-v` queda a la espera de la integración: la herramienta bloquea el cierre mientras la rama tenga commits sin fusionar.
- **2026-12-11 — PN-02 `in_review`:** rama `fix/pn-02-audit-trail` @ `65220a5` (7 commits: S1 `64c7d76`, S2 `35ec25e`, S3 `8e5a07b`, S4 `41a5e49`, documento de tarea, README `873d251`, cierre). El worker reporta unit/API 5486 passed y JS 927; spot check del lead: 129 passed en auditoría, lector y pairing. El lead aprobó ampliar la superficie con `hosts/herdr/brain/README.md` (solo la entrada de `audit tail` y la línea de verbos auditados; commit solo de documentación) y ratificó `tests/test_pairing.py`, que no estaba en la lista y no tiene dueño. Sin verificador propio: lanzado `pn-audit-v`.
- **2026-12-11 — Reanudación de `pn-dialogs`:** paró a las 13:44 con S1–S3 en tres commits (`5a1a86f`, `49c5417`, `7c20457`) y T4 pendiente; reanudado con `resume-silent`.
- **2026-12-11 — Autorización de integración (operador):** «Integrá cada hito verificado». El lead integra en `main` local cada hito al pasar su verificador, commitea el índice del roadmap, cierra los workers y lanza el siguiente del carril sin volver a preguntar. Sin push y sin reinicio del servicio.
- **2026-12-11 — PN-04 y PN-18 `integrated`:** merges `ee68779` (PN-04, rama `fix/pn-04-guards` @ `185f8f7`) y `40d353a` (PN-18, rama `docs/pn-18-zellij-record` @ `73f96ed`), ambos sin conflictos; índice del roadmap commiteado en `eecf4e5`; `main` queda 12 commits por delante de `origin`, sin push. `pn-guards-v` cerrado con 0,25 h registradas. Worktree y rama de PN-18 eliminados. **Cierre de `pn-guards` pendiente:** `session-close` agota sus 30 s con la carga del sistema en torno a 70 (hay otras cargas en la máquina además de esta flota); la integración ya está acreditada por ascendencia (`185f8f7` en `main`); se reintenta cuando baje la carga, sin repetir en bucle.
- **2026-12-11 — PN-02 `verified` e `integrated`:** verificador independiente `pn-audit-v`: S1–S4 MET en `65220a5` frente a `5e4afa0` (enmascaramiento con el mismo `mask_text` que usa `sent_log.py:70`, antes de truncar, y un bloque PEM queda en una línea enmascarada; payloads reales `pair.mint` y `device.revoke` con `via: cli` y sin el código acuñado; `audit tail` enmascara la salida y deja el archivo intacto; diferencial byte-idéntico con la base en líneas limpias). Pruebas: 153 focales, unit/API 5463 sin módulos en vivo, JS 927. Sin bloqueantes; avisos: `-n 0` equivale al valor por defecto, y la revocación por HTTP no registra `via` (por diseño). `herdr-fleet verify` registró `65220a5`; merge `448d41e`; `pn-audit` (0,5 h) y `pn-audit-v` (0,25 h) cerrados; worktree y rama eliminados.
- **2026-12-11 — PN-01 y PN-13 `in_review`:** PN-01 `feat/pn-01-first-run` @ `11510ef` (4 commits, 14 archivos, +818/−48; S1–S4 con S5 sin regresión; el worker reporta JS 952, unit/API 5466 y los harness browser en verde); spot check del lead: 101 tests JS en verde. PN-13 `fix/pn-13-dialogs` @ `35c3600` (4 commits, +334/−8; el worker reporta dialogs 245 y unit/API 5471); spot check del lead: 352 passed. Lanzados los verificadores `pn-first-v` y `pn-dialogs-v`.
- **2026-12-11 — PN-03 lanzado:** `pn-qr` en `feat/pn-03-qr` (worktree desde `main` @ `0166987`); brief `briefs/PN-03.md` commiteado.
- **2026-12-11 — Cierres de flota:** con la carga actual `session-close` tarda entre 30 y 42 s y la herramienta de flota lo corta a los 30 s, de modo que el cierre de los workers de escritura falla una y otra vez. El lead ejecutó `session-close` a mano para `pn-guards` y `pn-audit` (0,5 h cada uno, sesiones archivadas) y después el cierre de flota: `pn-audit` cerró completo. **`pn-guards` conserva el cierre de flota pendiente** (pestaña inactiva; worktree y rama presentes aunque ya integrados): se reintenta cuando baje la carga; no es un bloqueo del trabajo. Con la carga en torno a 5 el reintento cerró: `pn-guards` cerrado (pestaña, worktree y rama eliminados). Regla práctica para el resto de la oleada: cerrar workers cuando la carga del sistema esté baja, o ejecutar `session-close` a mano antes del cierre de flota.
- **2026-12-11 — PN-13 `verified` e `integrated`:** verificador independiente `pn-dialogs-v`: S1–S4 MET en `35c3600` frente a `5e4afa0` (la opción 10 del fixture de 11 se responde por recorrido, 9× abajo más Enter, y nunca da el 422; las opciones de un dígito conservan su receta; el menú genérico declina con basura bajo el pie; registro, fixtures y procedencia sin tocar). Pruebas: diálogos y rutas 352 passed, unit/API 5448 sin módulos en vivo. Sin bloqueantes. Aviso convertido en hito: **PN-19**, la multiselección con 10 o más casillas todavía reclama `keys=("10",)`; falla cerrado, pero con el mismo 422 mentiroso. `herdr-fleet verify` registró `35c3600`; merge `c16f5e2`; `pn-dialogs-v` cerrado (0,25 h).
- **2026-12-11 — Cierre de `pn-dialogs` pendiente:** con carga en torno a 25, la invocación de `session-close` dentro de `herdr-fleet close` supera otra vez los 30 s aunque ya no tenga nada que hacer (el lead lo ejecutó a mano: 0,5 h registradas y sesión archivada). Quedan por hacer la pestaña y la limpieza del worktree y la rama; se cierra cuando la flota esté tranquila.
