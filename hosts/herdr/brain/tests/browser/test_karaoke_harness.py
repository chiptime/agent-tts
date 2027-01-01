"""Foundation proof only: real Chromium/DOM, simulated services and media."""

import hashlib
import json
from importlib.metadata import version
import subprocess
import sys

import pytest

from tests.browser.pwa_static import STATIC


# Original KARAOKE-B0 static inputs, not instrumented or reconstructed scripts.
# PN-21 re-pinned ("/", "/app.js", "/dock.js", both i18n; the new
# "/palette.js" added): the command palette over the dock's own
# catalog — the composer wiring, the dock's model()/activate() seam
# and the palette.* chrome keys.
EXPECTED_DIGESTS = {
    # Re-pinned on the MERGED bytes. Both this branch and main change the
    # served static files (the sheet grouping and the typed-reply input),
    # so these three hashes have to be recomputed from disk after every
    # merge that touches index.html, app.js or herd-group.js.
    # PN-07 (D13 V1 + scrollback loader): "/", "/app.js", "/history.js"
    # and both i18n re-pinned for the typed history cards (the glance's
    # rendered route, read-only) and the /screen scrollback loader.
    # "/" and "/app.js" re-pinned for device pairing (F1): the Ajustes
    # card, the bearer on write fetches and pairing.js wiring; then for the
    # destructive-command guard (destructive.js + composer confirmation);
    # then for S11 (reads carry the bearer, EventSource/<audio> carry the
    # device_token query parameter, the read-403 pairing offer and the
    # caducado hint); then for the B1 correction (the SSE transport
    # reopens with the current credential on pairing/revoke/expiry, and
    # media URLs are credentialised at source-assignment time); then
    # for the T2 reading views (Historial + Terminal tabs, history.js);
    # then for S2 (recognized-dialog buttons above the keypad, the
    # unread-dialog card, the digit row and dialogs.js); then for S12
    # (verified sends: the receipt card, the Stop button and the steer
    # long-press in the composer, receipts.js); then for S5/S13 (the
    # Avisos push card + push.js, the Mensaje composer, and the sw.js
    # push/notificationclick handlers); then for the Zen exit control
    # (floating exit button, Escape exits Zen, i18n labels, setZen);
    # then for the call continuation window, the silent Android speech
    # gate for the Browser engine and the "call transcription" settings
    # labels (index.html, app.js + both i18n); then for the glance
    # click-to-speech handover to the Web Speech engine (click on text
    # indexes the turn and plays in-browser, server audio stops); then for
    # the live call engine (stream-uplink.js script tag, the En vivo engine
    # and its fallback notices in app.js + both i18n).
    # Re-pinned after the agent-error UI and session-picker refresh changes.
    # app.js re-pinned for the push deep link (S5): a notification tap
    # opens the chat it is about (?pane_id= boot deep link consumed once
    # + the brain-open-pane worker message); sw.js rides the same change
    # but is not served (nor requested) in this harness. Includes the
    # concurrent live-engine app.js hunks on this tree.
    # PN-08 S1 re-pin (/app.js, /approval.js, both i18n): the gate deep
    # link (?gate=<id> consumed once, recoverGate arms only the matching
    # live gate, the brain-open-gate worker message) and the honest
    # "ya no está activa" toast copy.
    # PN-08 S2/S3 re-pin ("/", /push.js, both i18n): the visible-tab
    # suppression + per-kind mute switches in the worker and the card's
    # "Qué notificar" grid (44px rows) in index.html. sw.js is not
    # served in this harness.
    # PN-08 S4 re-pin ("/", /push.js, both i18n): the persistent health
    # line built from the /push/test round trip ({sent} + when).
    # Re-pinned again for the live-call drawer work (2026-11-17): the
    # stacked interim strip + the ✚ new-call button (index.html, app.js,
    # both i18n) and the 80dvh sheet diving behind the footer (index.html)
    # Re-pinned for parity-f7d (2026-11-19): the Cambiar modelo sheet
    # action and the context-window tail in app.js, the model-picker
    # chrome in dialogs.js, and both i18n..
    # Re-pinned once more for the Llamadas popup: the history left the
    # drawer for a 🕘-launched sheet (index.html + app.js; calls.js rides
    # unchanged) — then the sheet anchored at the viewport floor covering
    # the footer (index.html only).
    # Re-pinned on the merged main bytes for the formatted call-drawer
    # reader (/call-history/rendered: index.html, app.js, reader.js).
    # app.js re-pinned for the pane model in the herd row sub-line (parity F7a S3).
    # app.js, dialogs.js and both i18n re-pinned for parity F7b S1: the
    # multiselect checkbox toggles above the keypad (local selection
    # state, one explicit submit button posting {choices}).
    # app.js, dialogs.js and both i18n re-pinned again for parity F7b S3:
    # the free-text row opens an inline editor in the card (input + one
    # explicit send posting {option, text}, destructive second tap).
    # app.js, dialogs.js and both i18n re-pinned once more for parity
    # F7b S4: the wizard stepper (step metadata from the N/M marker,
    # Next/Back over local captures, review with Confirm/Edit, abort
    # card on drift).
    # index.html, app.js, dialogs.js and both i18n re-pinned for the model
    # picker card UX (2026-11-19): a search input over a bounded, scrolling
    # list, rows keyed by their ORIGINAL option index, the current model
    # highlighted (model/provider split riding the payload additively).
    # Re-pinned for parity-f7c S1 (the ✚ "Nueva sesión" sheet): the
    # header entry + sheet markup (index.html), the pure model + wiring
    # (app.js) and the newsession.* keys (both i18n). The sheet fetches
    # /session/roots and /operator/config only when OPENED, so boot-time
    # traffic is unchanged.
    # app.js re-pinned for parity-f7c S2 (idempotent launch): the sheet
    # mints a fresh request_id per Launch tap (mintRequestId in the pure
    # model + the field in the POST /session/new body). No other bytes.
    # Re-pinned for parity-f7c S3 (resume): the sheet's "Retomar" half —
    # harness picker from /sessions/recent's enabled list, per-harness
    # recent rows, one tap POSTing /session/resume with a fresh
    # request_id (resumeRows in the pure model + the wiring), the
    # .ns-resume chip style (index.html) and the newsession.resume*
    # keys (both i18n). The resume fetches ride readFetch on OPEN, so
    # boot-time traffic is unchanged.
    # Re-pinned for parity-f7c S1b (spaces): the folder picker's
    # "Espacios" group — every workspace from /session/roots' new
    # spaces array (spaceRows in the pure model, disabled entries with
    # a reason badge, workspace_id in the POST /session/new body) and
    # the newsession.folder_spaces / space_* keys (app.js + both i18n).
    # The spaces ride the same /session/roots OPEN fetch, so boot-time
    # traffic is unchanged.
    # Re-pinned for the header ✚ dedup (2026-11-19): #new-open left
    # the header and the conversation sheet's "Nueva conversación"
    # (#conv-new) became the launch-sheet opener — the mid-call
    # POST /reset survives on #call-new (index.html, app.js, and both
    # i18n for the now-dead herd.new_started/new_failed keys).
    # Re-pinned for parity-f7g S5 (the send tracker card): the card
    # markup + sheet styles + the send-track.js script tag (index.html)
    # and the new send-track.js module itself. app.js and both i18n
    # re-pinned in place below (tracker wiring, track.* keys).
    # Re-pinned for parity-crew-safety T1 (2026-11-20): the crew /herd
    # contract — refreshHerd unwraps {panes, peers}, remote panes render
    # with a qualified <host>:<pane> row id and a host chip, unreachable
    # peers render as informational rows (index.html styles), and both
    # i18n gain herd.peer_unreachable. app.js, index.html (/) and both
    # i18n re-pinned below.
    # Parity-w2 S8: loaded-history search controls and highlights.
    # Re-pinned for W3-P2 (the «Ficheros» workspace tab): the third
    # agent-tab button + the #files-panel markup and its styles
    # (index.html), the on-demand /workspace/* explorer wiring and the
    # files.js script tag (app.js), the files.* + tabs.files keys (both
    # i18n). files.js rides the same change but is served generically,
    # not pinned.
    # Re-pinned for POST-07 (the compact cockpit top zone): the tabs row
    # + reply composer stay stacked under the header (operator rejected
    # the floor dock) with compact rows, real tab ellipsis, a capped
    # model tag on phones and a desktop 760px card.
    # Re-pinned for POST-08 (the Cuotas de IA / Carga del host cards in
    # Ajustes ⚙): #quotas-box / #load-box containers + status-card CSS
    # (index.html), createStatusCards (settings.js), openSettings
    # on-demand fetch + I18N repaint (app.js) and quotas.*/load.* keys
    # (both i18n).
    # Re-pinned for POST-03 (the adaptive rail): from ≥768px the
    # conversation sheet becomes a persistent LEFT RAIL (rail CSS +
    # column shifts in index.html), the @rail-pure block + wide wiring
    # (gesture / ✕ / Ctrl+B / persistence) in app.js; the pure block
    # extraction is pinned by tests/js/rail.test.js and the geometry by
    # tests/browser/test_adaptive_layout.py. Zero new static files: the
    # sw.js SHELL_ASSETS list stays untouched.
    # Re-pinned for POST-11 (the revoke purge): the revoked 403 routes
    # to offerRevoked (purge first, then the pairing hint), the purge
    # seams (caches/getRegistration/sessionStorage) ride createPairingUI,
    # a pending purge completes at boot before the first refresh, and
    # both i18n gain pair.revoked_status/revoked_hint. pairing.js also
    # changed (the purge flow) but was never pinned here.
    # Re-pinned for PN-01 (first run): index.html reorders Ajustes with
    # the identity section (pairing + push) first; app.js adds the
    # header locked/offline states and the locked-beat back-off;
    # pairing.js reveals the pairing form on an offer; settings.js
    # classifies the pairing 403 (locked copy); both i18n gain the
    # header/settings-section/locked-copy keys.
    # PN-19b (S1): app.js renders checkbox rows the server marked
    # unavailable_reason as disabled + aria-disabled with the
    # explanation note (plain card + wizard capture); dialogs.js's
    # selectionModel refuses to toggle them; both i18n gain
    # dialogs.unavailable_checkbox.
    # PN-19b (S3): statusFor reads the parsed 409 detail the card's
    # fetch paths now pass (body) — a refusal naming
    # unsupported_checkbox gets its own honest line
    # (dialogs.unsupported_checkbox), a string-detail 409 keeps
    # dialogs.changed; both i18n gain the key. Correction 1: FastAPI
    # wraps HTTPException's detail, so statusFor reads
    # body.detail.reason (probe-verified wire shape) and app.js
    # re-applies the unavailable row state on same-fingerprint
    # repaints; app.js + dialogs.js re-pinned.
    # PN-20 (2026-12-14): the operator markings — dock.js gains the
    # confirm/danger model passthrough, the marked-command confirmation
    # card and the danger-preset two-tap; index.html gains the
    # .dock-marked/.dock-danger/.dock-confirm dock styles; both i18n
    # gain dock.marked_confirm_title / dock.marked_danger_title /
    # dock.confirm_reason. /, /dock.js and both i18n re-pinned.
    # PN-22 phase 1 (appjs partition, cockpit): the cockpit view moved
    # verbatim into cockpit.js (tabs/glance/terminal/files/history),
    # loaded before app.js and added to the offline shell; "/" (the new
    # script tag), "/app.js" (module creation + glue only) and the new
    # "/cockpit.js" re-pinned.
    # PN-09 (mux/crew UI): "/" (the unreachable chip classes),
    # "/app.js" (the host-aware boot deep link + the announcer host
    # label), "/herd-sheet.js" (the mux explanation note, the localized
    # unreachable chip and the mux-child rows) and both i18n (mux.*,
    # status.unreachable, herd.mux_child_unreachable, herd.host_prefix,
    # push.host_*) re-pinned. sw.js (the &h= click plan) rides the same
    # change but is not served in this harness. P132-54 (parity-132):
    # "/" re-pinned AGAIN for the Ajustes sheet IA bytes (the filter
    # bar, the section collapse buttons, the .s-section-body wrappers
    # and the ≥1280px 2-column sheet CSS).
    # P132-44 re-pin ("/", /cockpit.js, both i18n): the terminal FindBar
    # (⌕ toggle, #terminal-find-bar markup + CSS, cockpit.js find wiring,
    # terminal.find* labels).
    # P132-47 re-pin ("/", /cockpit.js, both i18n) + the new /pins.js: the
    # PinsSheet UI (#pins-open button, sheet/menu/notice markup + CSS, the
    # pins.js script tag, cockpit.js wiring and the pins.* labels).
    # P132-11 re-pin ("/", both i18n) + new /crew.js: CrewUI census card
    # with inline SVG health rings inside Ajustes (#crew-box).
    # P132-05 re-pin ("/", "/app.js", "/walky.js", both i18n): WalkyBroadcastSheet
    # (#walky-broadcast) with count-confirmation step and Back initial focus.
    # P132-41 re-pin ("/", /pathlinks.js, /cockpit.js, both i18n): active
    # verified path autolinks in .ht-text/.gt-text/#screen-backlog-text/#mirror-screen.
    # P132-61: «No molestar» (snooze/DND) card CSS in index.html.
    # P132-26b: image/SVG preview CSS and #files-viewer-img-toggle button.
    # P132-58: pair-request / pair-approve CSS in index.html (the asker
    # card, the approver's 56px code choices, the caution banner); no new
    # var(--panel-2) occurrence (static-css-pins keeps its count at 9).
    # P132-27/28: #files-diff-split-toggle in the diff head (hidden below
    # 1280px), the .diff-pair / .diff-half side-by-side grid CSS; still no
    # new var(--panel-2) occurrence.
    # P132-62b/66b: .push-subs (the active subscriptions list in #push-box)
    # and the hook-permission card's <pre>, per-option buttons and note;
    # "/", "/app.js", "/push.js" and both i18n re-pinned; still no new
    # var(--panel-2) occurrence.
    # P132-67: Hold-to-Approve for destructive approval options — the
    # .hold-btn gate CSS, isDestructiveOption/createHoldButton in
    # dialogs.js, the dialog-card and hook-card wiring in app.js, the
    # hold.* strings in both i18n; still no new var(--panel-2) occurrence.
    # P132-43: "/" re-pinned for the /toolcards.js script tag and the
    # #history-turns .hturn-cards / .tcard stylesheet (still 9 usages).
    # P132-49: "/" re-pinned for the /subagents.js script tag, the
    # #subagents-* sheet markup and its stylesheet (still 9 usages).
    # P132-13: "/" re-pinned for the multiline composer — the <textarea
    # rows="1"> box, the expanded-layer markup + stylesheet, the ⤢ trigger
    # in #sent-bar and the /composer-expanded.js script tag (still 9).
    # P132-20: "/" re-pinned for the key-sequence staging strip — the
    # #keys-queue block + stylesheet (44px chips, destructive tint, armed
    # send, cockpit-fullscreen hide) and the /keys-queue.js script tag
    # right after /hold-queue.js.
    # P132-52 re-pinned ("/", /app.js, /herd-sheet.js, both i18n): the
    # global Actions Palette — #actions-palette-btn in the header, the
    # body-level #actions-palette sheet + backdrop + stylesheet and the
    # /actions-palette.js tag right after /keys-queue.js; the
    # createActionsPalette wiring (Ctrl/Cmd+K behind the text-field guard,
    # the verified dispatch paths) and the first-Escape close in app.js;
    # the read-only lastSpacesGet() seam in herd-sheet.js; the actions.*
    # keys in both locales.
    "/": "bc02cfe59d2f9bce2e5fe612579232f736faf2e54a877971b9b3033eb15373da",

    # P132-23 & P132-39 (parity-132): pure DOM-free JS modules landed in
    # static/ before their wiring units (P132-24 / P132-41); pinned here
    # because test_real_app_with_isolated_media checks every file on disk.
    # P132-28: highlightTokens / diffSyntaxLang / overSyntaxCap (the
    # highlighter's HTML string as {cls, text} pairs for the diff painter).
    "/diff-model.js": "6927b31d57643526b3fc36289afebd48fc65dda0b41134aeae557e0f866dfcab",
    "/pins.js": "539aa9f8178500f8bf11c9541e766073999b3d56b36db1884acf8d26771b9d27",
    "/pathlinks.js": "fc297beb659c49d17d225c68962356d61ae2a4eb74f9f4ce12a7156d5d1b7825",
    # send-track.js re-pinned for the correction batch (f7g): the
    # per-receipt seq guard (a lower seq is a stale delivery, ignored),
    # a start for an already-known receipt never regresses it, and a
    # bounded per-pane memory of dismissed receipt ids (a dismissed
    # receipt stays dismissed; only a new id shows a card again).
    "/send-track.js": "876ce38b43801dc1e9d841888919b89676862155ff54d5ed606d20d899a451c2",
    # app.js re-pinned for the held-card visibility fix (F7d phone
    # report): renderPermission no longer re-hides the #pane-reply-keys
    # wrapper an idle pane's held picker card just opened (modalKeysPane
    # rides renderPending into the wrapper's toggle).
    # Re-pinned again for the full opencode catalog card (2026-11-19):
    # GET /pane/models on demand, the shared mountModelSearch builder,
    # catalog rows answering by model_name (+ provider_name).
    # Re-pinned for the verified opencode switch: a 502 model-picker
    # answer shows the server's detail, and a success carrying
    # ``next`` restarts the modal poll (opencode's Select variant).
    # Re-pinned for parity-f7g S5 (the send tracker card): the SSE
    # send.track feed, the receipts-poll convergence, the 1s tick
    # cadence and the per-pane map in the composer area.
    # Re-pinned for parity-f7e S1(2): the Stop capability — app.js
    # disables #pane-stop per the pane's can_stop /herd key with the
    # Spanish explanation, receipts.js gains stopButtonModel, and both
    # i18n gain stop.unverified.
    # Re-pinned for parity-f7e S3 (held Claude hook permissions): the
    # global #hook-permission card above the pane permission box
    # (index.html), its 5s-beat /hook/permissions poll + answer wiring
    # (app.js) and the holdpermission.* keys (both i18n).
    # Re-pinned for parity T4/S4 (session safety): the resume retry id
    # (nsModel.resumeRequestId + held newResumeRetry), the picked
    # workspace_id on POST /session/resume and the
    # newsession.err_resume_workspace key (both i18n).
    # Re-pinned for parity T8/S8 (sheetfix): the launch sheet opened from
    # the conversation sheet reuses that sheet's history entry
    # (replaceState handover) — the pending history.back() traversal
    # used to close the just-opened sheet.
    # app.js re-pinned for parity-w2 S3: the stop-failure toast model
    # (stopFailureToast pure block) branches on the server's stable
    # dialog_open reason.
    # Parity-w2 S8: history search and the adaptive state poll.
    # app.js re-pinned for W3-P2 (Ficheros tab & workspace explorer) and
    # W3-P1 (streaming_ask, speculative /next polling, early audio mic discipline).
    # app.js re-pinned for POST-03 (the adaptive rail): the @rail-pure
    # block (two-finger-tap state machine, interactive-target guard,
    # rail preference) + the wide wiring (inert/aria by rail state,
    # ✕/picker wide routes, Ctrl+B, Pointer Events listeners); re-pinned
    # again for the R1 verifier fix — syncPickerAria keeps the picker's
    # aria-expanded honest on every rail/sheet state change.
    # POST-06B: re-pinned for the multiselect card (same-fingerprint
    # mark re-sync + disabled walk row) — see /dialogs.js below.
    # PN-01 correction 2 (D1): renderHerd paints the picker label only
    # after a real /herd answer and re-asserts the header state
    # otherwise (headerState.repaint) — a locale change on a locked or
    # offline device keeps its verdict instead of «sin agente».
    # PN-17 + PN-25 merged (integration rehearsal): app.js carries both
    # the launch retry hold and the wizard paint fixes, so its pin is
    # recomputed on the MERGED bytes; dialogs.js and both i18n come
    # from PN-25 alone.
    # PN-25: app.js re-pinned for the wizard stepper paint — the paint
    # identity carries marksRevision, Back refreshes in place on a
    # local mutation, paintWizardCapture renders the multiselect
    # walk-row disabled and paints aria-current from pickedIndex, and
    # paintStructuredDialog announces an options-changed step.
    # PN-26: app.js re-pinned for the honest review sheet — the Edit
    # delegation reads data-wizard-edit (data-step was always null and
    # the tap did nothing), paintWizardReview offers Edit only on the
    # unsent answer and paints the sent note for the submitted ones,
    # and the abort card/status pick their message by the abort's
    # cause (wizardAbortMessage).
    # PN-06: app.js re-pinned for the own confirmation card — the three
    # window.confirm guards (composer, free-text dialog answer, new-task
    # launch) now open static/confirm.js's fail-closed card, the
    # underneath-change hooks (pane switch, dialog replace, sheet
    # close) retire a stale pending confirmation, #confirm-float + the
    # card styles ride index.html, and app.js boot-injects confirm.js
    # (no index tag: the offline-shell pin keeps index-referenced
    # assets inside sw.js's SHELL precache, untouched per S6).
    # PN-43: app.js re-pinned for the PN-09 follow-ups — the focus path
    # honors the host (the brain-open-pane message carries hostId
    # additively and the handler reuses the boot's bounded host verdict),
    # ?gate= survives next to ?h= (consumed once inside the host-aware
    # applier), and host-prefixed announcement toasts keep their
    # dismissal group.
    # P132-13: re-pinned for the multiline composer (autogrow, Enter
    # semantics, per-pane drafts, the ComposerExpanded layer and the shared
    # Escape chain).
    # P132-20: re-pinned for the key-sequence staging strip — the pad's
    # click branches on staging before the untouched sendKey, the
    # createKeysQueue wiring with the setTarget seam in renderPending and
    # the send / onSent seams (ONE POST /pane/keys, refreshState repaint).
    "/app.js": "ee9ce191ca9c2da65c3a74b0e494e01b98b9b8704adb0c823ed25c6e9add5de3",
    # PN-22 phase 1: the cockpit view module itself (extracted verbatim
    # from app.js; behaviour byte-identical, deps injected).
    # P132-26b: raster blob <img> & sandboxed SVG preview in #files-panel.
    # P132-27/28: the split-diff painter (Cockpit.DiffSplit, the layout
    # toggle + resize wiring, side-by-side pairs) and the textContent-only
    # syntax token painting with the 2000-row cap.
    # P132-43: buildHistoryTurn mounts a turn's structured parts as
    # .hturn-cards sibling cards (outside the formatted reader card).
    # P132-49: createSubagentSheet, the task-card entry button mount
    # (SubagentSheet.decorate in buildHistoryTurn) and the
    # historyPaneChanged hook that closes the sheet on a pane switch.
    "/cockpit.js": "60897d51343ba43da6629ee928a90c5dd1b3f869aa1fd90698ed56ddeee7b17f",

    # PN-22 phase 1: the herd sheet module itself (conversation sheet +
    # herd render + adaptive rail pure block + Espacios), extracted
    # verbatim; the rail/spaces/crew-herd JS suites re-point here.
    "/herd-sheet.js": "3157ee63d93b3792cce97c03ee7fe119301339970d958f65d7011146b1d74ed6",
    # PN-22 phase 1: the call engine module itself (call state machine,
    # pill/strip render, drawer, audio queue + karaoke, voice engines,
    # barge-in, ask pipeline, voice diag), extracted verbatim; the
    # speech/announce-wiring/header-new-dedup JS suites re-point here.
    # PN-43: call-engine.js re-pinned for the in-call announcement host
    # label (PN-09 AS-4) — the three announcement toast sites prepend the
    # herd.host_prefix label; the karaoke popup stays un-prefixed.
    "/call-engine.js": "3a4f1b92ed67f3cc3f5fef3083df4e21cd2abbb4abbcaa53aefbca8a09fae3a3",
    "/history.js": "e17664be73ede8e54284373b2aeb824c4ac514513341a71cfaf048cd6798a759",
    # P132-61: server-backed «No molestar» (snooze/DND) card in push.js.
    "/push.js": "ee19570a67a6afa75b065779b8461c4ca9ccb87731d759dbc286cbc02b1c0b62",
    "/receipts.js": "df01a313d8f6101bd9601d5a2a65eb420df7791c417a09e2d0d8c269a36742b0",
    # dialogs.js re-pinned for the parity-f7d follow-up: MODEL_SWITCH_COMMANDS
    # gains pi (/switch, omp's own box on the same TUI) and opencode +
    # opencode2 (/models, live-verified on opencode 1.19.5) so the
    # "Cambiar modelo" affordance reaches those panes too. Re-pinned
    # again for the modal poll (F7d fix): createModelSwitchPoller +
    # modalViewUrl here, the /view?modal=1 watch and the held picker
    # card in app.js. Re-pinned for POST-09 (agy 1.5.18, live-verified
    # 2026-11-26): antigravity/agy join MODEL_SWITCH_COMMANDS (/model)
    # and antigravity joins CATALOG_HARNESSES.
    # POST-06B: app.js + dialogs.js re-pinned for the v2.1.328
    # multiselect card — same-fingerprint mark re-sync (selectionModel
    # sync/settle + the same-identity repaint branch) and the disabled
    # walk-row rendering.
    # PN-25: dialogs.js re-pinned for the wizard machine fixes — the
    # same-step refresh resets a changed capture and reports it
    # (optionsChanged), abort records the cause fingerprint so a
    # refused screen never restarts the stepper, and the render
    # snapshot carries marksRevision; both i18n gain
    # dialogs.wizard_options_changed.
    # PN-26: dialogs.js re-pinned for the honest edit + truthful
    # records — an accepted POST builds its record from a snapshot
    # taken at send time (captureSnapshot/upsertRecord) so a capture
    # re-seeded mid-flight cannot blank it, edit(step) refuses an
    # already-sent step, and the chrome gains wizardEditSentNote /
    # wizardSendFailedMessage / wizardAbortMessage.
    "/dialogs.js": "69fdde9c0e699eebff02591dc3572d438063fadfd58f25958874483b12f463fc",
    "/herd-group.js": "de284c825e3c99aef07db2dd53198484ec8b7ceba94dd97dbbae0303560df399",
    "/toast.js": "cbccb72b22530ff8f83250bebd8d498ca20977db9536aa094aa759bb9632357e",
    "/reader.js": "b99edccdba5adb1c407ebc3064f7045214c0152677a1da2cfa2c388393792989",
    "/speech.js": "23b10e3ffe9b22c7480929cb33d12e4a0e3d378f49b841645ec670634a9fe709",
    "/announce.js": "ce0911fcb8857d90e388b905e2c9a8a548a1b1d5a7adcc7342dc5a036f57cdc7",
    # app.js and approval.js re-pinned for the T-07/T-08 spoken-dialog,
    # approval-binding and B1–B8 correction changes (gate speech id +
    # explanation receipts, clarify identity, item-aware playback proof);
    # no other static bytes changed.
    # PN-06 S4: approval.js cardModel carries the additive highlight
    # fields (destructive/reason); app.js paints the .ap-reason line and
    # the .ap-card.destructive highlight (styles + approval.destructive_
    # reason key in index.html/both i18n).
    "/approval.js": "49f306d5c3bb6060ed63fd3a3b034df97739ce115a39e2e716d26a7ac4226760",
    "/consult.js": "fc2e4d18c206164fcec7a8baf2be1697e5b6d86152ed12c432169a70c1113bc4",
    "/endpointing.js": "7f5b6e58ecbae33f3134625fb242e6f5b5001c579714ad79cddb18f4044eb9f8",
    "/vad.js": "0bb7e5891c2da564aa1ab88b763a6d85381f374b0ed4c90e8eab498b4ffe2cad",
    # S4/S3 PWA unit: i18n runtime + dictionaries, settings sheet,
    # update notice, operator dock, offline-shell sw.js.
    "/dock.js": "e9a521e74a05203eb9226071efbeda12618f8e464f958fe24dd1363b590cd94a",
    "/palette.js": "c2bcd73a7a1b94fb18fb60407723b72c07b795cea7d36839997e8482056af1af",
    # PN-06: the destructive-send confirmation card module (new served
    # file, loaded at boot from the script tag) — pinned from its bytes.
    "/confirm.js": "e7a48a0305349984541eb70b28db0ecaf49be4bb22c03f9b3a51d02b58a1f89f",
    "/i18n.js": "8bcd2ceb9f56109afaa0ec158e1a6f002799c4a983261b9d58cd38723c06719f",
    # Both i18n re-pinned for parity-f7g S5: the track.* keys (the
    # tracker card's Spanish lines and their English locale ride).
    # Re-pinned for parity T4/S4: newsession.err_resume_workspace.
    # Re-pinned to the merged parity wave 2 bytes (stop.dialog_open S3,
    # pair.recovered S2, history find S8, and later merged keys).
    # Re-pinned for W3-P2: the tabs.files and files.* keys (the
    # «Ficheros» workspace tab label, toolbar, empty/binary/truncated
    # notices and the diff viewer copy).
    # PN-25: dialogs.wizard_options_changed (the same-step re-render
    # with different options reset the step's marks; mark again).
    # PN-26: dialogs.wizard_edit_sent (a sent step offers no Edit and
    # says why) and dialogs.wizard_send_failed (a failed send's own
    # abort message; a refusal or drift keeps wizard_changed).
    # P132-61: push.snooze_* keys in both i18n catalogs.
    # P132-26b: files.img_* copy in both i18n catalogs.
    # P132-58: pair.ask_* / pair.approve_* copy (the asker card and the
    # approver's 1-of-3 challenge) in both i18n catalogs.
    # P132-27: files.diff_split / files.diff_split_title (the side-by-side
    # diff toggle) in both i18n catalogs.
    # P132-43: the toolcards.* keys (tool / task / thinking labels, the
    # running / ok / failed / denied badges and the clipped-diff note).
    # P132-49: the subagents.* keys (sheet title, prompt/steps/report
    # labels, running / finished / stale badges, list and error states).
    # P132-13: both re-pinned for the reply.expand / reply.collapse /
    # reply.expanded_* keys of the expanded composer.
    # P132-20: both re-pinned for the keys.seq_* / keys.ctrl_* /
    # keys.remove_chip keys of the key-sequence staging strip.
    "/i18n/en.js": "25139250a1873b2f9f51d4b5b3aa728e423fd53416a13d8aacacbe102375a952",

    "/i18n/es.js": "ffc00f8d255a8f1139ceb3c5b7433b62ed7fa07cc3bcc6f1df700557fa208f31",


    # P132-54 (parity-132): "/" + "/settings.js" + both i18n re-pinned
    # for the Ajustes sheet IA — collapsible sections (aria-expanded
    # buttons), the client-side quick filter (settings.filter_* keys)
    # and the ≥1280px 2-column layout; sw.js untouched (no new shell
    # asset), zero new boot fetches (the filter is DOM/localStorage).
    "/settings.js": "043349bc96ed7d4214254fba5c4a45ba6993115c67f7f71920ca60786f3883fc",
    "/updates.js": "7f87250cf6cd9c2b8944da632fe036d0c18a87a90f48f70b84e18bcd338cfa84",
    "/calls.js": "fc5e08b0d083c581986338476fae6bbc098939e9290f1f69076aaa78e0142c87",
    # On-demand static assets (not fetched at boot, pinned so any byte edit
    # fails the harness until re-pinned).
    "/destructive.js": "c08b3cbb355dc732575cdf87c477b23374fbfe102ba0260dd8153f6e09cc07c1",
    "/files.js": "93bb3228dd43ce3d07288a7486b74602dfd059cc9037d6cf54cb58edc44a72be",
    "/icon.svg": "8c08f1d378e4eaf857964f4107e1cebad682dc63dd538500693908dc3b182272",
    # PN-05 S6: the installable PNG icons AT THE ROOT (generated by
    # tools/gen_icons.py; pinned by tests/js/icons.test.js headers too;
    # correction 1: root-shape exemption — /icons/ 403'd unpaired).
    "/icon-192.png": "8681fd4dbf24b1f1f08ca97af3a4676bf6f061aa95028be70c030f61be7dfac2",
    "/icon-512.png": "cd592bafb71a0e7bfc8e084f9cfcab3331c0f404d6368192a3911f98390148fe",
    "/icon-maskable-192.png": "c6579acccdf222469228efec36ca8763d1064c831b0a772b632167257da4a700",
    "/icon-maskable-512.png": "eb5bcbf5c17643a23e401aa4265b3cf4b449931c7700b6c2f54454ef464c94f6",
    "/karaoke.js": "a0942cd7087735081c9a3bccfe29701d283d90cd4ee8f6bc534cef809a5f5b69",
    "/manifest.webmanifest": "b9a888944eb818971787575f822e1e12aedffea54fdd1134b6e005424ba1b2c8",
    "/mermaid-viewer.js": "b16ac6613a5634565e1ea2fe9b97000844376df25e788fdcc701d225fc389a6f",
    "/mermaid.min.js": "b8252d96d67fcbb2cc4885fc0c9c64454165f5456880ceb8e92819b8bc015e1c",
    # PN-01 correction 2 (D2): pairing.js re-reveals the form on every
    # render while an offer is pending (a late boot /devices answer used
    # to rebuild the card and drop the focus off the code input).
    # P132-58 re-pin: the 1-of-3 pair-request / pair-approve flow (the
    # asker card with the poll secret in the x-brain-pair-poll header,
    # the ?r= approver card with the 56px code choices). Zero new boot
    # fetches: the approver view loads only when ?r= is present.
    "/pairing.js": "227ff141232d9f9468304129db3c767b772438ffca80795cfd161b1f98c1a27f",
    "/stream-uplink.js": "b6219ada4a8f5753cdd3608b6e5733eba477f0027c79811b00914c85230f2324",
    "/stream-worklet.js": "af0ce65c1775eac8babad1c6727c345b30c59906581edd4f07d70ac8d2b61eec",
    "/tts-engine.js": "9af61a2bf9d708c552206d57bcba0bf0b730c4722c014f3c9ab807d890bd0aba",
    # P132-03: WalkyUI (message sheet, composer, badge, hold exits); "/", "/app.js" and
    # both i18n above re-pinned for the header ✉ button, #walky-sheet, the dead
    # #pane-msg* removal and the walky.* keys; /sw.js precaches it (unpinned by design).
    "/walky.js": "e9440f853af33513b8754198697bf0225998583f7b82515dd9f033c7306c15be",
    # P132-07: SentUI (sent-line sheet, suggestion chips, Ajustes toggle); "/" (the
    # floating strip + #sent-sheet + settings row), "/app.js" (the composer/Escape/back/
    # confirmed-send glue), "/settings.js" (the sentSuggest switch) and both i18n (sent.*
    # + settings.sent_suggest*) re-pinned; /sw.js precaches it (unpinned by design).
    "/sent.js": "444f902b45c1e88854c056799702bdecc2d3b10621bc4982467f707f98387f7c",
    # P132-15: Attachments (paste/camera chips, [Imagen #N] markers, upload + marker→path
    # on send); "/" (chip row, camera in the sent strip, file input, script tag), "/app.js"
    # (compose-before-guard glue) and both i18n (attach.*) re-pinned; /sw.js precaches it.
    "/attachments.js": "a7b6e8a15b5d5a41585dafd160954eec6bbb062ce457d291aeb1544ff3276fa8",
    # P132-11: CrewUI (census with inline SVG health rings inside Ajustes).
    "/crew.js": "ee3290360db0656c0a4949f6f74e1fb550f1d09f81a7f8303449f2c8dd17a855",
    # P132-32: capability-gated pane/tab action sheet (zero boot fetches).
    "/pane-actions.js": "cb88ae698e70f615fade0380f2a9bc86b010aa18916d57bf1e72806c1d899892",
    # P132-12: pure SVG Sparkline + on-demand 24h/alerts/fleet views in #load-box.
    "/sparkline.js": "7bcebac2f24fe3e9441230883359868829e96f23393d05ee983c7cbfcf72d4a7",
    # P132-65 (ADR 0007): IdleLock polling-PAUSE state machine + the
    # translucent #idle-cover and its idle.* keys. "/", /app.js and both
    # i18n re-pinned in place (cover markup + CSS + script tag, the beat
    # gate in refreshState, three keys per locale). sw.js gained the
    # SHELL_ASSETS entry but is not served in this harness.
    "/idle.js": "9ad855cfeca964ca5cbe6e123c7e9327ae81423204e7099c024014867b760d78",
    # P132-43: ToolCards V2 — collapsible Edit/diff cards (+N/−M counters,
    # status badge, sign-tinted rows) and thinking disclosures mounted as
    # .hturn-cards siblings of .ht-text in #history-turns. "/", /cockpit.js
    # and both i18n re-pinned in place (script tag, the card stylesheet, the
    # buildHistoryTurn mount and the toolcards.* keys). sw.js gained the
    # SHELL_ASSETS entry but is not served in this harness. Re-pinned for
    # the verifier correction (own-key task lookup).
    "/toolcards.js": "ad7b341c3691e4a71c9c6b0afd6054a1c39f3e0d4a834d1710a74312828977a1",
    # P132-49: SubagentSheet — the DOM-free controller (epoch + paneId
    # guard, 2000 ms poll only while open and running), the task-card
    # entry button and the textContent-only paint of prompt / steps /
    # report. "/", /cockpit.js and both i18n re-pinned in place (script
    # tag, sheet markup + stylesheet, wiring and the subagents.* keys).
    # sw.js gained the SHELL_ASSETS entry but is not served here.
    "/subagents.js": "cd4f4fefe8808b55ce188043e5ae3f43aa5c12d5202913825c975a603869ef7a",
    # P132-45: OutputZoom — the read-only pinch / pan / double-tap
    # overlay over the live terminal mirror. "/", /cockpit.js and both i18n
    # re-pinned in place (script tag, overlay markup + stylesheet, the
    # #terminal-zoom-btn entry, the refreshMirror repaint hook and the
    # terminal.zoom.* keys). sw.js gained the SHELL_ASSETS entry but is
    # not served here.
    "/zoom.js": "7dffc39383a12ab8d0d7a25752075fac1382f348420c9eac1638b8715ec39b86",
    # P132-25 DiffComments: the per-pane comment basket. "/", /cockpit.js,
    # /app.js, /pairing.js and both i18n re-pinned in place (script tag,
    # bar + unanchored banner + sheet markup and stylesheet, the
    # ComposerDraft seam, the pairing wipe hook and the files.cmt_*
    # keys). sw.js gained the SHELL_ASSETS entry but is not served here.
    "/diff-comments.js": "3c51e9cfc8b5313014681cdb830325d0a03b616cdfea61c9275426c4e4455249",
    # P132-13 ComposerExpanded: the fullscreen composer layer that moves
    # the ONE draft node under document.body. "/", /app.js and both i18n
    # re-pinned in place (the <textarea rows="1"> box, the layer markup +
    # stylesheet, the ⤢ trigger, the autogrow/Enter/draft wiring and the
    # reply.expand* keys). sw.js gained the SHELL_ASSETS entry but is not
    # served here.
    "/composer-expanded.js": "0407e029865da9e9763df8f6a2319cf45f39f478e6ae67809e8e60a4aef463c4",
    # P132-16 AtComplete: the composer's «@» file-path autocomplete over the
    # existing GET /workspace/search. "/", /app.js and both i18n re-pinned
    # in place (the body-level #at-complete listbox + stylesheet, the
    # createAtComplete wiring with readFetch and the pane-change close, the
    # at.aria key). sw.js gained the SHELL_ASSETS entry but is not served
    # here.
    "/at-complete.js": "931a5242e0cc43b67ac809529615b14e7a3440f63eb60e57bdc36ed361797d3a",
    # P132-19 HoldQueue: the composer's local held queue (Retener / Enviar
    # ahora / Steer / Cancelar). "/", /app.js, /pairing.js and both i18n
    # re-pinned in place (the #hold-strip block + stylesheet and the
    # #pane-hold trigger, the createHoldQueue wiring with the heldSendSlot
    # seam on the verified send and the renderPending pane/working sync, the
    # clearHoldQueue seam on the pairing purge + self-revoke, the hold.*
    # keys). sw.js gained the SHELL_ASSETS entry but is not served here.
    "/hold-queue.js": "8099b825821ee967a6607a31c1d15b9ca250b8a7a821e4375fada56372de1d54",
    # P132-20 KeysQueue: the key-sequence staging strip over the pane-keys
    # allowlist (Secuencia toggle, text-node chips, «Enviar secuencia» = ONE
    # POST /pane/keys, destructive tint + the Stop button's arming for
    # ctrl+u / ctrl+k, client cap at MAX_SEND_KEYS). "/", /app.js and both
    # i18n re-pinned in place (the #keys-queue block + stylesheet, the
    # createKeysQueue wiring with the setTarget seam on the keys target,
    # the keys.seq_* / keys.ctrl_* keys). sw.js gained the SHELL_ASSETS
    # entry but is not served here.
    "/keys-queue.js": "c44a1d14154c2bf0470f9eb2dfb1f2e85d954457d17234658fedb8d2795d1d94",
    # P132-52 ActionsPalette: the global palette module (pure model over the
    # polled herd / cached spaces / dock model, palette.js folding reused,
    # destructive rows never first-safe, textContent-only panel). sw.js
    # gained the SHELL_ASSETS entry but is not served here.
    "/actions-palette.js": "4dca8233cef3224aa7bfaf1b53f7db48b23c54bd2f5e3e678663d8ffe16e624a",
    # P132-53 Ctrl+B prefix shortcuts: the action table + prefix state
    # machine + hint overlay module. Re-pinned with it: "/" (data-hint,
    # #shortcuts-hints, CSS, script tag), /app.js (wiring + call guard),
    # /herd-sheet.js (Q1: bare Ctrl+B listener -> toggleRail) and both
    # i18n (shortcuts.* keys). sw.js gained the SHELL_ASSETS entry.
    "/shortcuts.js": "52b6c5e4ccc56a05d59c3b99e48e1c936508a9010d683001f8d11238b7fee6a9",
}


def test_real_app_with_isolated_media(karaoke_harness, browser, pytestconfig, request):
    harness = karaoke_harness
    page = harness.page
    node = subprocess.run(
        ["node", "--version"], check=True, capture_output=True, text=True, timeout=10
    ).stdout.strip()
    versions = {
        "python": sys.version,
        "pytest": version("pytest"),
        "pytest-playwright": version("pytest-playwright"),
        "chromium": browser.version,
        "node": node,
    }
    pytestconfig._karaoke_versions = versions
    (harness.artifact_dir / "versions.json").write_text(
        json.dumps(versions, indent=2) + "\n", encoding="utf-8"
    )
    assert sys.version_info >= (3, 11)
    assert int(node.removeprefix("v").split(".")[0]) >= 20
    assert browser.browser_type.name == "chromium"
    assert "_tts_backend_stubs" not in request.fixturenames
    assert "hermetic_stores" not in request.fixturenames
    assert harness.server_preloaded or "herdr_brain.server" not in sys.modules

    # This is the initial RED boundary: the fixture must load the actual app.
    assert page.locator("#conversation").count() == 1
    assert page.locator("#glance-turns").count() == 1
    page.locator("#conversation .turn.brain .replay-btn").wait_for(state="attached")
    assert "Escuchar" in page.locator("#conversation .replay-btn").text_content()
    assert page.evaluate("() => document.styleSheets[0].cssRules.length") > 0
    assert page.evaluate("""() => [
        typeof Endpointing.createEndpointer, typeof Vad.createVad,
        typeof ApprovalFlow.createApprovalFlow, typeof Reader.createReader,
        typeof Toast.createToast, typeof Announce.createAnnouncer,
        typeof Speech.createSpeechController, typeof Consult.createConsultUI
    ]""") == ["function"] * 8
    served_on_disk = {
        "/" if p.relative_to(STATIC).as_posix() == "index.html"
        else "/" + p.relative_to(STATIC).as_posix()
        for p in STATIC.rglob("*")
        if p.is_file() and p.relative_to(STATIC).as_posix() != "sw.js"
    }
    assert set(EXPECTED_DIGESTS) == served_on_disk
    on_demand = [path for path in EXPECTED_DIGESTS if path not in harness.static_responses]
    if on_demand:
        page.evaluate(
            "paths => Promise.all(paths.map(p => fetch(p).then(r => r.arrayBuffer())))",
            on_demand,
        )
    for path, digest in EXPECTED_DIGESTS.items():
        response = harness.static_responses[path]
        assert response.status == 200
        assert hashlib.sha256(response.body()).hexdigest() == digest, path
    assert not harness.page_errors
    assert not harness.blocked_requests
    assert harness.context.service_workers == []
    assert page.evaluate("() => __karaokeHarness.eventSources.map(s => s.url)") == [
        harness.origin + "/events"
    ]
    assert page.evaluate("() => __karaokeHarness.microphoneCalls") == 0
    assert page.evaluate("""async () =>
        (await navigator.permissions.query({name: 'microphone'})).state
    """) != "granted"

    page.evaluate("""() => {
        window.harnessEvents = [];
        const player = document.getElementById('player');
        for (const type of ['loadedmetadata', 'durationchange', 'play',
                            'playing', 'pause', 'timeupdate']) {
            player.addEventListener(type, () => harnessEvents.push(type));
        }
    }""")
    reply = harness.queue_tts(audio_url="/audio/smoke.mp3")
    # The existing drawer is collapsed on boot; activate its real replay button.
    page.locator("#conversation .replay-btn").evaluate("button => button.click()")
    page.wait_for_function("() => document.getElementById('player').src.endsWith('/smoke.mp3')")
    assert reply.request.post_data_json == {"text": harness.answer_text}
    harness.media("metadata", duration=24)
    page.wait_for_function("() => __karaokeHarness.media.snapshot().playCalls === 1")
    harness.media("advance", time=6)
    harness.media("pause")
    snapshot = harness.media("snapshot")
    assert snapshot["duration"] == 24
    assert snapshot["currentTime"] == 6
    assert snapshot["paused"] is True
    assert sorted(page.evaluate("() => harnessEvents")) == sorted([
        "play", "playing", "loadedmetadata", "durationchange", "timeupdate", "pause"
    ])
    # No real media fetch/decoder was needed by the actual shared player.
    assert not any(r.url.endswith("/smoke.mp3") for r in harness.requests)


@pytest.mark.parametrize("url, method", [
    ("/unregistered-path", "GET"),
    ("/app.js", "POST"),
    ("/app.js?unregistered=1", "GET"),
    ("http://localhost:41731/app.js", "GET"),
    ("https://fixture.invalid/app.js", "GET"),
])
def test_unexpected_traffic_is_aborted(karaoke_harness, url, method):
    harness = karaoke_harness
    absolute = harness.origin + url if url.startswith("/") else url
    harness.expect_blocked(absolute, method=method)
    assert harness.page.evaluate("""async ([url, method]) => {
        try { await fetch(url, {method}); return 'escaped'; }
        catch (error) { return error.name; }
    }""", [absolute, method]) == "TypeError"
    assert harness.blocked_requests == [{"method": method, "url": absolute}]


def test_no_physical_microphone_or_service_worker(karaoke_harness):
    harness = karaoke_harness
    assert harness.page.evaluate("""async () => {
        try { await navigator.mediaDevices.getUserMedia({audio: true}); return 'escaped'; }
        catch (error) { return error.name; }
    }""") == "NotAllowedError"
    assert harness.page.evaluate("() => __karaokeHarness.microphoneCalls") == 1
    assert harness.page.evaluate("""async () => {
        try { await navigator.serviceWorker.register('/sw.js'); return 'escaped'; }
        catch (error) { return 'blocked'; }
    }""") == "blocked"
    assert harness.context.service_workers == []
    assert not any(request.url.endswith("/sw.js") for request in harness.requests)


def test_media_unknown_duration_and_late_source_events(karaoke_harness):
    harness = karaoke_harness
    harness.page.evaluate("""() => {
        window.metadataObservations = [];
        document.getElementById('player').addEventListener('loadedmetadata', event => {
            metadataObservations.push({id: event.target.id, src: event.target.currentSrc,
                                       duration: event.target.duration});
        });
    }""")
    first = harness.media("source", src="/audio/first.mp3")
    assert harness.media("snapshot")["duration"] == "NaN"
    harness.media("metadata", duration="infinity")
    assert harness.media("snapshot")["duration"] == "Infinity"
    harness.media("metadata", duration=0)
    assert harness.media("snapshot")["duration"] == 0
    second = harness.media("source", src="/audio/second.mp3")
    assert first != second
    harness.media("emit", type="loadedmetadata", source=first, duration=100)
    harness.media("advance", source=first, time=33)
    observed = harness.page.evaluate("() => metadataObservations.at(-1)")
    assert observed == {"id": "player", "src": first["src"], "duration": 100}
    snapshot = harness.media("snapshot")
    assert snapshot["generation"] == second["generation"]
    assert snapshot["src"] == second["src"]
    assert snapshot["duration"] == "NaN"
    assert snapshot["currentTime"] == 0
    harness.media("metadata", duration=40)
    harness.media("advance", time=10)
    assert harness.media("snapshot")["currentTime"] == 10
    assert harness.media("snapshot")["duration"] == 40


@pytest.mark.parametrize("error", [None, "NotAllowedError"])
def test_deferred_play_completion_cannot_mutate_new_source(karaoke_harness, error):
    harness = karaoke_harness
    first = harness.media("source", src="/audio/old.mp3")
    harness.media("queuePlay", outcome="defer")
    play_id = harness.media("play")
    assert harness.media("snapshot")["pendingPlays"] == [play_id]
    second = harness.media("source", src="/audio/new.mp3")
    harness.media("settlePlay", id=play_id, error=error)
    snapshot = harness.media("snapshot")
    assert snapshot["outcomes"][str(play_id)] == ("rejected" if error else "resolved")
    assert snapshot["pendingPlays"] == []
    assert snapshot["generation"] == second["generation"] != first["generation"]
    assert snapshot["paused"] is True
    assert snapshot["events"] == [{"type": "play", **first}]


def test_play_rejection_and_media_error_are_controllable(karaoke_harness):
    harness = karaoke_harness
    harness.media("source", src="/audio/rejected.mp3")
    harness.media("queuePlay", outcome="reject", error="NotSupportedError")
    play_id = harness.media("play")
    harness.media("error")
    harness.media("end")
    snapshot = harness.media("snapshot")
    assert snapshot["outcomes"][str(play_id)] == "rejected"
    assert snapshot["paused"] is True
    assert snapshot["ended"] is True
    assert [event["type"] for event in snapshot["events"]] == ["play", "error", "ended"]


def test_tts_responses_can_be_held_reordered_and_fail(karaoke_harness):
    harness = karaoke_harness
    late = harness.queue_tts(audio_url="/audio/late.mp3", defer=True)
    early = harness.queue_tts(audio_url="/audio/early.mp3")
    failed = harness.queue_tts(payload={"detail": "Simulated synthesis failure"}, status=503)
    harness.ignore_fetch_abort()
    harness.page.evaluate("""() => {
        window.fixtureReplies = [];
        window.oldRequest = new AbortController();
        const request = (text, signal) => fetch('/tts', {
            method: 'POST', headers: {'content-type': 'application/json'},
            body: JSON.stringify({text}), signal
        }).then(async response => fixtureReplies.push({status: response.status, body: await response.json()}));
        window.firstReply = request('held', oldRequest.signal);
        window.secondReply = request('immediate');
    }""")
    harness.page.wait_for_function("() => fixtureReplies.length === 1")
    assert late.request.post_data_json == {"text": "held"}
    assert early.request.post_data_json == {"text": "immediate"}
    assert late.route is not None
    harness.page.evaluate("() => oldRequest.abort()")
    late.release()
    harness.page.wait_for_function("() => fixtureReplies.length === 2")
    harness.page.evaluate("""async () => {
        const response = await fetch('/tts', {method: 'POST'});
        fixtureReplies.push({status: response.status, body: await response.json()});
    }""")
    assert failed.request is not None
    assert harness.page.evaluate("() => fixtureReplies") == [
        {"status": 200, "body": {"audio_url": "/audio/early.mp3"}},
        {"status": 200, "body": {"audio_url": "/audio/late.mp3"}},
        {"status": 503, "body": {"detail": "Simulated synthesis failure"}},
    ]
