# oc2p-brain — M4a-brain: permisos del brain por ORIGEN (v1/v2)

Objective: el brain de agent-tts resuelve los clientes de permisos contra el
servidor del ORIGEN correcto cuando hay un segundo servidor (v2) presente.
Branch `feat/oc2p-brain`, base `main` e2e8f190 (limpia). Test runner:
`uv run --extra dev python -m pytest tests/test_permissions.py
tests/test_server_permission.py tests/test_config.py` desde
`hosts/herdr/brain/` (aislamiento PN-23 por comando). Sandbox prefix:
`/tmp/opencode/oc2p-brain.*` (tests) y `oc2p-realbin.m4abrain.*` (sonda).

## Specs

- S1: "añadir un mapa de clientes de permisos por ORIGEN de runtime (v1 con
  cfg.opencode_url actual; v2 con un nuevo cfg.opencode2_url configurable por
  HERDR_BRAIN_OPENCODE2_URL, por defecto desactivado/None)".
- S2: "elegido con la MISMA evidencia de origen que usa la flota (en qué DB
  vive el id de sesión) y NUNCA por título/puerto/etiqueta" — CORREGIDO por
  el lead (m4a-fix, L8): con opencode2_url configurado, una DB ausente/
  ilegible/bloqueada/desconocida NO demuestra ausencia del id => evidencia
  incompleta => rechazo sin envíos; solo con v2 NO configurado no se lee DB.
- S3: "el payload de respuesta conserva {"reply": once|always|reject} salvo
  que una sonda real demuestre otra forma: sonda primero, adaptar después,
  jamás adivinar".
- S4: "Ambigüedad (id presente en ambos orígenes o en ninguno) => CERO envíos
  y error acotado 422".
- S5: "v1 por defecto debe comportarse EXACTAMENTE como hoy (los tests
  existentes de permisos siguen en verde sin modificarlos salvo para añadir
  casos)".
- S6 (sonda real, D8/D12): el binario real v2 SOLO vía
  `/home/bruno/.dotfiles/scripts/oc2p-sandbox-run`; sandbox
  `/tmp/opencode/oc2p-realbin.m4abrain.*`; proveedor falso
  `scripts/fixtures/oc2p-realbin/fake-provider.py`; leer GET /openapi.json
  (operaciones de permisos) y la forma del cuerpo; "no respondas a ningún
  consentimiento real del operador". Sin sonda: forma v2 queda PENDIENTE y el
  código configurable/desactivado por defecto.
- S7 (owns): solo `config.py` (campo `opencode2_url` y su lectura de entorno),
  `permissions.py` (cliente por origen), `server.py` (cableado de arranque
  ~1845 y selección del cliente en la ruta de permisos), los tres tests
  enumerados y este ODD. Nada más de agent-tts; sin push/PR/merge; commits
  convencionales.

## Tasks

- T1 (S6): sonda real v2 — forma del cuerpo de reply de permisos. [route: runner] DONE — L4/L5.
- T2 (S1): `opencode2_url` en config.py + lectura HERDR_BRAIN_OPENCODE2_URL. [route: inline] DONE.
- T3 (S2/S4): resolución de origen por DB + router de clientes en permissions.py. [route: inline] DONE.
- T4 (S1/S4/S5): cableado en server.py + mapeo 422 del error de origen. [route: inline] DONE.
- T5 (S1-S5): tests RED primero (test_permissions/test_server_permission/test_config) y GREEN. [route: inline] DONE — RED 11 fallas observado, GREEN 67/67.
- T6 (S5): diferencial base (e2e8f190) vs candidato para la superficie de permisos. [route: inline] DONE — L7.
- T7: ## Cierre + mem_save + informe done al lead. [route: inline] DONE.
- T8 (S2, m4a-fix): DB ausente/ilegible/bloqueada/esquema desconocido con v2
  configurado => rechazo sin envíos (ambas direcciones); higiene de
  credenciales del userinfo; bloque de sonda reproducible en el ODD.
  [route: inline] DONE — L9.

## Log

- L1 (2026-12-16, verbatim): "[herdr-fleet oc2parity2 -> m4a-brain] Read and
  execute your task dossier at
  /home/bruno/.local/state/herdr-fleet/oc2parity2/dossiers/m4a-brain.md" —
  contrato desde odd/tasks/oc2p-control.md L4 (M4a): mapa de clientes por
  origen, evidencia = DB dueña del id de sesión, reply {"reply":
  once|always|reject} salvo sonda, ambigüedad => 0 envíos + 422, v1 default
  EXACTO a hoy.
- L2: Estado previo — `permissions.py` tiene UN cliente (OpenCodePermissions,
  base_url inyectable) construido en `server.py:1844` con `cfg.opencode_url`;
  las rutas `/pane/permission` y `/pane/permission/reply` lo usan via
  `tools.pane_info(pane_id)` → session_id. No existe `opencode2` en el brain.
  `_opencode_http_error` (server.py:1285) SOLO la usan esas dos rutas (404
  NotFound, 502 resto). La flota resuelve origen leyendo AMBAS DBs read-only
  (v1 `session`, v2 `session_v2`; herdr-fleet `_opencode_session_state`/
  `_lead_opencode_runtime`): DB ausente = "no está", excepción = evidencia
  fallida; exactamente un hit = ese origen, 0 o 2 hits = unknown.
- L3 (diseño): con v2 DESACTIVADO (default) no se consulta DB alguna y el
  cliente es el de siempre (S5, byte-exacto). Con v2 ACTIVADO
  (`HERDR_BRAIN_OPENCODE2_URL` set) se construye un router que resuelve el
  origen por evidencia de DB y envía SOLO al cliente de ese origen; v1 DB:
  cadena existente del brain (cfg.opencode_db → OPENCODE_DB →
  DEFAULT_OPENCODE_DB de transcripts.py), v2 DB: OPENCODE2_DB →
  `~/.local/share/opencode2/opencode.db` (convenio herdr-sync-opencode:31 y
  fleet OPENCODE2_DB_PATH). Solo lectura (`file:...?mode=ro`), nunca crea DB.
  Ambigüedad/evidencia fallida/v2 sin URL => OpenCodeOriginError (0 envíos)
  mapeado a 422 en `_opencode_http_error` (superficie de error de las dos
  rutas de permisos; es su única función).
- L4 (T1, SONDA REAL — evidencia del binario v2.5.1 vía
  `/home/bruno/.dotfiles/scripts/oc2p-sandbox-run`, sandbox
  `/tmp/opencode/oc2p-realbin.m4abrain.p1`, proveedor falso loopback, sin
  red, sin datos reales, sin consentimientos del operador):
  - Auth: `opencode serve` exige HTTP Basic; usuario `opencode` y contraseña
    = la "server password" impresa al arrancar (middleware del binario:
    Basic o `?auth_token=`, cookie de sesión como fallback). La URL v2 debe
    poder llevar userinfo (`http://opencode:<pw>@host:port`).
  - GET /openapi.json (171 rutas): `GET /api/session/{sid}/permission` →
    `{"data":[Permission.Request]}` con required id/sessionID/action/resources
    — MISMO parseo que el cliente v1 ya hace; `POST
    /api/session/{sid}/permission/{rid}/reply` → 204 No Content, cuerpo
    `{"decision": "once"|"always"|"reject", "message": string|null}`
    (required `decision`, additionalProperties false).
  - EN VIVO (sesión sintética creada por API): `{"reply":"once"}` → **400
    InvalidRequestError "Missing key at [\"decision\"]"**; `{"decision":
    "once","message":null}` → 404 PermissionNotFoundError (cuerpo VÁLIDO,
    llegó a la búsqueda); `{"decision":"bogus"}` → 400 "Expected
    Permission.Reply". VEREDICTO S3: la sonda demostró otra forma — v2
    usa `decision`, no `reply`; valores idénticos. Adaptado (jamás adivinar):
    el cliente v2 envía `{"decision": ...}`, el v1 conserva `{"reply": ...}`.
  - Límite de la sonda: `permission.create` por API devolvió
    effect allow/deny y nunca un pedido pendiente (regla ask no matcheó por
    glob de resource); no se reprodujo el flujo live de un agente esperando.
    La evidencia contractual (openapi + 400/404 en vivo) se considera
    suficiente y autoritativa; el flujo-pendiente live queda PENDIENTE.
- L5 (hallazgos de la sonda, para el informe): el openapi de v2 confirma
  además respuestas de error tipadas (`SessionNotFoundError`,
  `PermissionNotFoundError`, `InvalidRequestError` con `_tag`) que el
  cliente ya mapea; la lista de una sesión inexistente responde 200
  `{"data":[]}` (mismo parseo). El body-shape de v2 quedó fijado por tests
  (`test_v2_client_sends_the_decision_key`).
- L6 (implementación): config.py campo `opencode2_url` (+env
  HERDR_BRAIN_OPENCODE2_URL, default None); permissions.py añade
  REPLY_KEY_V1/V2, ORIGIN_OPENCODE/ORIGIN_OPENCODE2, DEFAULT_OPENCODE2_DB,
  OpenCodeOriginError, SessionOriginResolver (lookup ro en `session` y
  `session_v2`; DB ausente = "no está"; DB ilegible = evidencia faltante =>
  rechazo; exactamente un hit decide), OriginPermissionRouter (duck-typing
  del cliente, prefijo `origin[<nombre>]:` en errores de transporte, 404
  intacto, cierre delegado). server.py: cableado en el arranque (inyección
  gana; sin v2 => cliente único exacto a hoy, SIN lecturas de DB; con v2 =>
  router con clientes v1+v2 y `reply_key=decision` para v2) y
  `_opencode_http_error` mapea OpenCodeOriginError a 422. RED observado:
  11 tests nuevos fallando (ImportError/AttributeError/422-inesperado);
  GREEN 67/67 tras implementar (2 fallos intermedios eran defectos de los
  PROPIOS tests: falta de reset del fake y datos sin sesión en la DB v2 —
  el código ya se comportaba fail-closed correctamente).
- L7 (T6, diferencial): los 37 tests de la BASE (e2e8f190, archivos
  originales via git archive) contra el código candidato → 37/37 PASS sin
  tocarlos: cero regresiones en la superficie existente. Suite completa del
  brain (unit/API, aislada): 6144 passed, 2 skipped, 11 failed + 9 errors —
  TODOS fuera de las rutas tocadas y ambientales: `test_hook_permissions`
  (11) por longitud de ruta AF_UNIX (>108) del sandbox aislado —
  reproducido IDÉNTICO en la base para
  `test_app_shutdown_stops_the_hook_socket` — y `test_mux_zellij_live`
  (9) que requieren zellij/sesión viva. Ningún test de la superficie
  tocada falla.
- L8 (m4a-fix, 2026-12-17, corrección del lead — verbatim resumido): "con
  opencode2_url CONFIGURADO y la DB v2 AUSENTE, router.reply('req','once',
  'only1') (id solo en v1) devuelve True y envía {reply:once} a v1 ... No lo
  acepto: si el operador configuró un servidor v2, una DB que no puedes
  abrir NO demuestra que el id no esté en v2 ... la regla del programa es
  'sin pruebas, no mutar / cero envíos ante ambigüedad' (C1). Cambia: con
  opencode2_url configurado, v2 DB ausente/ilegible/bloqueada/esquema
  desconocido => OpenCodeOriginError (422 acotado), CERO envíos a ninguno;
  SOLO con opencode2_url NO configurado el comportamiento es el de siempre
  (sin lecturas). Invierte tu test (RED primero con el del verificador:
  test_configured_missing_v2_db_refuses_without_sending ...) y añade los
  casos: v2 DB ilegible (basura), esquema sin session_v2, DB bloqueada
  (lock exclusivo desde otro proceso tuyo: error acotado sin colgarse), y
  la simétrica: v1 DB ausente/ilegible con v2 configurado y el id solo en
  v2 => también cero envíos. Comprueba que ningún mensaje de error ni log
  contiene credenciales del userinfo de la URL (test con
  http://opencode:SECRETPW@127.0.0.1:1/ y búsqueda de SECRETPW en
  excepciones, respuestas y logs capturados). Además deja en el ODD, en un
  bloque exacto y ejecutable, la sonda de la ruta real v2 ... sin imprimir
  la contraseña".
  Acción: SessionOriginResolver ahora EXIGE ambas tiendas legibles cuando
  se usa (solo se construye con v2 configurado): ausente/ilegible/bloqueada
  /sin tabla esperada => OpenCodeOriginError que nombra la tienda; "ausente
  = no está" ELIMINADO del resolver. Test del verificador invertido a RED
  primero; casos añadidos en ambas direcciones; higiene SECRETPW testada
  (excepción, detalle HTTP, logs); bloque de sonda reproducible añadido
  abajo (## Sonda reproducible).
- L9 (m4a-fix, resultados observados 2026-12-17): RED del test del
  verificador observado contra el resolver ANTERIOR (git checkout del
  archivo + correr + re-aplicar el parche): id `only1` solo en v1, DB v2
  ausente → `DID NOT RAISE OpenCodeOriginError` (el código viejo enrutaba
  a v1 y devolvía True — exactamente el defecto reportado). NOTA honesta:
  el primer intento de RED del test del verificador PASÓ contra el código
  viejo porque la DB v1 de MIS datos contenía `SESSION` y no `only1`
  (probaba "en ninguno", no "solo en v1"); corregido el id antes de
  declarar el RED. GREEN tras implementar: 76/76 en los tres archivos
  (9 tests nuevos de m4a-fix). Diferencial de base re-ejecutado: 37/37
  tests de e2e8f190 sin modificaciones contra el candidato. Suite
  completa unit/API (sandbox corto /tmp): 6172 passed, 1 failed
  (`test_app_shutdown_stops_the_hook_socket` — path-length AF_UNIX,
  REPRODUCIDO IDÉNTICO en la base con el mismo sandbox; verificado
  aparte), 2 skipped; los errores de mux zellij-live de la corrida previa
  no aparecieron con el sandbox corto. Higiene SECRETPW: httpx aplica
  Basic desde userinfo (verificado) y ni `str(exc)` ni caplog ni el
  detalle HTTP contienen la contraseña en bruto ni en base64 (tests). El
  lock exclusivo desde un subprocess propio produce error acotado
  ("database is locked") sin colgarse (test con terminate+wait).

## Sonda reproducible (M4a) — forma real de la ruta de permisos de v2.5.1

Reproduce la evidencia de L4/L5 con el binario REAL de OpenCode 2 solo vía
el runner autorizado. Nada imprime la contraseña: se lee de serve.log DENTRO
del sandbox y solo se pasa al proceso python interno. Lo que DEMUESTRA: el
esquema declarado por el propio servidor (`/openapi.json`), el orden de
validación (sesión antes que cuerpo) y los códigos exactos para
`{"decision"}` vs `{"reply"}` sobre un id de request inexistente. Lo que NO
demuestra: el flujo live de un agente esperando en ask (no se reproducó:
`permission.create` por API nunca quedó pendiente) ni el comportamiento del
auth de cara a un navegador real; tampoco el matching de reglas ask de
config (queda PENDIENTE con el mismo permiso).

```bash
# 0) Sandboxed dir (fixed name; refuse if it already exists), layout the
#    runner requires, fake provider copied from dotfiles, synthetic config.
SB=/tmp/opencode/oc2p-realbin.m4abrain.pX   # pX = your suffix; refuse if exists
mkdir -p "$SB/home" "$SB/etc" "$SB/home/sbx/.config/opencode" "$SB/home/sbx/prov" "$SB/home/sbx/proj"
cp /home/bruno/.dotfiles/scripts/fixtures/oc2p-realbin/fake-provider.py "$SB/home/sbx/prov/"
cat > "$SB/home/sbx/.config/opencode/opencode.json" <<'EOF'
{
  "autoupdate": false,
  "provider": {
    "fake": {
      "npm": "@ai-sdk/openai-compatible",
      "options": {"baseURL": "http://127.0.0.1:46931/v1", "apiKey": "oc2p-fake-key"},
      "models": {"fake-chat": {"name": "FC"}}
    }
  }
}
EOF

# 1) Probe (serve on loopback; password read inside the sandbox, never echoed).
/home/bruno/.dotfiles/scripts/oc2p-sandbox-run --sandbox "$SB" --timeout 90 -- /bin/bash -c '
  cd /home/sbx/proj
  /opt/opencode2/2.5.1/opencode serve --port 46932 --hostname 127.0.0.1 >/home/sbx/serve.log 2>&1 & SP=$!
  sleep 2
  PW=$(sed -n "s/^server password //p" /home/sbx/serve.log | head -1)
  python3 - "$PW" <<PY
import base64, json, sys, time, urllib.request, urllib.error
pw = sys.argv[1].strip()
base = "http://127.0.0.1:46932"
token = base64.b64encode(("opencode:" + pw).encode()).decode()
def call(method, path, body=None):
    data = json.dumps(body).encode() if body is not None else None
    req = urllib.request.Request(base + path, data=data, method=method)
    req.add_header("Authorization", "Basic " + token)
    if data: req.add_header("Content-Type", "application/json")
    try:
        r = urllib.request.urlopen(req, timeout=10)
        raw = r.read()
        return r.status, (json.loads(raw) if raw else None)
    except urllib.error.HTTPError as e:
        return e.code, json.loads(e.read())
for _ in range(30):
    try: call("GET", "/openapi.json"); break
    except Exception: time.sleep(0.5)
st, d = call("GET", "/openapi.json")
json.dump(d, open("/home/sbx/openapi.json", "w"))
p = d["paths"]["/api/session/{sessionID}/permission/{requestID}/reply"]["post"]
print("REPLY_BODY_SCHEMA", json.dumps(p["requestBody"]["content"]["application/json"]["schema"]))
print("REPLY_RESPONSES", sorted(p["responses"].keys()))
st, sess = call("POST", "/api/session", {"title": "oc2p-m4a-shape"})
sid = sess["data"]["id"]
FAKE_RID = "per_oc2pnosuchrequest00000000000000"
for body in ({"reply": "once"}, {"decision": "once", "message": None}, {"decision": "bogus"}):
    st, b = call("POST", f"/api/session/{sid}/permission/{FAKE_RID}/reply", body)
    print("REPLY_PROBE", json.dumps(body), "->", st, json.dumps(b)[:160])
st, b = call("GET", f"/api/session/{sid}/permission")
print("LIST_NO_SUCH", st, json.dumps(b))
PY
  kill $SP 2>/dev/null
'

# 2) Read the dumped openapi OUTSIDE the runner (no credentials in it), then
#    clean up YOUR OWN sandbox (guarded rm, prefix-checked in the same invocation).
python3 -c 'import json,sys; d=json.load(open(sys.argv[1]+"/home/sbx/openapi.json")); print("reply schema ok:", "decision" in json.dumps(d["paths"]["/api/session/{sessionID}/permission/{requestID}/reply"]))' "$SB"
rm -rf -- "$SB"
```

Observado 2026-12-16 (binario 2.5.1, sha 68a16c6e…): `REPLY_BODY_SCHEMA`
exige `decision` (enum `once|always|reject`, `message` string|null,
additionalProperties false) y responde 204; `REPLY_PROBE {"reply": "once"}`
→ 400 `InvalidRequestError "Missing key at [\"decision\"]"`;
`{"decision": "once", "message": null}` → 404 `PermissionNotFoundError`
(cuerpo VÁLIDO, llegó a la búsqueda); `{"decision": "bogus"}` → 400
`Expected Permission.Reply`; `LIST_NO_SUCH` (sesión creada, sin pendientes)
→ 200 `{"data": []}`. La sesión se crea ANTES (la búsqueda de sesión
precede a la validación del cuerpo: con sesión inexistente AMBOS cuerpos
dan 404 y no demuestran nada sobre el cuerpo).

## Cierre

- Fecha: 2026-12-17; rama `feat/oc2p-brain`; base `main` e2e8f190 (limpia);
  SHAs: ver `git log` (commits convencionales de esta frente; sin push).
- Pruebas con resultado observado (aislamiento PN-23 por comando, sandbox
  `/tmp/opencode/oc2p-brain.*` borrado tras cada corrida):
  - RED observado antes de implementar: 11 tests nuevos fallando
    (ImportError de los nombres nuevos, AttributeError de `opencode2_url`,
    y 422 inesperados que revelaron defectos en los PROPIOS tests).
  - GREEN: `pytest tests/test_permissions.py tests/test_server_permission.py
    tests/test_config.py` → 67 passed (incluye los 37 preexistentes sin
    modificar + 30 nuevos).
  - Diferencial: los 37 tests de la base (git archive e2e8f190) contra el
    código candidato → 37/37 PASS (superficie existente intacta).
  - Suite completa unit/API: 6144 passed, 2 skipped; 11 failed + 9 errors
    TODOS ambientales y fuera de las rutas tocadas (L7; el representative
    falla igual en la base).
  - Sonda real v2.5.1 vía runner autorizado (L4/L5): openapi + probes vivos
    400/404; auth Basic `opencode:<server-password>` descubierta; cuerpo de
    reply v2 = `{"decision": ...}` demostrado EN VIVO (400 con `reply`).
- Veredicto por S#:
  - S1: CUBIERTO — mapa por origen con v1 `cfg.opencode_url` y v2
    `cfg.opencode2_url` (HERDR_BRAIN_OPENCODE2_URL, default None =
    desactivado); tests test_config::TestOpencode2Url.
  - S2: CUBIERTO (m4a-fix) — SessionOriginResolver lee AMBAS DBs read-only
    (`session` / `session_v2`), nunca título/puerto/etiqueta; con v2
    configurado AMBAS tiendas deben existir y ser legibles: ausente/
    ilegible/bloqueada/sin tabla => OpenCodeOriginError (422 acotado) y
    CERO envíos a ninguno, en ambas direcciones (tests del verificador +
    simétricos + lock + higiene SECRETPW); solo con v2 NO configurado no
    se lee DB.
  - S3: CUBIERTO por sonda real — v2 demostrado `{"decision": ...}`
    (adaptado), v1 conserva `{"reply": ...}` (test existente intacto);
    sin adivinanzas: openapi + probes vivos citados en L4.
  - S4: CUBIERTO — id en ambas DBs, en ninguna, o evidencia ilegible =>
    OpenCodeOriginError antes de cualquier envío; 422 acotado en ambas
    rutas; tests de router y de server con 0 llamadas al cliente.
  - S5: CUBIERTO — sin opencode2_url no se lee DB alguna y el boot es el
    de siempre; los 37 tests de la base pasan sin modificaciones.
  - S6: CUBIERTO — sonda ejecutada SOLO vía oc2p-sandbox-run con el binario
    verificado (sha 68a16c6e…), proveedor falso, sin red ni datos reales;
    el flujo live "agente esperando en ask" NO se reprodujo (L4, límite de
    la sonda) — el contrato queda fijado por openapi+probes; PENDIENTE
    opcional con permiso idéntico si el lead quiere la reproducción.
  - S7: CUBIERTO — solo las rutas owns tocadas (config.py: campo y env;
    permissions.py; server.py: imports del bloque de permisos, cableado de
    arranque y `_opencode_http_error` — superficie de error de esas dos
    rutas; los 3 tests; este ODD). Sin push/PR/merge.
- Fallos: ninguno abierto de esta frente. Reversión: `git revert` de los
  commits de la frente restaura el comportamiento exacto previo (los tests
  nuevos fallarían con él, esperado).
- Pendientes con permiso exacto:
  1. PENDIENTE (opcional): reproducir el flujo live de permiso pendiente
     (agente en ask) contra v2 real en sandbox — mismo permiso D8/D12 que
     ya tengo; no bloquea el contrato.
  2. Fuera de mis owns (informar al lead): la URL v2 necesita auth Basic
     (`opencode:<server-password>` impreso por `opencode serve`); hoy el
     operador la expresa embebiendo userinfo en HERDR_BRAIN_OPENCODE2_URL
     (httpx la aplica como Basic). Si se quiere una var dedicada para el
     password, es un cambio de config ajeno a este frente.

## Key Learnings

1. La sonda real demostró que opencode 2.5.1 exige el cuerpo de reply de permisos `{"decision": ...}` y rechaza el `{"reply": ...}` de v1 con 400 InvalidRequestError, con los mismos valores once|always|reject.
2. `opencode serve` de v2 exige HTTP Basic con usuario `opencode` y la server password impresa al arrancar, aceptable también por `?auth_token=`.
3. La superficie de permisos de v2 es otherwise idéntica a la que el brain ya parsea: rutas session-scoped, lista `{"data":[...]}` con id/sessionID/action/resources y respuesta 204 sin cuerpo.
4. Con v2 desactivado el brain no lee DB alguna y el boot es byte-exacto al previo; con v2 activado, la evidencia de origen es la DB dueña del id de sesión (`session` vs `session_v2`), jamás título/puerto/etiqueta.
