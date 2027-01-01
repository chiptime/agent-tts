# External validation runbooks (EXT-1, EXT-2, EXT-3)

Checks that need a real phone, a second machine or a Mac. Everything here is
run by the operator; nothing in the repo runs it. Record each row as PASS or
FAIL with the date, the build (`curl -s http://127.0.0.1:8741/build`) and, on a
FAIL, what was on screen. The isolated rollback rehearsal (EXT-4) is separate.

Commands run from `hosts/herdr/brain`. `<state>` is `~/.local/state/herdr-brain`.
Never paste a key, a crew secret, a join token or a pairing code into the record.

## Known gaps before you start

Reproduced in isolated probes on 2027-01-01 (base `d67748b5`). These rows fail
today; running them gives no new information until the gap is fixed.

| Gap | Effect | Row |
|---|---|---|
| The crew listener reads the client certificate from `scope["ssl_object"]` (`crew_runtime.py`, `peer_cert_der`), which uvicorn does not set. Enrolment works; every other crew route answers 401 | No remote pane, gate, event or write works between two real brains. Do not set up two machines until this is fixed | EXT-2 rows 2 to 8; row 11 would pass without proving anything |
| `POST /pane/stop` has no crew proxy: a `<host>:<pane>` id goes to the local lookup, and the crew service has no stop route | Stop on a remote pane answers 404 | EXT-2 row 7 |
| The service worker drops every push while the PWA is visible and focused, including the `cleared` one that retracts a notice | If you attend from the open PWA, the old "blocked" notice stays in the tray | EXT-1 row 7 |
| Steer is refused for pi by design (PN-04, D15) until a live probe accredits it | Steer from the PWA answers 422 for pi | EXT-2 row 9 probes pi directly |

## EXT-1: phone

Done already: QR pairing, 2026-12-13, real phone. Do not repeat it unless the
phone is no longer paired.

Before you start:

1. `bin/herdr-brain doctor` shows the VAPID and push-store rows as OK.
2. The phone opens the URL printed by `bin/herdr-brain qr`, and Ajustes shows it
   as paired.
3. Ajustes → Avisos push: "No molestar" is off and "Bloqueado", "Resuelto" and
   "Aprobaciones" are on.
4. Use a throwaway agent pane for the blocked rows.

"Phone away" below means the PWA is not the visible, focused window: go to the
home screen or lock the phone. With the PWA in front, no system notice is shown;
that is intended.

| # | Do | PASS | FAIL |
|---|---|---|---|
| 1 | Ajustes → Avisos push → Activar, accept the browser prompt | Card says "Avisos activos en este dispositivo" and the phone appears under "Suscripciones push activas" | An error toast, or the phone is not listed |
| 2 | On a second paired device, press Activar in the same card ("Probar" only appears once that device is subscribed), then "Probar" with the phone away | One notice "Web Push operativo" on the phone; the count equals the subscribed devices | No notice within a minute, or a different count |
| 3 | Phone away. Make the throwaway agent open a real dialog | Exactly one notice naming that agent | None, or duplicates |
| 4 | Tap that notice, with the PWA fully closed first, then again with it in the background | Both times the PWA opens on that agent's conversation and sends nothing | It opens somewhere else, or something is sent |
| 5 | From the desktop PWA, ask the brain to send a message to the throwaway agent, which opens an approval. Phone away. Press "Aprobar" on the notice within 60 s (the default gate timeout) | The PWA opens with that approval card; nothing is approved until you decide in the card | No card, or the action ran from the notice alone |
| 6 | Repeat row 3, leave the phone away and answer the dialog at the desktop | The notice is replaced in place by "Resuelto"; no second entry | The blocked notice stays |
| 7 | Repeat row 3, then open the PWA from its icon (not from the notice) and answer there | The blocked notice is gone from the tray | It stays (known gap above) |
| 8 | Ajustes → Avisos push → Desactivar, then repeat row 3 | No notice, and the phone leaves the subscription list | A notice still arrives |
| 9 | Activar again and repeat row 2 | The notice arrives; the phone is listed once | No notice, or it is listed twice |

EXT-1 passes when rows 1 to 9 pass.

## EXT-2: crew with two real machines

Setup changes both machines and restarts both brains. Use the same commit on
both (`git rev-parse HEAD`). Names `lead` and `peer` are examples; do not use a
name that looks like a window prefix, such as `w1`.

1. On both machines, add `HERDR_BRAIN_CREW_HOST=<that machine's tailnet IP>` to
   the service env file (`~/.config/herdr-brain/env`). The default, loopback, is
   not reachable from the other machine.
2. On the lead: `bin/herdr-brain crew init --name lead`. It shows the crew secret
   once. Save it to `<state>/crew-secret` with an editor, mode 600, and restart
   the lead's brain.
3. On the peer, create its certificate BEFORE joining. `crew join` needs it as
   input and only creates one afterwards:

   ```bash
   mkdir -p -m 700 ~/.local/state/herdr-brain/crew-tls
   D=~/.local/state/herdr-brain/crew-tls
   openssl req -x509 -newkey rsa:2048 -keyout "$D/crew.key" -out "$D/crew.crt" -days 3650 -nodes -subj /CN=peer
   chmod 600 "$D/crew.key" "$D/crew.crt"
   ```

4. Copy the lead's `<state>/crew-tls/crew.crt` (public; never `crew.key`) to the
   peer as `hosts/herdr/brain/lead.crt`, and save the crew secret on the peer in
   `<state>/crew-secret`, mode 600.
5. On the lead: `bin/herdr-brain crew join-token` (one use, 10 minutes).
6. On the peer:

   ```bash
   S=~/.local/state/herdr-brain
   bin/herdr-brain crew join --name peer --lead-name lead \
     --lead-url https://<lead tailnet IP>:8747 --lead-cert @lead.crt \
     --url https://<peer tailnet IP>:8747 --cert @$S/crew-tls/crew.crt \
     --secret @$S/crew-secret --token <join token>
   ```

7. Restart the peer's brain, then the lead's.

Pair the phone with the lead. Use throwaway agents on the peer.

| # | Do | PASS | FAIL |
|---|---|---|---|
| 1 | `bin/herdr-brain crew list` and `doctor` on both | Roles lead and peer, each naming the other; crew row OK | Solo, a wrong role, or a failed row |
| 2 | Open the herd in the lead's PWA | The peer's panes appear with their host | Peer missing or unreachable |
| 3 | Open a peer pane, read it and send a short reply | The text arrives once in that pane on the peer; the receipt says so | Wrong pane, duplicate, or a false receipt |
| 4 | Remote gate: on the PEER's brain, ask it to message an agent, which opens an approval. Approve it from the lead's PWA | The card names the peer; the action runs once, on the peer | No card, or it runs on the lead |
| 5 | Repeat row 4 and reject | Nothing runs; the gate closes on both | It runs, or stays open |
| 6 | Phone away (see EXT-1). Make a peer agent open a dialog | One notice; tapping it opens that peer pane in the lead's PWA | No notice, duplicates, or a local pane opens |
| 7 | Start a long turn on a peer claude pane, press Stop twice within 3 s in the lead's PWA | The turn stops on the peer, and the toast says so | 404 or "no se pudo" (known gap above) |
| 8 | Start a long turn on a peer claude pane and send a steer message from the lead | The message enters the running turn on the peer | It is refused, or sent as a plain reply |
| 9 | pi, on either machine, with self-update off for the session: start a long turn and, in pi's own terminal, type a one-line change of direction and press Enter | pi shows the message as steering and the SAME turn follows it. Record the pi version and the screen text | It is queued as a new turn, refused, or pi breaks |
| 10 | Stop on a local pi pane from the PWA during a long turn | The turn stops | Anything else |
| 11 | Stop the peer's brain, then reload the lead's herd | The peer is listed as unreachable; the lead's own panes still work | The lead hangs or shows stale panes as live |

A PASS in row 9 does not enable Steer for pi by itself: it is the evidence for a
small code change that puts pi back in `STEER_HARNESSES`.

Undo: on the lead, `bin/herdr-brain crew remove peer` and then
`bin/herdr-brain crew remove lead` (a lead leaves the crew by removing itself);
on the peer, `bin/herdr-brain crew remove lead` and delete `lead.crt`. Check that
`bin/herdr-brain crew list` says `solo` on both. Delete `<state>/crew-secret` on
both, remove the `HERDR_BRAIN_CREW_HOST` line and restart both brains.

## EXT-3: launchd on a Mac

Linux tests already cover the rendered plist: valid XML, only documented launchd
keys, string-only environment, the key passing from the env file to the process,
and refusal of values that the plist cannot hold. Only a Mac can prove the rows
below.

Before you start: Herdr installed, this repo checked out under a path without
spaces, and `scripts/bootstrap.sh` run.

1. Create the env file without typing the key in the shell:

   ```bash
   mkdir -p -m 700 ~/.config/herdr-brain
   touch ~/.config/herdr-brain/env && chmod 600 ~/.config/herdr-brain/env
   ```

   Then add with an editor `GLM_API_KEY=<key>` and, because launchd starts agents
   with a minimal PATH, `PATH=/opt/homebrew/bin:/usr/local/bin:/usr/bin:/bin:/usr/sbin:/sbin`.
   The file is read by `/bin/sh`: quote a value that holds spaces or `$`.
2. `deploy/install-launchd.sh`, then run the two `launchctl` commands it prints.

| # | Do | PASS | FAIL |
|---|---|---|---|
| 1 | Installer output | `wrote …/dev.herdr.brain.plist`, no WARNING or ERROR | Either one appears |
| 2 | `plutil -lint ~/Library/LaunchAgents/dev.herdr.brain.plist` | `OK` | Any error |
| 3 | `grep -c GLM_API_KEY ~/Library/LaunchAgents/dev.herdr.brain.plist` | `0` | `1` or more: a key reached the plist |
| 4 | `launchctl print gui/$(id -u)/dev.herdr.brain \| grep -E 'state\|pid'` | `state = running` and a pid | Not running, or the pid changes every few seconds |
| 5 | `curl -s http://127.0.0.1:8741/health` | `status` is `ok` | No answer |
| 6 | `ps eww -o command= -p <pid> \| grep -c 'GLM_API_KEY='` (prints a count, not the key) | `1` | `0` |
| 7 | Ask the brain something in the PWA | A real answer | 503 about `GLM_API_KEY` |
| 8 | `kill -9 <pid>`, wait 10 s, repeat rows 4 and 5 | New pid, healthy | It stays down |
| 9 | Log out and in, or reboot, and repeat rows 4 and 5 | Running without a manual start | Not running |

If row 4 loops, read `<state>/server.log`. A missing env file is the usual cause.

Undo: `launchctl bootout gui/$(id -u)/dev.herdr.brain`, then delete the plist.
