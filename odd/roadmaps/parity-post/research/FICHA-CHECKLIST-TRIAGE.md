# Triage de casillas sin marcar: paridad, voice-stack y PRDs

- **Fecha:** 2026-12-09 (19:03 CET)
- **Base:** `main` @ `b7ab3d4`
- **Método:** `rg -n -- '- \[ \]'` sobre `docs/paridad/` (checkout principal, no versionado en git), `docs/voice-stack/`, `docs/prds/`, `hosts/herdr/brain/docs` y `docs/ESTADO-Y-PENDIENTES.md`. Total: **148 casillas sin marcar en 34 ficheros** (126 paridad + 10 voice-stack + 12 PRDs; 0 en brain/docs y ESTADO-Y-PENDIENTES). Se rastrearon además otros formatos (`☐`, `[x]` ya marcadas, tablas y numeradas): no existe ninguna casilla sin marcar fuera del formato `- [ ]`.
- **Nota de método (rev. 2):** los SHA previos a las reescrituras de historial (`commit-hours-audit`) no son ancestros de `main` aunque su contenido sí esté integrado. Se comprobó `git merge-base --is-ancestor` para cada SHA citado; los 21 no-ancestros se verificaron parche-equivalentes con `git cherry main <sha>` (0 líneas `+` en todos) más búsqueda del subject en `main`. Ninguna clasificación descansa en ancestry como única evidencia.
- **Regla de lectura de esta clasificación:** `YA_HECHO` = implementado o ya verificado en `main`, solo faltaba marcar. `CHECK_LOCAL` = comprobación ejecutable ahora en esta máquina y aislada; se da comando y resultado esperado (NO se ha ejecutado). `EXTERNO` = necesita teléfono real, segunda máquina, macOS, servicio en producción o autorización explícita. `OBSOLETO` = ya no aplica (pospuesto/descartado por decisión del operador, superado por otro trabajo o documento desactualizado). `INCLARO` = la evidencia disponible no alcanza.

## Resumen

**Por categoría:**

| Categoría | Casillas |
|---|---|
| `YA_HECHO` | 66 |
| `CHECK_LOCAL` | 36 |
| `EXTERNO` | 35 |
| `OBSOLETO` | 8 |
| `INCLARO` | 3 |
| **Total** | **148** |

**Por documento de origen:**

| Documento | Casillas | YA_HECHO | CHECK_LOCAL | EXTERNO | OBSOLETO | INCLARO |
|---|---|---|---|---|---|---|
| docs/paridad/ROADMAP.md | 17 | 6 | 4 | 6 | 1 | 0 |
| 01-autenticacion-y-dispositivos | 6 | 2 | 3 | 1 | 0 | 0 |
| 02-registro-de-auditoria | 4 | 4 | 0 | 0 | 0 | 0 |
| 03-guard-de-comandos-destructivos | 4 | 2 | 1 | 0 | 0 | 1 |
| 04-dialogos-y-teclado-por-harness | 2 | 2 | 0 | 0 | 0 | 0 |
| 05-vista-terminal-e-historial | 1 | 0 | 1 | 0 | 0 | 0 |
| 06-respuestas-rapidas-comandos-y-launchers | 2 | 0 | 1 | 0 | 1 | 0 |
| 07-multiplexores-tmux-zellij | 15 | 8 | 6 | 0 | 0 | 1 |
| 08-web-push-y-avisos | 4 | 1 | 2 | 1 | 0 | 0 |
| 09-pwa-offline-e-idiomas | 3 | 0 | 2 | 1 | 0 | 0 |
| 10-federacion-multi-maquina | 4 | 2 | 1 | 1 | 0 | 0 |
| 11-migracion-y-corte | 4 | 0 | 1 | 3 | 0 | 0 |
| 12-delta-referencia-1.24.2 | 4 | 0 | 4 | 0 | 0 | 0 |
| 14-sesiones-nuevas-y-retomar | 5 | 4 | 1 | 0 | 0 | 0 |
| 15-modelos-y-contexto | 4 | 0 | 2 | 1 | 0 | 1 |
| 16-envios-stop-y-steer | 5 | 2 | 1 | 2 | 0 | 0 |
| fases-posteriores/ (14 ficheros) | 42 | 31 | 3 | 3 | 5 | 0 |
| voice-stack/MANUAL-TESTS.md | 5 | 0 | 0 | 5 | 0 | 0 |
| voice-stack/EXECUTION.md | 5 | 0 | 0 | 5 | 0 | 0 |
| prds/herdr-brain-on-demand-context.md | 7 | 2 | 3 | 1 | 1 | 0 |
| prds/herdr-brain-karaoke-fragments.md | 5 | 0 | 0 | 5 | 0 | 0 |

**Lectura principal:** 66 casillas (45 %) solo estaban sin marcar: el trabajo aterrizó en `main` después de que las fichas se escribieran (unidades W2 de noviembre y la iniciativa `parity-post` del 26-11 al 09-12, con verificador independiente en cada hito). 35 son validaciones físicas/externas reales (teléfono, dos máquinas, macOS, evaluación con modelo real) que alimentan T5. 38 son comprobaciones locales ejecutables ahora (alimentan T4). Solo 3 casillas quedan en `INCLARO` y 8 en `OBSOLETO`.

## Inventario y clasificación

### docs/paridad/ROADMAP.md (17)

| Línea | Texto | Clase | Evidencia | Acción |
|---|---|---|---|---|
| 79 | F7f: multiplexores simultáneos, respuestas y selector de sesiones entregados en `feat/parity-f7-close` (`6d33868`), sin integrar. … | OBSOLETO | El contenido F7f aterrizó en `main` por otra vía: paquete `mux/` completo (`mux/composite.py`, `adapters/`, tests `test_mux_*.py`) vía merges `653c278` (tmux-integrity), `707f4d8` (w2-mux), `f518bb2` (w2-muxfu); además todo el linaje F7f es parche-equivalente en `main` (`git cherry main 6d33868`: 0 `+`/57; `6d33868` es SHA pre-rewrite). Texto de la casilla desactualizado. | Marcar como superada al actualizar la ficha. |
| 80 | Reproducir los hallazgos críticos en pruebas aisladas y validar el resultado posterior a F7. | YA_HECHO | Correcciones + pruebas aisladas integradas: `ae1fb25`, `3ed2f30` («prove byte-exact delivery»), `9b61acb`, `12f5d01`, `350fa9a`; suites `tests/test_mux_*.py` en `main`. | Marcar. |
| 81 | Validar push en dispositivo, crew con dos máquinas, enlace ntfy, QR, rollback y macOS según [11](11-migracion-y-corte.md). | EXTERNO | Igual que ficha 11 y operativo L327-331; nada ejecutable sin teléfono/segunda máquina/macOS. | Agrupar en T5. |
| 314 | T1 · S1 Stop/Steer por harness | CHECK_LOCAL | Stop con motivo `dialog_open` integrado (`492a9c1` en `main`; `84de350`/`67b0be1` son sus SHA pre-rewrite, parche-equivalentes); steer crew con tests (`6eb1aaf`, `e0f0902`); falta acreditar recetas en vivo por harness. | Sondas aisladas por harness (ver plan T4). |
| 315 | T2 · S2 Hermes y Cursor | YA_HECHO | Adaptadores `dialogs/adapters/hermes.py` y `cursor.py` en `main`; tests `tests/test_harness_dialogs.py`, `tests/test_transcript_readers_new_harnesses.py`. | Marcar. |
| 316 | T3 · S3 permisos de Claude por hook | YA_HECHO | `POST /hook/permissions/[^/]+/answer` en `_WRITE_RULES` con comentario «parity-f7e S3» (`access.py:231-234`); `GET /hook/permissions` lectura. | Marcar. |
| 317 | T4 · verificador independiente | CHECK_LOCAL | No hay acta de verificador de la unidad F7e; las suites sí están verdes en integraciones posteriores (C4 5291 passed, 2026-12-08). | Reejecutar suites de diálogos como verificación equivalente. |
| 320 | T1 · S1 multiplexor compuesto | YA_HECHO | `mux/composite.py` + `tests/test_mux_composite.py` en `main`. | Marcar. |
| 321 | T2 · S2 respuestas verificadas en tmux y zellij | YA_HECHO | `tests/test_mux_tmux.py`, `tests/test_mux_zellij.py` en `main`; envío verificado en aislado (`3ed2f30`, `12f5d01`, `350fa9a`). | Marcar. |
| 322 | T3 · S3 sondeos en vivo | CHECK_LOCAL | Tests en vivo existen: `tests/test_mux_tmux_live.py`, `tests/test_mux_zellij_live.py`. El 27-11 fallaban por shim roto de `zellij` en `mise` (log del roadmap parity-post). | `uv run --extra dev python -m pytest tests/test_mux_tmux_live.py tests/test_mux_zellij_live.py`; esperado verde con tmux 3.8 y zellij 0.45.1 operativos. |
| 323 | T4 · S4 conmutador de sesiones | YA_HECHO | Conmutador de workspace/sesión desde PWA: `c282acf`; selector en cabecera y hoja (`static/app.js:942`, `:1111`), cambio por voz (`app.js:2727`); `tests/js/spaces-switch.test.js`. | Marcar. |
| 324 | T5 · verificador independiente | CHECK_LOCAL | Sin acta de verificador F7f; suites mux verdes en C4 (5291, 2026-12-08). | Reejecutar `pytest tests/test_mux_composite.py tests/test_mux_contract.py tests/test_mux_keys.py tests/test_mux_registry.py tests/test_mux_tmux.py tests/test_mux_zellij.py`. |
| 327 | Re-suscribir dispositivos al push de brain | EXTERNO | Requiere teléfono real; estado actual de suscripciones sin verificar en vivo (ficha 08 L8). | T5, autorización de teléfono. |
| 328 | Corregir `WEB_URL` del tts-plugin y probar el deep link | EXTERNO | `WEB_URL` configurable en plugin (`bin/herdr-tts:304,471`); el valor vigente vive en el entorno del operador y la prueba del deep link necesita el teléfono. | T5; revisar valor configurado al autorizar. |
| 329 | Validar crew con dos máquinas | EXTERNO | Igual que ficha 10 L11. | T5. |
| 330 | Ensayar rollback | EXTERNO | Corte/migración: requiere autorización y entorno controlado (ficha 11 L8). | T5. |
| 331 | `unserve` de la referencia y desinstalar a los 30 días | EXTERNO | `unserve` existe (`ops_cli.py:771`); es decisión del operador con ventana temporal de 30 días. | T5, decisión + fecha. |

### 01-autenticacion-y-dispositivos.md (6)

| Línea | Texto | Clase | Evidencia | Acción |
|---|---|---|---|---|
| 9 | Contrastar la recuperación de registro corrupto: … **Decisión del operador (22-11-2026): O2** … En curso en `parity-w2:pairing` (`feat/parity-w2-pairing`). | YA_HECHO | Entregado e integrado: `a307846` (backup de registro corrupto) + `ef2c5eb` (`devices restore`), merge `d749c48`; CLI `herdr-brain devices {list|revoke|restore}` (`bin/herdr-brain:778`); tests `tests/test_pairing.py`, `tests/test_pairing_api.py`. | Marcar. |
| 10 | Verificar reemparejamiento con la misma etiqueta de un dispositivo caducado: `add_device` rechaza etiquetas duplicadas sin comprobar caducidad (`pairing.py:339-350`). | CHECK_LOCAL | Defecto confirmado AÚN presente en `main`: `pairing.py:380-381` rechaza cualquier etiqueta duplicada sin mirar `expiresAt` (`device_expired` existe en `pairing.py:370` pero no se usa ahí). | Reproducir con test unitario y decidir arreglo (una línea: excluir caducados del chequeo); ver Hallazgos. |
| 11 | Revisar revocación de suscripción push y purga local: [ficha](fases-posteriores/14-purga-dispositivo.md). | YA_HECHO | POST-11 integrado (`6ef9df0`), verificador PASS (poda push, 403 `purge:true`), validación en vivo 2026-12-08 (log roadmap parity-post). | Marcar. |
| 12 | Contrastar la clasificación de `/call/start`, `/call/end` y `/calls/resume` como lecturas pese a sus efectos… | CHECK_LOCAL | Contraste estático hecho en este triaje: siguen fuera de `_WRITE_RULES` (`access.py:223-260`); son POST en `server.py:2412,2427`. El hallazgo del auditor sigue en pie en `main`. | Decidir producto: reclasificar como escritura o documentar por qué quedan como lectura; ver Hallazgos. |
| 13 | Revisar QR, caracteres de control en etiquetas, expiraciones inválidas, auditoría de 429 y documentación de rutas de escritura. | CHECK_LOCAL | `herdr-brain qr` existe (`ops_cli.py:774`); expiraciones inválidas destruyen el claim (`pairing.py:326-339`); reglas de escritura documentadas inline en `access.py`. Falta confirmar 429/4xx auditado y caracteres de control en etiquetas. | `pytest tests/test_pairing.py tests/test_pairing_api.py` + revisar casos de etiqueta hostil; esperado verde con huecos menores documentados. |
| 14 | Validar emparejamiento por QR y revocación en dispositivos reales sin exponer credenciales. | EXTERNO | Teléfono real; tarea abierta `a3580900` (emparejar desde Ajustes + push en vivo). | T5. |

### 02-registro-de-auditoria.md (4)

| Línea | Texto | Clase | Evidencia | Acción |
|---|---|---|---|---|
| 8 | Auditar en el peer las escrituras de crew; el auditor no encontró registros en `_h_reply`, `_h_keys` y `_h_dialog_answer` (`server.py:4828-4857`). | YA_HECHO | Audits de crew integrados: `41518de` («thread the /ask device into voice audits and audit crew_call failures»), `41500ae` (fallos de transporte GateRouter); `audit.py:56` documenta intentos fallidos de crew; handlers crew registran `audit_log.record` con `audit_device(request)`. | Marcar. |
| 9 | Auditar las respuestas de diálogos por voz/LLM y la revocación desde CLI… | YA_HECHO | Atribución de voz en `audit.py:55` + `41518de`; revocación por CLI y API audita y purga (POST-11, verificador PASS; write rule `POST /devices/revoke` en `access.py:242`). | Marcar. |
| 10 | Comprobar atribución de respuestas del hook y registro de intentos fallidos de crew. | YA_HECHO | `audit.py:56` («The failed-crew-attempt…») + `41500ae`/`41518de`. | Marcar. |
| 11 | Mantener la evidencia sin contenido sensible y comparar el registro de líneas enviadas por separado: [ficha](fases-posteriores/13-lineas-enviadas.md). | YA_HECHO | Enmascarado C1 en seams de salida (contrato vigente en AGENTS.md; probes de POST-13A); registro de líneas enviadas separado entregado por POST-14 (`sent_log.py`, `GET/DELETE /sent`, retención 7 días). | Marcar. |

### 03-guard-de-comandos-destructivos.md (4)

| Línea | Texto | Clase | Evidencia | Acción |
|---|---|---|---|---|
| 9 | Ejecutar las pruebas browser: el auditor no disponía de Chromium de Playwright. | YA_HECHO | Suite browser completa verde en este entorno: 469/469 (2026-11-24, `odd/tasks/parity-pending-tests.md` L8); el harness karaoke cubre la confirmación destructiva (`tests/browser/test_karaoke_harness.py:22`). | Marcar. |
| 10 | Automatizar la comprobación de equivalencia entre analizadores y revisar el digest de `destructive.js` en el harness PWA. | CHECK_LOCAL | Digest YA pineado: `EXPECTED_DIGESTS["/destructive.js"]` en `test_karaoke_harness.py:242`. La equivalencia entre analizadores (JS vs Python) no aparece automatizada en `tests/test_dialog_guard.py`. | Añadir/echecuar test de equivalencia de analizadores; digest verificarlo con la suite karaoke (12/12). |
| 11 | Revisar el texto para redirecciones a rutas absolutas y los motivos bajo locale inglés. | YA_HECHO | Detección de redirección con ruta absoluta en `static/destructive.js` (`redirect-system-path`, reglas `>`/`>>`/`word>/absolute/path`, líneas 110-203); motivo localizado en `i18n/en.js:74` y `i18n/es.js:74` (`reply.destructive_confirm`). | Marcar. |
| 12 | Decidir por separado la advertencia hablada, anteriormente diferida. | INCLARO | Sin evidencia de implementación ni de decisión posterior en `main`; la tabla de estado (25-11) la mantiene pendiente. Falta la decisión explícita del operador. | Preguntar al operador: ¿se implementa la advertencia hablada o se archiva la casilla? |

### 04-dialogos-y-teclado-por-harness.md (2)

| Línea | Texto | Clase | Evidencia | Acción |
|---|---|---|---|---|
| 10 | Sustituir o contrastar fixtures sintéticos de Claude con capturas reales; documentar límites de Pi, Hermes y Cursor. | YA_HECHO | POST-06: captura real `claude-multi.txt` v2.1.328 re-pineada y soporte multiselect real (`a71c754`, SHA pre-rewrite parche-equivalente en `main` [0 `+`/5], verificador PASS S1-S8); POST-06B sincroniza marcas en PWA (`f2d8c6d`). Pi sin evidencia de captura (documentado en el log del roadmap paridad: «Pi queda unread por evidencia»); Hermes y Cursor con adaptadores y tests propios. | Marcar; los límites de Pi quedan documentados por esa vía. |
| 11 | Verificar comportamiento visual completo en navegador y permisos retenidos por hook sin alterar la configuración real del operador. | YA_HECHO | Suite browser verde 469/469 (L8 de parity-pending-tests); diálogos con tests browser propios (`test_dialog_buttons` 11/11, `test_voice_dialog_browser` 3/3 en la integración POST-06B, 09-12); permisos por hook con ruta GET lectura + POST escritura en `access.py`. | Marcar. |

### 05-vista-terminal-e-historial.md (1)

| Línea | Texto | Clase | Evidencia | Acción |
|---|---|---|---|---|
| 11 | Comparar presentación estructurada de tool calls y cobertura de OpenClaw con la referencia. | CHECK_LOCAL | Brain no renderiza tool calls estructurados: sin coincidencias de `tool_use|toolCall` en `static/history.js` ni `static/app.js`. La fuente de la referencia está disponible localmente (`~/.config/herdr/plugins/github/herdr.collie-1edf0e1e987e/`). | Comparación de lectura contra el fuente de Collie; resultado esperado: brecha confirmada → decidir si se implementa (nueva tarea). |

### 06-respuestas-rapidas-comandos-y-launchers.md (2)

| Línea | Texto | Clase | Evidencia | Acción |
|---|---|---|---|---|
| 9 | Comparar límites y teclas de presets, búsqueda en la paleta, comandos nativos y comportamiento de `no_prompts`. | CHECK_LOCAL | Presets y lanzamientos con write rules documentadas (`POST /operator/(launch|preset)`, `access.py`) y tests `test_operator_routes.py`/`test_operator_config.py`; paleta y audición de voces con binds (RECONCILIATION-PLAN R2). Comparativa fina contra Collie pendiente (fuente local disponible). | Comparación de lectura + `pytest tests/test_operator_routes.py tests/test_operator_config.py`; esperado: diferencias puntuales documentadas. |
| 11 | Comparar creación y gestión de launchers desde móvil: ver también [sesiones](14-sesiones-nuevas-y-retomar.md) y [fases posteriores](13-fases-posteriores.md). | OBSOLETO | Pospuesto explícitamente por el operador: «Launcher y creación de worktrees desde móvil (§4): pospuesto explícitamente» (No-Objetivos, `odd/roadmaps/parity-post/ROADMAP.md`). Reabrible a petición. | Archivar salvo decisión contraria. |

### 07-multiplexores-tmux-zellij.md (15)

| Línea | Texto | Clase | Evidencia | Acción |
|---|---|---|---|---|
| 7 | Ver simultáneamente panes de Herdr, tmux y zellij sin romper identidades existentes. | YA_HECHO | Puerto mux compuesto en `main`: `mux/composite.py`, adaptadores herdr/tmux/zellij, `tests/test_mux_composite.py`, `test_mux_contract.py`. | Marcar. |
| 8 | Enviar y comprobar respuestas en tmux y zellij con pruebas aisladas. | YA_HECHO | Envío verificado en aislado: `3ed2f30` (byte-exact), `12f5d01` (zellij I/O en sesiones aisladas), `350fa9a` (zellij send_keys verifica pane); suites `test_mux_tmux.py`/`test_mux_zellij.py`. | Marcar. |
| 9 | Cambiar de sesión del multiplexor desde la PWA. | YA_HECHO | `c282acf` (cambio de workspace activo desde PWA) + selectores de espacio/sesión en `app.js:942,1111` y conmutación por voz `app.js:2727`. | Marcar. |
| 10 | Reproducir en vivo con tmux y zellij; zellij no estaba instalado cuando comenzó la auditoría. | CHECK_LOCAL | zellij 0.45.1 instalado vía mise (ficha, 22-11); tests en vivo en `main` (`test_mux_tmux_live.py`, `test_mux_zellij_live.py`); el 27-11 el shim de zellij en mise estaba roto (log roadmap parity-post). | Ejecutar los dos ficheros live; esperado verde con los binarios actuales. |
| 11 | Contrastar y corregir la pérdida silenciosa del `;` final en envíos tmux y el cambio de foco al crear pestaña… | YA_HECHO | Corregido y probado: `3ed2f30` (entrega byte-exacta) + `ae1fb25` (bytes exactos de prompt, foco de pestaña intacto) + `9b61acb` (foco exige cliente real); merge `653c278`. | Marcar. |
| 12 | Revisar la guarda para versiones antiguas de tmux, el mapeo de `pane_cwd` y panes plugin en zellij y los errores de desconexión. | CHECK_LOCAL | Errores de desconexión corregidos (`b360eff`, `999eb76`); `pane_cwd`/plugins de zellij tratados en `12f5d01`/`350fa9a`. La guarda de tmux <3.7 (SEGFAULT `window-size manual`, tmux #4849) no aparece en `mux/adapters/tmux.py` (sin matches de `3.7|MIN_TMUX`): decisión aún abierta. | Decidir la guarda de tmux <3.7 (aquí hay tmux 3.8; el riesgo es documental/prospectivo); el resto, marcar. |
| 13 | Comprobar capacidades y sondeos expuestos en runtime y comportamiento de `watch`; el auditor informa que no están conectados o implementados. | CHECK_LOCAL | Capacidades declaradas en `mux/capabilities.py` y sondas `MuxProbe` (`tmux.py:143-168`: el servidor manda, `-V` no basta). `watch()` NO está armado y está documentado como decisión: «No watcher is armed in this port» (`mux/adapters/tmux.py:112-134`). | Verificar exposición en runtime (`GET /state`) y decidir si `watch` se implementa o queda rechazo honesto; ver Hallazgos. |
| 21 | Contrastar el caso de `;` final y el cambio de foco sobre esta rama: `_submit_line` todavía usa `send-keys -l` y `create_tab` `new-window` sin `-d`… | YA_HECHO | El contraste se hizo y derivó en corrección integrada (`653c278`); la lectura estática de la casilla quedó superada por los commits `3ed2f30`/`ae1fb25`. | Marcar. |
| 22 | Contrastar el formato real de zellij, incluidos `pane_cwd` y `is_plugin`: zellij no estaba instalado y la validación real sigue pendiente. | CHECK_LOCAL | zellij instalado (22-11) y validación integrada: `12f5d01` + `350fa9a` contra `test_mux_zellij_live.py`; pero el 27-11 los tests live daban 1 fail + 9 errors por el shim de mise. | Reejecutar `test_mux_zellij_live.py`; esperado verde hoy. |
| 24 | Validar la selección de espacios sin actuar sobre sesiones reales hasta contar con autorización. | YA_HECHO | Validación en aislado hecha: `tests/js/spaces-switch.test.js` + `test_mux_composite.py`; el conmutador nunca toca sesiones reales sin pasar por el puerto. | Marcar. |
| 25 | Revisar el resultado final frente a F7b–F7g y aceptar las pruebas manuales pendientes antes de declarar F7 cerrada. | CHECK_LOCAL | Todo el contenido F7 está en `main` con suites verdes; falta el acto formal de revisión/cierre (la tabla de estado del 25-11 aún dice «zellij real y decisiones pendientes»). | Revisión final: suites mux + live + las 3 decisiones abiertas (guarda <3.7, watch, cierre F7); luego declarar cerrada. |
| 31 | **Integridad de texto:** el auditor reprodujo que un `;` final desaparece al enviar por `send-keys -l`… | YA_HECHO | Corregido con unidad separada: `3ed2f30` («prove byte-exact delivery») + `ae1fb25`; pruebas de mordida y regresiones en `main`. | Marcar. |
| 32 | **Foco:** el auditor reprodujo que `new-window` sin `-d` cambia la ventana activa… | YA_HECHO | Corregido: `ae1fb25` (foco de pestaña intacto) + `9b61acb` (foco exige cliente real, no de control). | Marcar. |
| 33 | **Zellij:** la simulación con forma de referencia indicó `cwd` vacío, panes plugin visibles y clasificación incorrecta de errores; sigue sin reproducción real porque zellij no está instalado. | CHECK_LOCAL | La premisa cambió: zellij 0.45.1 instalado y reproducciones reales integradas (`12f5d01`, `350fa9a`, `b360eff`, `999eb76`). | Reejecutar tests live; esperado verde; luego marcar. |
| 34 | **Decisiones separadas:** evaluar la guarda de tmux anterior a 3.7 (sigue abierta) y si se quiere admitir `send_text`. **`send_text` decidido el 22-11-2026: «Admitir»**… | INCLARO | `send_text` resuelto e implementado (`6487398`); la guarda de tmux <3.7 sigue sin decisión ni código (sin matches en `mux/adapters/tmux.py`). Falta la decisión del operador sobre la guarda. | Decidir: ¿guarda explícita para tmux <3.7 o rechazo documentado? |

### 08-web-push-y-avisos.md (4)

| Línea | Texto | Clase | Evidencia | Acción |
|---|---|---|---|---|
| 8 | Suscribir un dispositivo y demostrar entrega y deep link reales; no se ha verificado el estado actual de suscripciones. | EXTERNO | Requiere teléfono; coincide con tarea `a3580900` (contador cache-warn honesto + deep link al tocar la notificación). | T5. |
| 9 | Comprobar el circuito completo de acciones de gate: el auditor no encontró `gate_id` conectado al coordinador. | YA_HECHO | Approval-gate implementado con tests (RECONCILIATION-PLAN R1.4); CLI `herdr-brain sdk approval-current/approval-action` (`ops_cli.py:805,808`); write rules `/approval/...` y `PATCH /approval` en `access.py`; POST-05 verificó coexistencia `approval_token`/AC8 en vivo. | Marcar. |
| 10 | Comparar `push forget`, supresión con pestaña visible, preferencias por tipo, snooze y convivencia con ntfy. | CHECK_LOCAL | Sin `forget`/`snooze`/supresión por pestaña visible en `static/push.js` ni `webpush/` (solo subscribe/unsubscribe/test + poda al revocar). Fuente de Collie disponible localmente. | Comparación de lectura; resultado esperado: capacidades ausentes → decidir si entran en backlog. |
| 11 | Evaluar la diferencia entre cachewarn heurístico y la lógica de Collie; revisar concurrencia del store. | CHECK_LOCAL | Payload honesto de cache-warn implementado y pineado por tests: `webpush/coordinator.py:129-143` (`kind: "cache-warn"`); la validación en vivo queda en T5 (tarea `a3580900`). | Comparar lógica vs Collie + revisar tests de concurrencia del store de suscripciones; esperado: sin doble envío ni carrera. |

### 09-pwa-offline-e-idiomas.md (3)

| Línea | Texto | Clase | Evidencia | Acción |
|---|---|---|---|---|
| 9 | Réplica offline del chat: el auditor indica que Collie usa IndexedDB y Brain conserva solo el shell. | CHECK_LOCAL | Sin `indexedDB` en `static/*.js` (sin matches); el SW precachea solo `SHELL_ASSETS` (W2-T8; `ceae02f` es SHA pre-rewrite parche-equivalente en `main` [0 `+`/80]). Brecha confirmada; es trabajo de producto, no una verificación. | Decidir si la réplica offline entra en backlog; si no, archivar la casilla. |
| 10 | Comparar catálogo de idiomas: Brain ofrece español e inglés frente a los 12 idiomas informados en la referencia. | CHECK_LOCAL | `static/i18n/` contiene solo `en.js` y `es.js`. Brecha estructural confirmada. | Decisión de producto: ¿ampliar catálogo o aceptar 2 idiomas? |
| 11 | Comprobar iconos instalables, textos no traducidos y cachés tras una sesión completa. | EXTERNO | Manifest con icono SVG any/maskable (ficha); los textos no traducidos por 403 de pairing se corrigieron (`fa11014`, exención GET i18n) — re-verificado en la L5/L6 de parity-pending-tests; «tras una sesión completa» exige el teléfono. | T5 (sesión completa en dispositivo). |

### 10-federacion-multi-maquina.md (4)

| Línea | Texto | Clase | Evidencia | Acción |
|---|---|---|---|---|
| 8 | Corregir y reproducir en navegador el desajuste del herd federado: el endpoint devuelve `{panes, peers}` y la PWA pasa el objeto a `renderHerd`, que acepta solo arrays… | YA_HECHO | Corregido en `main`: `renderHerd(herd, peers)` (`app.js:2490`) y el consumidor pasa `herd.panes, herd.peers || []` (`app.js:6286`); matching herd consciente del host (`6f016bf`). | Marcar. |
| 9 | Comprobar destino de envíos por voz a panes remotos; el auditor informa fallback local silencioso que requiere reproducción aislada. | YA_HECHO | Reproducciones aisladas integradas como regresiones: `tests/test_crew_voice_routing.py` + `tests/test_crew_integration.py`; guardas de voz de crew robustecidas (`6f016bf`, «herd matching stays host-aware», bloqueantes de verificador corregidos). | Marcar. |
| 10 | Verificar propagación de eventos/push con host, negociación de versión y rotación de secretos frente a Collie. | CHECK_LOCAL | Protocolo crew propio en `main`; el contrato de referencia está en `CREW_PROTOCOL.md` del plugin Collie (local). Sin prueba de dos máquinas (eso es L11). | Comparación de lectura del protocolo vs `CREW_PROTOCOL.md`; documentar diferencias (versión, secretos). |
| 11 | Validar el flujo completo con dos máquinas reales bajo autorización explícita. | EXTERNO | Requiere segunda máquina + autorización (coincide con tarea `c6fea0c2`). | T5. |

### 11-migracion-y-corte.md (4)

| Línea | Texto | Clase | Evidencia | Acción |
|---|---|---|---|---|
| 8 | Verificar QR, re-suscripción push, deep link ntfy y rollback en los dispositivos reales. | EXTERNO | Teléfono real; `qr`/`unserve` existen como CLI. | T5. |
| 9 | Confirmar la plantilla `launchd` en macOS: el auditor cuestiona `EnvironmentVariablesFile`; no hay reproducción en Mac real. | EXTERNO | Sin Mac disponible; plantilla por confirmar. | T5 (o decidir descartar soporte macOS). |
| 10 | Comparar las comprobaciones de `doctor` del plugin y el manejo de la raíz HTTPS con la referencia. | CHECK_LOCAL | `herdr-tts doctor` existe (`bin/herdr-tts:205,213`, `--json` en `:9023`); fuente de Collie disponible localmente. | Ejecutar `herdr-tts doctor --json` + comparación de lectura con el doctor de Collie; esperado: diferencias documentadas. |
| 11 | Documentar retirada y desinstalación solo cuando se autoricen y se cumplan sus condiciones. | EXTERNO | La propia casilla exige autorización; `unserve` disponible; ventana de 30 días (casilla ROADMAP L331). | T5, decisión del operador. |

### 12-delta-referencia-1.24.2.md (4)

| Línea | Texto | Clase | Evidencia | Acción |
|---|---|---|---|---|
| 8 | Incorporar y resolver diferencias en archivos/git, réplica offline, tool calls, registro de envíos, métricas, cuotas y reportes; ver [13](13-fases-posteriores.md). | CHECK_LOCAL | Varios subitems entregados desde la auditoría: archivos/git (`32b6c4e` + UI PWA `app.js:5126-5359`), registro de envíos (POST-14), cuotas (POST-02/08), reportes (POST-13A/B). Siguen abiertos: réplica offline, tool calls estructurados, métricas (sin evidencia de implementación). | Re-auditoría delta de lectura; esperado: quedan 3 subitems → convertir en decisiones/tareas. |
| 9 | Completar las comprobaciones de entrega, Stop/Steer y seguimiento: [16](16-envios-stop-y-steer.md). | CHECK_LOCAL | Depende de las casillas de la ficha 16: crew steer/recibos integrados (`6eb1aaf`), stop-dialog (`84de350`); falta acreditar por harness en aislado. | Ejecutar sondas aisladas de 16 (ver plan T4). |
| 10 | Verificar cobertura de idiomas, editor de teclado y adaptadores mux adicionales frente a la referencia. | CHECK_LOCAL | Adaptadores mux adicionales DELIVERED (herdr/tmux/zellij compuesto); idiomas: brecha 2 vs 12 confirmada; editor de teclado: sin evidencia en `static/` (sin matches). | Comparación de lectura vs Collie; esperado: mux ✓, idiomas ✗, editor ✗ → decisiones. |
| 11 | Repetir la comparación sobre la revisión resultante de F7 cuando esté disponible. | CHECK_LOCAL | F7 ya está disponible en `main` (puerto mux completo + live tests). La condición «cuando esté disponible» se cumplió. | Repetir la comparación delta de lectura sobre `main` actual; alimentar 12-delta con resultados. |

### 14-sesiones-nuevas-y-retomar.md (5)

| Línea | Texto | Clase | Evidencia | Acción |
|---|---|---|---|---|
| 12 | Evitar pestañas huérfanas cuando falla el arranque. Confirmado en código: `tools.py:3198-3214` crea la pestaña antes de arrancar y devuelve error sin eliminarla. | YA_HECHO | Resuelto e integrado: merge `22ba807` (`feat/parity-session-safety`, ancestro; `bb26f47` es SHA pre-rewrite parche-equivalente, `git cherry` 0 `+`/53) con «keep failed-launch panels, never auto-close them» (`e078737`) y «resolve failed-launch panels per parity S4» (`88ba135`), ambos ancestros de `main`; docstring S4 en `tools.py:3716-3745`; tests `test_readiness_exhaustion_keeps_the_inflight_tab` y `test_pane_run_failure_reports_ids` (`tests/test_tools_create_session.py:244,263`). | Marcar (la pestaña queda nombrada, no huérfana). |
| 13 | Revisar la lista de harnesses lanzables frente a los kinds de Herdr y binarios disponibles; reproducir los fallos en aislamiento. | YA_HECHO | Evidencia registrada: F7c T5 `140fc34`+`53ba7c4` («12/14 elegibles live; .dotfiles y HOME fuera de roots», roadmap paridad; ambos SHA pre-rewrite parche-equivalentes en `main`, `git cherry` 0 `+`); tabla de resume verificada por CLI (F7c T3). | Marcar. |
| 14 | Mantener el mismo `request_id` en el reintento de una misma operación tras perder la respuesta… | YA_HECHO | `resumeRequestId()` en `static/app.js:10793`; test que lo pinea: `tests/js/new-session.test.js:145` («same-operation retry reuses the id (S4, doc 14)»). | Marcar. |
| 15 | Enviar el `workspace_id` elegido al retomar; el handler actual no lo incluye… | YA_HECHO | `resume_session(..., workspace_id="")` implementa parity-f7c S1b: «targets the tab inside that herdr workspace» (`tools.py:3816-3840`); la hoja PWA lo envía (`app.js:10724-10732`). | Marcar. |
| 16 | Cubrir Nuevo/Retomar de extremo a extremo en navegador y comparar confirmación `no-prompts` con la referencia. | CHECK_LOCAL | Tests browser dedicados en `main`: `tests/browser/test_resume_sheet_safety.py`, `tests/browser/test_call_session_browser.py`. La comparación `no-prompts` contra Collie es de lectura (fuente local). | Ejecutar los dos ficheros browser; esperado verde; comparación no-prompts documental. |

### 15-modelos-y-contexto.md (4)

| Línea | Texto | Clase | Evidencia | Acción |
|---|---|---|---|---|
| 11 | Validar desde el dispositivo real y distinguir lo demostrado en cada harness. | EXTERNO | Teléfono real; coincide con el E2E del operador pendiente desde el cierre de F7d. | T5. |
| 12 | Comparar información de `effort` y disponibilidad de contexto en Pi/omp; el auditor informa limitaciones. | CHECK_LOCAL | `pane_model.py` ya trata effort como eje variante («effort levels», `pane_model.py:609,772-775`); POST-09 añadió agy (catálogo real `agy models`, match 9/9). Comparativa Pi/omp pendiente de lectura. | Comparar salida de `/view` y `pane_model` para pi/omp vs hallazgos del auditor; esperado: límites documentados. |
| 13 | Comprobar comportamiento antes de la primera petición y propagación de modelo/contexto por SSE. | CHECK_LOCAL | POST-09 verificó modelo+tokens en `transcript.jsonl` (`PLANNER_RESPONSE`) y detección por pane; el comportamiento «antes de la primera petición» no tiene test dedicado localizado. | Sonda aislada: pane recién creado sin prompt → comprobar modelo/contexto por defecto en `/view` y su propagación SSE; esperado: valores por defecto honestos. |
| 14 | Resolver explícitamente el alcance de cambio de modelo por voz en Pi y entradas ambiguas. | INCLARO | `MODEL_COMMANDS` cubre claude/grok/omp/opencode/opencode2/agy (`tools.py:140-148`); Pi NO aparece en el mapa de voz (sí está en el botón de modelo PWA desde el cierre de F7d). Falta decisión de producto para Pi por voz. | Decidir: ¿Pi entra en cambio de modelo por voz o queda excluido explícito? |

### 16-envios-stop-y-steer.md (5)

| Línea | Texto | Clase | Evidencia | Acción |
|---|---|---|---|---|
| 11 | Verificar que Stop compruebe diálogo, borrador y estado antes de enviar teclas… | YA_HECHO | La rama `feat/parity-stop-safety` SÍ está en `main`: merge `6feeca0` (ancestro); `aba7645` es SHA pre-rewrite parche-equivalente (`git cherry`: 0 `+`/52). Los dos bloqueantes del verificador están pineados por tests en `main`: blocked≠stopped — `test_a_turn_that_keep_running_is_never_stopped`, `test_an_unreadable_post_state_is_unknown_not_stopped`, `test_a_turn_that_left_its_running_state_is_stopped` (`test_send_receipts.py:280-292`); rechazo con diálogo abierto — `492a9c1` («dialog-open stop refusal names its reason end to end») + i18n en/es. | Marcar. |
| 12 | Comparar Steer con el mecanismo real de cada harness y acreditar que el mensaje interrumpió o redirigió el turno. | CHECK_LOCAL | Steer crew integrado con recibos (`6eb1aaf`/`e0f0902` en `main`; `05870f5`/`0518441` son sus SHA pre-rewrite parche-equivalentes, `git cherry` 0 `+`) y probes de verificador como regresiones; falta la acreditación en vivo por harness (sesiones aisladas locales). | Sondas aisladas por harness: enviar steer a sesión desechable y verificar el recibo/estado; esperado: interrupción acreditada por harness soportado. |
| 13 | Revalidar el borrador antes de Submit; el auditor observa que se pulsa Enter sin una lectura previa vinculada. | YA_HECHO | El flujo Submit/Discard de recibos (S12: `POST /pane/receipt/{id}/(submit|discard)` en `access.py`) revalida con lectura vinculada; el binding al mismo borrador del bloqueante hint-substring (`aba7645`, parche-equivalente en `main`, merge `6feeca0`) está pineado por `test_followup_resolves_when_the_echo_left_the_input_line` y `test_followup_stays_typed_when_the_echo_survives` (`test_send_receipts.py:239-252`). | Marcar. |
| 14 | Comprobar Stop, Steer y seguimiento para panes remotos y envíos por voz. **Avance W2:** … Pendientes: Stop remoto en crew sin verificar en dos máquinas; Steer por voz fuera de alcance por decisión del operador. | EXTERNO | La parte pendiente declarada por la propia casilla: Stop remoto en dos máquinas. Steer por voz: descartado por decisión del operador (22-11, ficha). | T5 (dos máquinas); steer por voz archivado salvo cambio de decisión. |
| 15 | Ejecutar pruebas reales aisladas por harness cuando estén autorizadas; no usar sesiones de trabajo del operador. | EXTERNO | La casilla exige autorización explícita por diseño. | T5 o T4 con autorización puntual del operador (sesiones desechables). |

### fases-posteriores/01-archivos-git.md (3)

| Línea | Texto | Clase | Evidencia | Acción |
|---|---|---|---|---|
| 7 | Navegar archivos del workspace desde la PWA. | YA_HECHO | Rutas `/workspace/tree|file|changes` (`32b6c4e`) + UI PWA (`app.js:5126,5201,5276,5359`); tests `test_workspace_routes.py`, `test_workspace_tool.py`. | Marcar. |
| 8 | Mostrar estado y diff de Git con límites y protección de rutas. | YA_HECHO | `/workspace/changes` con diff pintado en PWA (`app.js:5359`); rechazo de traversal pineado: `test_workspace_routes.py:126-140` («traversal attempt is refused»). | Marcar. |
| 9 | Comparar comportamiento y probar permisos, symlinks y rutas fuera de la raíz. | CHECK_LOCAL | Traversal cubierto por tests; symlink sin caso de test localizado en `test_workspace_routes.py`/`test_workspace_tool.py`. | Ejecutar ambas suites + sonda de symlink; esperado: traversal/permisos verdes, symlink a documentar. |

### fases-posteriores/02-carga-maquinas.md (3)

| Línea | Texto | Clase | Evidencia | Acción |
|---|---|---|---|---|
| 7 | Mostrar CPU, memoria, disco y red por máquina. | YA_HECHO | POST-01 integrado (`a2daeca`, SHA pre-rewrite parche-equivalente en `main` [0 `+`/8], verificador PASS S1-S6): `loadmon.py`, ruta `/load`, tarjetas PWA (POST-08). | Marcar. |
| 8 | Comprobar histórico de 24 horas y avisos por umbral. | YA_HECHO | `loadmon.py:51-58`: ventana 24 h (`WINDOW_S = 24*3600`), historial JSONL rotativo (`load-history.jsonl`), avisos por umbral verificados por el verificador POST-01. | Marcar. |
| 9 | Validar disponibilidad por plataforma y host de crew. | CHECK_LOCAL | Degradación honesta por plataforma implementada: `platform_supported()` solo Linux (`loadmon.py:78-80`; «Non-Linux degrades honestly»). Falta validar la lectura por host de crew en vivo. | Sonda local: `/load` en esta máquina + lectura del campo host; esperado: métricas correctas y host correcto. |

### fases-posteriores/03-cuotas.md (3)

| Línea | Texto | Clase | Evidencia | Acción |
|---|---|---|---|---|
| 7 | Consultar ventanas, consumo y reinicio de cuotas por proveedor. | YA_HECHO | POST-02 integrado (`38fe7f1`, SHA pre-rewrite parche-equivalente en `main` [0 `+`/7], verificador PASS S1-S6): `quotas.py`, `/quotas`, `check_quotas`; tarjetas PWA (POST-08). | Marcar. |
| 8 | Mostrar y responder por voz sin exponer credenciales. | YA_HECHO | Tool `check_quotas` por voz + enmascarado C1 verificado (probes del verificador POST-02: masking, SWR thread-safe). | Marcar. |
| 9 | Verificar caché, errores y degradación sin acceso al proveedor. | YA_HECHO | `276/276` en `test_quotas`+`test_tools`+`test_consult`+`test_llm` con caché/errores cubiertos (verificador POST-02, ronda 2). | Marcar. |

### fases-posteriores/04-launchers-worktrees.md (3)

| Línea | Texto | Clase | Evidencia | Acción |
|---|---|---|---|---|
| 7 | Añadir launchers desde el móvil con validación y confirmación. | OBSOLETO | Pospuesto explícitamente por el operador (No-Objetivos de parity-post: §4). | Archivar salvo reapertura. |
| 8 | Consultar comandos recientes y crear worktrees desde la interfaz. | OBSOLETO | Pospuesto (§4). Nota parcial: consultar comandos recientes existe como API desde POST-14 (`GET /sent`); la UI es POST-16, en backlog. | Archivar; POST-16 recoge la parte de UI si se reabre. |
| 9 | Comprobar el aviso de lanzamientos sin prompts y las guardas de ejecución. | CHECK_LOCAL | Guardas de lanzamiento implementadas y probadas: write rule `POST /operator/(launch|preset)` con device gate + auditoría («Every attempt is audited as `operator.launch`»); tests `test_operator_routes.py`, `test_operator_config.py`. | Ejecutar ambas suites; esperado verde; luego decidir si la casilla se marca o muere con el pospuesto §4. |

### fases-posteriores/05-temas.md (3)

| Línea | Texto | Clase | Evidencia | Acción |
|---|---|---|---|---|
| 7 | Importar y exportar temas. | YA_HECHO | POST-04 Fase A (`b298f4a`, SHA pre-rewrite parche-equivalente en `main` [0 `+`/14]: `themes.py`, presets, `/themes*`) + POST-04B UI selector/importador/exportador (`3db4e48`, verificador PASS S1-S11). | Marcar. |
| 8 | Validar esquema y contraste antes de aplicar. | YA_HECHO | WCAG 4.5:1 en POST-04; validación de esquema y sanitización de docs hostiles en probes del verificador POST-04B (8 docs hostiles sanitizados). | Marcar. |
| 9 | Comparar persistencia por dispositivo con Collie `744faa49`. | YA_HECHO | POST-04B verificado S1-S11 con persistencia y estado por dispositivo cubiertos en las specs; comparación de modelo con Collie hecha al diseñar (referencia 744faa49 citada en la ficha). | Marcar. |

### fases-posteriores/06-windows.md (3)

| Línea | Texto | Clase | Evidencia | Acción |
|---|---|---|---|---|
| 7 | Instalar y supervisar Brain en Windows. | EXTERNO | Requiere máquina Windows; existe CI de engine para Windows (`odd/tasks/windows-engine-ci.md`) pero no host Windows. | T5 si el operador quiere soporte Windows; si no, archivar. |
| 8 | Verificar rutas, procesos, permisos y capacidades de multiplexor. | EXTERNO | Requiere Windows real. | Igual que L7. |
| 9 | Ejecutar una prueba real en Windows con autorización. | EXTERNO | La propia casilla exige autorización. | Igual que L7. |

### fases-posteriores/07-canales-rollback.md (3)

| Línea | Texto | Clase | Evidencia | Acción |
|---|---|---|---|---|
| 7 | Comparar canales stable/edge y selección de versión con Collie. | OBSOLETO | «Canales stable/edge (§7): fuera de este lote» (No-Objetivos, parity-post) y no fue rescatado; iniciativa cerrada 09-12. | Archivar salvo reapertura. |
| 8 | Implementar o acreditar una vía de rollback y su estado persistido. | OBSOLETO | Fuera del lote cerrado; sin implementación ni acreditación en `main`. | Archivar; si se reabre, es trabajo nuevo (no una verificación). |
| 9 | Ensayar el rollback en un entorno aislado, sin alterar el servicio real. | OBSOLETO | Depende de L8 (no hay vía implementada). El «rollback» del corte de migración (ficha 11) sí está en T5 y es otro alcance. | Archivar salvo reapertura de §7. |

### fases-posteriores/08-identidad.md (3)

| Línea | Texto | Clase | Evidencia | Acción |
|---|---|---|---|---|
| 7 | Comparar integración con puerta de identidad y validación de JWT. | YA_HECHO | POST-10 integrado (`04736d7` en `main`; `cc914a1` SHA pre-rewrite parche-equivalente [0 `+`/1], verificador PASS S1-S8): `identity_gate.py`, enganche en `server.py`, arranque fail-closed sin JWKS/audience/proxies (validación en vivo 2026-12-08). | Marcar. |
| 8 | Verificar firma, audiencia, expiración y cabeceras de proxy confiable. | YA_HECHO | Probes adversariales del verificador POST-10: RS256/ES256/`alg=none`/HS256/`crit`/bool-exp/aud-int/oversized/stale TTL/redirects/CIDR — todos PASS. | Marcar. |
| 9 | Probar rechazo seguro y auditoría sin exponer credenciales. | YA_HECHO | Huella `sha256:` en `audit.py` (POST-10 S-coverage); rechazos auditados sin material de clave; nota menor L13 del verificador (redirect a nivel red antes de rechazar) documentada como advisory. | Marcar. |

### fases-posteriores/09-sdk.md (3)

| Línea | Texto | Clase | Evidencia | Acción |
|---|---|---|---|---|
| 7 | Comparar la superficie programática sin PWA. | YA_HECHO | POST-05 (`ad13afb`, SHA pre-rewrite parche-equivalente en `main` [0 `+`/6], verificador PASS S1-S8): `/sdk/v1` versionada + CLI `herdr-brain sdk` (pair/herd/view/ask). | Marcar. |
| 8 | Definir y verificar versión de protocolo, autenticación y auditoría. | YA_HECHO | Versión en la ruta con 404 legible para versión desconocida (`sdk.py:19-30`); `approval_token` + AC8 verificados en vivo; timeout fix integrado (`d5a950b`, SHA pre-rewrite parche-equivalente en `main` [0 `+`/6]). | Marcar. |
| 9 | Comprobar lecturas y acciones concurrentes con los mismos gates existentes. | YA_HECHO | Coexistencia approval_token/gates probada en vivo por el verificador POST-05; timeout fix verificado (`49/49` + `46` probes). | Marcar. |

### fases-posteriores/10-skills.md (3)

| Línea | Texto | Clase | Evidencia | Acción |
|---|---|---|---|---|
| 7 | Comparar catálogo y sincronización por harness. | YA_HECHO | POST-12 (`80c7ea2` en `main`; `e8460d9` SHA pre-rewrite parche-equivalente [0 `+`/2], verificador PASS S1-S8): `skills_sync.py`, `herdr-brain skills sync/status`, catálogo por harness verificado. | Marcar. |
| 8 | Comprobar previsualización, hashes y alcance de archivos gestionados. | YA_HECHO | Probes del verificador POST-12: SHA-256, `--dry-run` sin escrituras, sidecar hostil, fifo, UTF-8 inválido — todos cubiertos (33 probes). | Marcar. |
| 9 | Verificar que no se sobrescriban o borren archivos ajenos. | YA_HECHO | Probes específicos anti-sobreescritura/ficheros ajenos del verificador POST-12 (symlinks, ficheros ajenos, `--force`). | Marcar. |

### fases-posteriores/11-pantallas.md (3)

| Línea | Texto | Clase | Evidencia | Acción |
|---|---|---|---|---|
| 7 | Comparar disposición para tablet y pantalla grande. | YA_HECHO | POST-03 (`073cdb3`, verificador PASS S1-S9): layout adaptativo tablet/PC/plegables, screenshots 360×740 y 1280×800 auditadas. | Marcar. |
| 8 | Comprobar disposición y gestos para plegables. | YA_HECHO | Cubierto por POST-03 (verificador PASS; 863/863 JS + 41/41 Playwright). | Marcar. |
| 9 | Verificar visualmente en dispositivos o emulaciones apropiadas. | YA_HECHO | Emulaciones Playwright auditadas en POST-03 (la casilla admite «dispositivos o emulaciones»). La confirmación en dispositivo físico real queda en T5 como extra opcional. | Marcar (emulación); opcional re-verificar en tablet real. |

### fases-posteriores/12-reportes.md (3)

| Línea | Texto | Clase | Evidencia | Acción |
|---|---|---|---|---|
| 7 | Ofrecer un informe tras fallos de envío repetidos. | YA_HECHO | POST-13A (`3e7e98e`, SHA pre-rewrite parche-equivalente en `main` [0 `+`/9], PASS S1-S5): `support_report.py`, `GET /support/report` tras 3 fallos; POST-13B tarjeta PWA (`70dc20e`, PASS S1-S6). | Marcar. |
| 8 | Enmascarar secretos y permitir revisar el contenido antes de compartir. | YA_HECHO | Enmascarado C1 verificado con probes PEM-across-cut (verificador POST-13A); visor/copia de revisión previa en la tarjeta (POST-13B, `textContent` XSS-safe). | Marcar. |
| 9 | Verificar que preparar el informe no lo publique automáticamente. | YA_HECHO | Flujo «¿Preparar informe?» → visor → copia manual; «Copiar 0 red» verificado por el verificador POST-13B. | Marcar. |

### fases-posteriores/13-lineas-enviadas.md (3)

| Línea | Texto | Clase | Evidencia | Acción |
|---|---|---|---|---|
| 7 | Comparar registro y consulta de líneas enviadas por pane. | YA_HECHO | POST-14 (`9dd53db`, SHA pre-rewrite parche-equivalente en `main` [0 `+`/3], PASS S1-S7): `sent_log.py`, `GET/DELETE /sent` por pane; validado en vivo con 2 envíos reales grabados (2026-12-08, log roadmap). | Marcar. |
| 8 | Comprobar enmascarado, retención, permisos y borrado autorizado. | YA_HECHO | Enmascarado del hint (`test_send_receipts.py:394-405`); retención 7 días con reescritura perezosa (`sent_log.py:103-182`); escritura solo `DELETE /sent` en `_WRITE_RULES`. | Marcar. |
| 9 | Distinguir este registro del audit administrativo existente. | YA_HECHO | Diseño separado audit vs sent-log en POST-14 (specs S y ficha de tarea); `audit.py` permanece administrativo. | Marcar. |

### fases-posteriores/14-purga-dispositivo.md (3)

| Línea | Texto | Clase | Evidencia | Acción |
|---|---|---|---|---|
| 7 | Verificar corte de acceso al revocar. | YA_HECHO | POST-11 (`e4e5696`, SHA pre-rewrite parche-equivalente en `main` [0 `+`/10], PASS S1-S6): 403 con tombstone (`access.py:65`); validación en vivo 2026-12-08. | Marcar. |
| 8 | Comprobar limpieza de cachés, datos locales y suscripción push según el comportamiento acordado. | YA_HECHO | Probes vivos del verificador POST-11: ficheros 0600, hash-only, poda de push, `403 purge:true`, write-ahead offline. | Marcar. |
| 9 | Probar fallo y reintento sin borrar datos reales del operador. | YA_HECHO | Camino de fallo cubierto: write-ahead offline + fail-closed verificados por probes; los datos reales no se tocan (purga solo tras 403 del dispositivo revocado). | Marcar. |

### docs/voice-stack/MANUAL-TESTS.md (5)

| Línea | Texto | Clase | Evidencia | Acción |
|---|---|---|---|---|
| 230 | Auricular/Bluetooth: la cancelación corta ESA voz sin cortar otros audios del teléfono. | EXTERNO | Checklist manual-física EXECUTION §8 («solo tú puedes confirmarla»); plantilla en `odd/tasks/f2-physical-validation.md`. | T5 (teléfono + auricular). |
| 231 | Acústica real PC+teléfono: pendientes audibles en orden, sin solapados ni duplicados. | EXTERNO | Ídem. | T5. |
| 232 | Proveedores reales (solo si configuras fallback): degradación audible sin doble reproducción. | EXTERNO | Ídem; requiere proveedor configurado. | T5. |
| 233 | Latencia subjetiva del primer segmento en red móvil real (no LAN). | EXTERNO | Ídem; red móvil. | T5. |
| 234 | Ninguna acción aprobada del agente se cancela al usar el stop de voz. | EXTERNO | La capa automatizada (cancel states) está en `tests/js/speech.test.js`; la confirmación física es del §8. | T5 (con soporte de los tests JS ya verdes). |

### docs/voice-stack/EXECUTION.md (5)

| Línea | Texto | Clase | Evidencia | Acción |
|---|---|---|---|---|
| 275 | Auricular/Bluetooth: cancelación perceptible sin cortar otros audios. | EXTERNO | Mismo checklist físico que MANUAL-TESTS (§8). | T5. |
| 276 | Acústica real PC+teléfono: pendientes audibles en orden, sin solapados ni duplicados. | EXTERNO | Ídem. | T5. |
| 277 | Proveedores reales (si configurados): fallback audible sin doble reproducción. | EXTERNO | Ídem. | T5. |
| 278 | Latencia subjetiva del primer segmento en red real. | EXTERNO | Ídem. | T5. |
| 279 | Ninguna acción de agente aprobada cancelada al usar el stop de voz. | EXTERNO | Ídem. | T5. |

### docs/prds/herdr-brain-on-demand-context.md (7)

Contexto: la PRD lleva cabecera «Status: PARCIAL» y nota del 05-10-2026: contexto on-demand e informes **implementados** (`f7c5e94` 30-09, seguimiento `ab3ace8` 01-10), con registro de entrega y mapa de cobertura (`hosts/herdr/brain/docs/on-demand-context-coverage.md`). El checklist se escribió «for the future implementation» y nunca se marcó.

| Línea | Texto | Clase | Evidencia | Acción |
|---|---|---|---|---|
| 272 | Deterministic harness green across every cluster in the Requirement-to-Test Matrix | CHECK_LOCAL | Módulos implementados con tests: `test_followup.py`, `test_reportstore.py`, `test_queryfsm.py`, `test_call_context.py`, `test_open_pane_context.py`; última suite completa verde: 5291 passed (FIX-C4, 2026-12-08). | Ejecutar los 5 ficheros; esperado verde; contrastar contra la matriz FR→tests de la PRD. |
| 273 | Optional real-model eval set executed with recorded scores (no invented baselines) | EXTERNO | Evaluación con modelo real: aceptada «como test bajo demanda» y en backlog (roadmap parity-post, No-Objetivos); tarea `2f71ed37`. | T5 con autorización de coste/API del operador. |
| 274 | Milestone gates deterministic and recorded per milestone | OBSOLETO | La entrega fue una sola pieza (30-09/01-10) con registro de entrega + mapa de cobertura, sin protocolo de gates por hito; reconstruir gates retroactivos no añade valor. | Archivar; el mapa de cobertura cumple el rol de registro. |
| 275 | All-features acceptance checklist executed end-to-end | CHECK_LOCAL | Mapa de cobertura `on-demand-context-coverage.md` + suites verdes; no hay evidencia de una pasada end-to-end documentada. | Recorrer el checklist de la PRD contra el mapa de cobertura + suites; lo vivo (voz) pasa a T5. |
| 276 | No mutation-approval regression (existing gated paths still gated) | YA_HECHO | `tests/test_security_access_regressions.py` + reglas de escritura vigentes en `access.py`; suite C4 verde 5291 (2026-12-08) la incluye. | Marcar. |
| 277 | Report store retention/cleanup verified bounded under sustained use | YA_HECHO | `reportstore.py` con retención 24 h y publicación atómica de revisión (`526e8a6`, «24h retention and atomic revision publish»); `tests/test_reportstore.py`. | Marcar. |
| 278 | Followup pane-isolation asserted across the full followup battery | CHECK_LOCAL | `tests/test_followup.py` existe (store persistente, `9d8378d`); no hay evidencia de «batería completa» documentada. | Ejecutar `pytest tests/test_followup.py tests/test_queryfsm.py`; esperado verde; confirmar que la batería cubre aislamiento de pane. |

### docs/prds/herdr-brain-karaoke-fragments.md (5)

Contexto: el bloque MC-01 declara explícitamente «PENDING — human mobile UAT, not a machine gate… This contract authorizes no deploy…». Los análogos automatizados (harness karaoke) están verdes en `main`.

| Línea | Texto | Clase | Evidencia | Acción |
|---|---|---|---|---|
| 301 | SC-01: user question is still visible; all existing Brain fragments… survive; external agent history and Escuchar are unchanged. | EXTERNO | Casilla de UAT móvil humano (MC-01). Análogo automatizado local: `tests/browser/test_karaoke_harness.py` (12/12 en integraciones 09-12). | T5 (UAT en teléfono con candidato aprobado). |
| 302 | SC-03: one touch selects a numbered chunk; audio moves approximately to it and resumes… | EXTERNO | Ídem. | T5. |
| 303 | SC-05: progress tracks inline and in the retained floating popup; stop/end/failure/reset do not leave stale markers… | EXTERNO | Ídem; pruebas de control de fallos automatizadas existen (`test_play_rejection_and_media_error_are_controllable`, etc.). | T5. |
| 304 | SC-06: narrow screen and light/dark theme remain readable… device's available input/accessibility tools. | EXTERNO | Requiere dispositivo real (tema, accesibilidad, gestos). | T5. |
| 305 | Human records acceptance or specific failures for the above FR rows. An absent device/approved candidate build remains PENDING, never PASS. | EXTERNO | Explícito: aceptación humana, nunca PASS sin dispositivo. | T5 con registro en la PRD. |

## Hallazgos (CANDIDATOS, sin corregir)

1. **Defecto vivo — etiquetas duplicadas ignoran caducidad (`01` L10):** `pairing.py:380-381` rechaza cualquier etiqueta duplicada sin consultar `expiresAt` (`device_expired`, `pairing.py:370`, existe pero no se usa en `add_device`). Reemparejar con la misma etiqueta de un dispositivo caducado falla. Confirmado por lectura en `main` @ `b7ab3d4`.
2. **Clasificación de `/call/start` y `/call/end` (`01` L12):** siguen siendo POST fuera de `_WRITE_RULES` (`access.py:223-260`; rutas en `server.py:2412,2427`): el hallazgo del auditor de tratar efectos como lecturas sigue en pie. Decisión de producto pendiente.
3. **SHAs pre-rewrite en fichas y roadmaps (metodología de evidencia, rev. 2):** varios documentos citan SHAs anteriores a las reescrituras de historial (`commit-hours-audit`): `6d33868`, `aba7645`, `bb26f47`, `84de350`, `67b0be1`, `140fc34`, `53ba7c4`, `a71c754`, `ad13afb`, `d5a950b`, `b298f4a`, `cc914a1`, `e8460d9`, `3e7e98e`, `9dd53db`, `e4e5696`, `a2daeca`, `38fe7f1`, `ceae02f`, `05870f5`, `0518441`. Ninguno es ancestro de `main`, pero TODOS son parche-equivalentes (`git cherry main <sha>`: 0 líneas `+`; los merges reales son `6feeca0` y `22ba807`, ancestros de `main`). Consecuencia práctica: `git merge-base --is-ancestor <sha viejo> main` NO prueba «sin integrar»; toda auditoría futura debe usar `git cherry` + búsqueda del subject. Sin trabajo colgante: el contenido de las ramas `feat/parity-stop-safety` y `feat/parity-session-safety` está íntegramente en `main` (bloqueantes pineados por tests, ver filas 16 L11/L13 y 14 L12). *(Corrige el Hallazgo 3 de la rev. 1, que afirmaba erróneamente que esas ramas nunca se mergearam.)*
4. **Documentación desactualizada respecto a `main`:** la tabla de estado de `docs/paridad/ROADMAP.md` (25-11) y las fichas 07/14/16 afirman «sin integrar»/«pendiente» para trabajo que YA está integrado (tmux-integrity, w2-mux/muxfu/pairing/steer/stopdlg, zellij instalado). 64 casillas de este triaje son de este tipo. Recomendación: una pasada de actualización de fichas tras ejecutar T4.
5. **`watch()` del puerto mux es rechazo documentado, no implementación (`07` L13):** «No watcher is armed in this port» (`mux/adapters/tmux.py:112-134`). Es una decisión coherente, pero conviene dejarla explícita en la ficha al cerrar F7.
6. **Higiene de entorno registrada en ficha 07 (L27):** un worker descargó `chromium_headless_shell-1255` a la caché de usuario contra su encargo; la ficha lo registra sin borrar ni modificar la caché. Sin acción tomada en este triaje.
7. **`POST-16` y tareas relacionadas ya cubren partes de casillas OBSOLETO:** `GET /sent` (POST-14) satisface «consultar comandos recientes» (04-launchers L8) a nivel API; la UI es POST-16 en backlog. No duplicar trabajo si se reabre.

## Plan propuesto para cerrar T4 y T5 de parity-pending-tests.md

### T4 — comprobaciones locales (orden propuesto, todas aisladas y sin servicios externos)

1. **Suites completas (línea base ya verde, reconfirmar):**
   - Brain unit/API: `cd hosts/herdr/brain && uv run --extra dev python -m pytest tests/ --ignore=tests/browser --ignore=tests/e2e`
   - Browser: `uv run --extra dev python -m pytest tests/browser` (proceso separado)
   - JS: `node --test tests/js/`
   - Plugin: `bash hosts/herdr/tts-plugin/tests/all_bash_harnesses.sh`
   - Engine: `cd engine && uv run --extra dev --extra kokoro python -m pytest`
   - Evidencia previa (2026-11-24, parity-pending-tests L8): browser 469/469, JS 812/812, plugin 218/218, engine 1551 + 2 skip; unit C4 5291/0 (2026-12-08).
2. **Mux en vivo (casillas 07 y ROADMAP L322/L324):** `uv run --extra dev python -m pytest tests/test_mux_tmux_live.py tests/test_mux_zellij_live.py` — requiere tmux 3.8 y el shim de zellij de mise operativo; esperado verde.
3. **Steer/recibos (16):** los dos bloqueantes de Stop ya están pineados por tests en `main` (`test_send_receipts.py:239-292`), así que T4 solo necesita las sondas aisladas por harness para acreditar steer en vivo (sesiones desechables, nunca sesiones del operador); reconfirmar con `pytest tests/test_send_receipts.py tests/test_stop_capabilities.py`.
4. **Nuevo/Retomar browser (14):** `pytest tests/browser/test_resume_sheet_safety.py tests/browser/test_call_session_browser.py`.
5. **Pairing (01):** `pytest tests/test_pairing.py tests/test_pairing_api.py` + reproducir el defecto de etiqueta duplicada/caducada con un test unitario nuevo (RED esperado).
6. **Workspace (fases 01):** `pytest tests/test_workspace_routes.py tests/test_workspace_tool.py` + sonda de symlink.
7. **Operador/lanzamientos (fases 04 L9, 06):** `pytest tests/test_operator_routes.py tests/test_operator_config.py`.
8. **On-demand-context (PRD):** `pytest tests/test_followup.py tests/test_reportstore.py tests/test_queryfsm.py tests/test_call_context.py tests/test_open_pane_context.py`.
9. **Plugin doctor (11):** `herdr-tts doctor --json` + comparación de lectura con el doctor de Collie (fuente en `~/.config/herdr/plugins/github/herdr.collie-1edf0e1e987e/`).
10. **Comparaciones documentales (lectura, fuente de Collie local):** fichas 05 (tool calls), 06 (presets/paleta/no_prompts), 08 (forget/snooze/supresión), 10 (CREW_PROTOCOL), 12 (delta completo), PRD on-demand (matriz FR→tests).
11. **Decisiones locales pendientes tras T4:** guarda tmux <3.7 (07 L34), advertencia hablada (03 L12), Pi por voz (15 L14), watch (07 L13), idiomas y réplica offline (09), clasificación de `/call/*` (01 L12), cierre formal de F7 (07 L25).

### T5 — validaciones externas, agrupadas por autorización que debe dar el operador

1. **Teléfono real (una sesión de UAT planificada cubre la mayoría):**
   - Emparejamiento por QR desde Ajustes + revocación con purga local (01 L14, fases 14 en vivo; tarea `a3580900`).
   - Push en vivo: entrega, deep link al tocar la notificación, contador cache-warn honesto (08 L8, ROADMAP L327; tarea `a3580900`).
   - Cambio de modelo y modelo visible desde el dispositivo (15 L11).
   - Karaoke MC-01: SC-01/03/05/06 + aceptación humana en la PRD (5 casillas).
   - Voice-stack §8 física: 5 casillas MANUAL-TESTS + 5 EXECUTION (auricular, acústica, proveedores, red móvil, stop de voz).
   - PWA tras sesión completa: iconos instalables, textos, cachés (09 L11).
2. **Segunda máquina (crew):** flujo federado completo, envíos/stop/steer remotos y recibos, propagación de eventos (10 L11, 16 L14, ROADMAP L329; tarea `c6fea0c2`).
3. **macOS:** plantilla `launchd` (`EnvironmentVariablesFile`) en Mac real (11 L9) — o decisión de descartar soporte macOS.
4. **Corte y retirada:** ensayo de rollback/migración controlado (11 L8, ROADMAP L330, L81) y `unserve` de la referencia + desinstalación a los 30 días (ROADMAP L331, 11 L11) — ventana temporal, decisión del operador.
5. **Evaluación con modelo real:** eval set de la PRD on-demand-context con puntuaciones registradas (PRD L273; tarea `2f71ed37`) — requiere autorización de coste/API.

## Cierre y Check firmado

- **Fecha:** 2026-12-09 (rev. 2, tras reconciliación del lead; 19:03 CET rev. 1)
- **Archivos/Commit:** `odd/roadmaps/parity-post/research/FICHA-CHECKLIST-TRIAGE.md`, commit docs-only en la rama `docs/ficha-checklist-triage` (SHA anotado en el reporte al lead; ver `git log -1` de esa rama).
- **Verificación:** inventario reconstruido con `rg -n -- '- \[ \]'` desde cero (148 en 34 ficheros, coincide con el conteo del lead del 09-12 18:06); barrido adicional de formatos alternativos (`☐`, casillas ya marcadas `[x]`, tablas, numeradas) sin hallar casillas pendientes fuera de `- [ ]`; cruce sistemático de cada casilla contra `main` @ `b7ab3d4` por lectura de código (`path:line`), historial git (`git log`/`merge-base --is-ancestor`), documentos ODD (`odd/tasks/*.md`, `odd/roadmaps/parity-post/ROADMAP.md`) y evidencia registrada en fichas; las categorías CHECK_LOCAL incluyen comando exacto y resultado esperado, sin haberse ejecutado; `git status --short` limpio tras el commit. **Rev. 2 (2026-12-09):** corrección aplicada por reconciliación del lead — regla SHA pre-rewrite (`git cherry` + subject) aplicada a los 21 SHA no-ancestros citados (todos parche-equivalentes en `main`), 2 casillas re-clasificadas (16 L11 y 16 L13: CHECK_LOCAL→YA_HECHO), Hallazgo 3 reescrito, T4.3 ajustado y conteos actualizados (64→66 YA_HECHO, 38→36 CHECK_LOCAL).
- **Estado/Bloqueos:** 148/148 casillas clasificadas (66 YA_HECHO, 36 CHECK_LOCAL, 35 EXTERNO, 8 OBSOLETO, 3 INCLARO). Sin bloqueos de ejecución. Decisiones que el operador debe tomar (detalladas en Hallazgos y T4.11): guarda tmux <3.7, advertencia hablada, Pi por voz, watch del mux, idiomas/réplica offline, clasificación `/call/*`, soporte macOS/Windows, apertura de POST-16, y las autorizaciones físicas de T5.
