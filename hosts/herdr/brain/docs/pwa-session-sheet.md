# The PWA session sheet (Nueva sesión / Retomar)

One sheet, two halves. **Nueva sesión** picks a harness, a folder (root,
recent or workspace space), an optional title and a task, and launches a
new agent tab through `POST /session/new`. **Retomar** picks a harness
with a verified resume form and reopens a recent session through
`POST /session/resume`.

## Launch retries ride one request id (PN-17 S1)

The Launch tap holds its `request_id` until the outcome is known. A
retry of the SAME launch — a second tap, a double submit, or a retry
after a lost answer on a flaky phone network — sends the SAME id, and
the server answers from its receipt instead of opening a second tab.
Any changed input (agent, folder, workspace, title, task) or a fresh
start mints a new id. A confirmed answer — a parsed success or refusal
— and closing the sheet retire the hold; only an answer still unknown
(network loss, unparsable body) keeps it. The request shape and the
server's idempotency contract are unchanged: the client only reuses an
id the server already accepts (the same semantics resume has used
since parity S4).

## The harness offer follows the host (PN-17 S2)

`GET /session/roots` publishes the harness list the sheet offers. The
list is the registry's canonical names minus a harness this host
cannot start: opencode launches through the operator's `oa` zsh entry
point, and availability is detected the same way the launch will be
performed — one throwaway `zsh -ic 'whence -w oa'` process on the
host, which creates no tab, sends no keys, and never touches a live
pane. When the function is missing (or the probe fails for any
reason), opencode simply does not appear in the sheet; every other
harness keeps its current behavior. The probe is cached per process,
so it runs once per service start, and its failures are logged once.

The offer is presentation only: `POST /session/new` and
`POST /session/resume` validate against the registry's canonical
names exactly as before, so a stale client or a direct API call keeps
working, and resume of an opencode session is unaffected.
