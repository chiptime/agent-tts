/* Pure-logic tests for the dialog button module (static/dialogs.js):
 * the model that turns a RECOGNIZED structured dialog (/view's
 * `structured` field) into tappable button descriptors, the exact
 * POST /pane/dialog/answer payload a tap sends, and the Spanish status
 * line for every outcome. No DOM here — the real Chromium behavior is
 * proven in tests/browser/test_dialog_buttons.py. */

const test = require("node:test");
const assert = require("node:assert");
const path = require("node:path");

const Dialogs = require(
  path.join(__dirname, "../../src/herdr_brain/static/dialogs.js"));

const STRUCTURED = {
  agent: "claude",
  kind: "select",
  question: "Which fruit do you want?",
  options: [
    { label: "Manzana", description: "la roja" },
    { label: "Pera", description: "" },
  ],
  fingerprint: "abc123",
  recipe: "keys",
};

test("buttonsFor: one button per option, labels and descriptions verbatim", () => {
  const buttons = Dialogs.buttonsFor(STRUCTURED);
  assert.deepEqual(buttons, [
    { index: 0, label: "Manzana", description: "la roja", checked: false },
    { index: 1, label: "Pera", description: "", checked: false },
  ]);
});

test("buttonsFor: null for no dialog, unread dialogs and empty options", () => {
  assert.equal(Dialogs.buttonsFor(null), null);
  assert.equal(Dialogs.buttonsFor(undefined), null);
  assert.equal(
    Dialogs.buttonsFor({ unread: true, agent: "claude" }), null);
  assert.equal(
    Dialogs.buttonsFor(Object.assign({}, STRUCTURED, { options: [] })), null);
});

test("unreadCard: explicit Spanish card that keeps the keypad", () => {
  const card = Dialogs.unreadCard("grok");
  assert.equal(card.title, "No puedo leer este diálogo");
  assert.ok(/grok/.test(card.body));
  assert.ok(/teclado/.test(card.body));
});

test("answerPayload: the exact body the endpoint expects", () => {
  assert.deepEqual(
    Dialogs.answerPayload("w1:p3", "abc123", 1),
    { pane_id: "w1:p3", fingerprint: "abc123", option: 1 });
});

test("statusFor: answered names the tapped option", () => {
  const status = Dialogs.statusFor({ ok: true, option: 1 },
    ["Manzana", "Pera"]);
  assert.equal(status, "Respondido: Pera");
});

test("statusFor: a changed dialog explains the 409", () => {
  const status = Dialogs.statusFor({ status: 409 }, ["Manzana"]);
  assert.ok(/cambió/i.test(status));
});

test("statusFor: a refused option and a failed request both point at the keypad", () => {
  assert.ok(/teclado/.test(Dialogs.statusFor({ status: 422 }, ["A"])));
  assert.ok(/teclado/.test(Dialogs.statusFor({ status: 0 }, ["A"])));
  assert.ok(/teclado/.test(Dialogs.statusFor(null, ["A"])));
});

/* Multiselect (kind: "multiselect"): every option row is a checkbox
 * toggle held in LOCAL state — no option tap ever posts — and one
 * explicit submit button posts the whole selection as {choices}. */

const MULTI = {
  agent: "claude",
  kind: "multiselect",
  question: "Which toppings do you want?",
  options: [
    { label: "Cheese", checked: false },
    { label: "Pepperoni", checked: true },
    { label: "Mushrooms", checked: false },
    { label: "Submit", checked: null },
  ],
  fingerprint: "m1234",
  recipe: "keys",
};

test("isMultiselect: true only for a claimed multiselect dialog", () => {
  assert.equal(Dialogs.isMultiselect(MULTI), true);
  assert.equal(Dialogs.isMultiselect(STRUCTURED), false);
  assert.equal(Dialogs.isMultiselect({ unread: true, agent: "claude" }), false);
  assert.equal(Dialogs.isMultiselect(null), false);
});

test("selectionModel: seeded from the terminal's own checked state", () => {
  const model = Dialogs.selectionModel(MULTI.options);
  assert.deepEqual(model.choices(), [1]);
  assert.equal(model.isSelected(0), false);
  assert.equal(model.isSelected(1), true);
});

test("selectionModel: toggle changes only local state and never posts", () => {
  const model = Dialogs.selectionModel(MULTI.options);
  model.toggle(0);
  model.toggle(2);
  assert.deepEqual(model.choices(), [0, 1, 2]);
  model.toggle(1);
  assert.deepEqual(model.choices(), [0, 2]);
  /* The submit row is not a checkbox: toggling it is a no-op. */
  model.toggle(3);
  assert.deepEqual(model.choices(), [0, 2]);
  /* The model owns no network or payload surface of its own. */
  assert.equal(model.post, undefined);
  assert.equal(model.answerPayload, undefined);
});

test("choicesPayload: the exact body the endpoint expects", () => {
  assert.deepEqual(
    Dialogs.choicesPayload("w1:p3", "m1234", [0, 2]),
    { pane_id: "w1:p3", fingerprint: "m1234", choices: [0, 2] });
});

/* POST-06B (S2): the v2.1.328 dialog flips its boxes WITHOUT moving the
 * fingerprint, so the card re-reads the SAME dialog constantly and the
 * model re-syncs from the agent's fresh state. Per-box merge: a box the
 * user tapped keeps its local mark until the submit resolves. */

test("selectionModel sync: untouched boxes follow the agent's fresh state", () => {
  const model = Dialogs.selectionModel(MULTI.options);
  const fresh = MULTI.options.map((option, index) =>
    index === 0 ? { ...option, checked: true } : { ...option });
  assert.equal(model.sync(fresh), true);
  assert.deepEqual(model.choices(), [0, 1]);
});

test("selectionModel sync: a locally-edited box keeps its mark until settle", () => {
  const model = Dialogs.selectionModel(MULTI.options);
  model.toggle(0);  // Cheese tapped locally (seed unchecked → mark on)
  const fresh = MULTI.options.map(
    (option) => ({ ...option, checked: false }));  // the agent shows all boxes OFF
  assert.equal(model.sync(fresh), true);
  assert.equal(model.isSelected(0), true);   // the local edit wins
  assert.equal(model.isSelected(1), false);  // the untouched box follows the agent
  assert.equal(model.sync(fresh), false);    // nothing new to adopt
  model.settle();  // the submit resolved: every pending edit is consumed
  assert.equal(model.sync(fresh), true);
  assert.equal(model.isSelected(0), false);  // now the agent wins
});

test("selectionModel sync: no drift reports false and null rows stay null", () => {
  const model = Dialogs.selectionModel(MULTI.options);
  const fresh = MULTI.options.map((option) => ({ ...option }));
  assert.equal(model.sync(fresh), false);
  assert.deepEqual(model.choices(), [1]);
  /* The submit row is not a checkbox: sync never adopts into it. */
  assert.equal(model.isSelected(3), false);
});

test("submitLabel: explicit submit chrome, translated when injected", () => {
  assert.equal(Dialogs.submitLabel(), "Enviar selección");
});

/* Free-text options (S3): a row with `free_text: true` does not post
 * on tap — the tap OPENS an editor in the card, the typed text passes
 * the composer's destructive guard (second tap on a match), and only
 * the editor's send posts {option, text}. */

const FREE_TEXT = {
  agent: "claude",
  kind: "select",
  question: "Which fruit do you want?",
  options: [
    { label: "Manzana", description: "" },
    { label: "Pera", description: "" },
    { label: "Type something.", description: "", free_text: true },
  ],
  fingerprint: "ft123",
  recipe: "keys",
};

test("isFreeTextOption: true only for the row the server marked", () => {
  assert.equal(Dialogs.isFreeTextOption(FREE_TEXT, 2), true);
  assert.equal(Dialogs.isFreeTextOption(FREE_TEXT, 0), false);
  assert.equal(Dialogs.isFreeTextOption(FREE_TEXT, 9), false);
  assert.equal(
    Dialogs.isFreeTextOption({ unread: true, agent: "claude" }, 0), false);
  assert.equal(Dialogs.isFreeTextOption(null, 0), false);
});

test("freeTextPayload: the exact body the editor's send posts", () => {
  assert.deepEqual(
    Dialogs.freeTextPayload("w1:p3", "ft123", 2, "usa la rama main"),
    { pane_id: "w1:p3", fingerprint: "ft123", option: 2, text: "usa la rama main" });
});

test("editor chrome: placeholder and send label, translated when injected", () => {
  assert.equal(Dialogs.editorPlaceholder(), "Escribe tu respuesta…");
  assert.equal(Dialogs.editorSendLabel(), "Enviar respuesta");
  Dialogs.useTranslator(function (key) {
    return key === "dialogs.free_text_placeholder" ? "Type your answer…"
      : key === "dialogs.free_text_send" ? "Send answer" : key;
  });
  assert.equal(Dialogs.editorPlaceholder(), "Type your answer…");
  assert.equal(Dialogs.editorSendLabel(), "Send answer");
  Dialogs.useTranslator(null);
});

test("confirmFreeText: null when safe, the composer's confirm wording when not", () => {
  assert.equal(Dialogs.confirmFreeText("usa la rama main", null), null);
  const question = Dialogs.confirmFreeText(
    "sudo rm -rf /", "sudo (se ejecuta como root)");
  assert.ok(/destructive/i.test(question) || /parece destructivo/.test(question));
  assert.ok(question.indexOf("sudo (se ejecuta como root)") !== -1);
  assert.ok(question.indexOf("sudo rm -rf /") !== -1);
  assert.ok(/¿Enviar igualmente\?/.test(question));
});

test("confirmFreeText: reuses the injected reply.destructive_confirm wording", () => {
  Dialogs.useTranslator(function (key) {
    return key === "reply.destructive_confirm"
      ? "This send looks destructive: {match}.\n\n{text}\n\nSend anyway?"
      : key;
  });
  const question = Dialogs.confirmFreeText("git push --force", "git push --force");
  assert.equal(
    question,
    "This send looks destructive: git push --force.\n\ngit push --force\n\nSend anyway?");
  Dialogs.useTranslator(null);
});

/* Wizard (S4): a wizard step whose payload carries `wizard: {step,
 * steps}` gets a stepper. Each step's answer is captured LOCALLY with
 * the same option/choices/text model; Next posts one step at a time
 * through the existing endpoint payloads; the LAST step stops at a
 * review (Confirm sends it, Edit returns to a capture without sending);
 * any drift — a 409 changed response, or a next dialog that is not the
 * expected step — aborts with the changed card and never retries. */

const WIZARD_STEP1 = {
  agent: "claude",
  kind: "wizard_step",
  wizard: { step: 1, steps: 2 },
  question: "Which fruit do you want?",
  options: [
    { label: "Manzana", description: "" },
    { label: "Pera", description: "" },
  ],
  fingerprint: "fp1",
  recipe: "keys",
};

const WIZARD_STEP2 = {
  agent: "claude",
  kind: "multiselect",
  wizard: { step: 2, steps: 2 },
  question: "Which toppings?",
  options: [
    { label: "Cheese", checked: false },
    { label: "Pepperoni", checked: true },
    { label: "Submit", checked: null },
  ],
  fingerprint: "fp2",
  recipe: "keys",
};

function recordingSend(result) {
  const calls = [];
  const fn = function (payload) {
    calls.push(payload);
    return Promise.resolve(result || { ok: true, status: 200, body: {} });
  };
  fn.calls = calls;
  return fn;
}

/* The canonical two-step run: step 1 captured and posted, step 2 (the
 * last) captured and held at the review. */
async function wizardAtReview(send) {
  const wizard = Dialogs.wizardSession(send);
  wizard.feed(WIZARD_STEP1, "w1:p3");
  wizard.pick(1);
  await wizard.next();
  wizard.feed(WIZARD_STEP2, "w1:p3");
  wizard.toggle(0);
  await wizard.next();
  return wizard;
}

test("wizardOf: only a well-formed wizard metadata object counts", () => {
  assert.deepEqual(Dialogs.wizardOf(WIZARD_STEP1), { step: 1, steps: 2 });
  assert.deepEqual(Dialogs.wizardOf(WIZARD_STEP2), { step: 2, steps: 2 });
  assert.equal(Dialogs.wizardOf(STRUCTURED), null);
  assert.equal(Dialogs.wizardOf({ unread: true, agent: "claude" }), null);
  assert.equal(Dialogs.wizardOf(null), null);
  assert.equal(
    Dialogs.wizardOf({ kind: "wizard_step", wizard: { step: 2 } }), null);
  assert.equal(
    Dialogs.wizardOf({ kind: "wizard_step", wizard: { step: 0, steps: 2 } }),
    null);
  assert.equal(
    Dialogs.wizardOf({ kind: "wizard_step", wizard: { step: 3, steps: 2 } }),
    null);
});

test("wizard: Next posts the captured step-1 option exactly once", async () => {
  const send = recordingSend();
  const wizard = Dialogs.wizardSession(send);
  wizard.feed(WIZARD_STEP1, "w1:p3");
  assert.equal(wizard.view().mode, "capturing");

  wizard.pick(1);
  const result = await wizard.next();

  assert.ok(result.ok);
  assert.equal(send.calls.length, 1);
  assert.deepEqual(send.calls[0], {
    pane_id: "w1:p3", fingerprint: "fp1", option: 1,
  });
  assert.equal(wizard.view().mode, "waiting");
  /* Waiting for the next step's dialog: no path posts again. */
  await wizard.next();
  await wizard.confirm();
  assert.equal(send.calls.length, 1);
});

test("wizard: an empty capture never posts", async () => {
  const send = recordingSend();
  const wizard = Dialogs.wizardSession(send);
  wizard.feed(WIZARD_STEP1, "w1:p3");

  const result = await wizard.next();

  assert.equal(result.ok, false);
  assert.equal(result.reason, "empty");
  assert.equal(send.calls.length, 0);
  assert.equal(wizard.view().mode, "capturing");
});

test("wizard: the last step stops at a review listing every answer", async () => {
  const send = recordingSend();
  const wizard = await wizardAtReview(send);

  assert.equal(send.calls.length, 1);  /* only step 1 left */
  const view = wizard.view();
  assert.equal(view.mode, "reviewing");
  assert.equal(view.steps, 2);
  assert.equal(view.answers.length, 2);
  assert.equal(view.answers[0].question, "Which fruit do you want?");
  assert.deepEqual(view.answers[0].labels, ["Pera"]);
  assert.equal(view.answers[0].submitted, true);
  assert.deepEqual(view.answers[1].labels, ["Cheese", "Pepperoni"]);
  assert.equal(view.answers[1].submitted, false);
});

test("wizard: Edit returns to a step's capture without posting", async () => {
  const send = recordingSend();
  const wizard = await wizardAtReview(send);

  /* PN-26 S1: the step still on screen and NOT yet sent is the one
   * Edit can return to (a sent step refuses — see the PN-26 S1 test). */
  wizard.edit(2);

  const view = wizard.view();
  assert.equal(view.mode, "capturing");
  assert.equal(view.current, 2);
  assert.equal(send.calls.length, 1);  /* nothing new posted */
  /* The capture is restored to what that step chose. */
  assert.equal(wizard.isSelected(0), true);
  assert.equal(wizard.isSelected(1), true);
});

test("wizard: Confirm sends the pending last step and finishes", async () => {
  const send = recordingSend();
  const wizard = await wizardAtReview(send);

  const result = await wizard.confirm();

  assert.ok(result.ok);
  assert.equal(send.calls.length, 2);
  assert.deepEqual(send.calls[1], {
    pane_id: "w1:p3", fingerprint: "fp2", choices: [0, 1],
  });
  const view = wizard.view();
  assert.equal(view.mode, "waiting");
  assert.equal(view.answers[1].submitted, true);
  /* The dialog leaving the pane completes the wizard (nothing pending). */
  wizard.feed(null, "w1:p3");
  assert.equal(wizard.view().mode, "idle");
});

test("wizard: a 409 changed response aborts with the card and no retries", async () => {
  const send = recordingSend({ ok: false, status: 409, body: {} });
  const wizard = Dialogs.wizardSession(send);
  wizard.feed(WIZARD_STEP1, "w1:p3");
  wizard.pick(0);

  const result = await wizard.next();

  assert.equal(result.ok, false);
  const view = wizard.view();
  assert.equal(view.mode, "aborted");
  assert.equal(view.error, "changed");
  assert.ok(/cambió/i.test(Dialogs.wizardChangedMessage()));
  /* No path posts again, and later dialogs do not restart the machine. */
  await wizard.next();
  await wizard.confirm();
  wizard.feed(WIZARD_STEP2, "w1:p3");
  assert.equal(send.calls.length, 1);
  assert.equal(wizard.view().mode, "aborted");
});

test("wizard: a next dialog that is not the expected step aborts", async () => {
  const send = recordingSend();
  const wizard = Dialogs.wizardSession(send);
  wizard.feed(WIZARD_STEP1, "w1:p3");
  wizard.pick(0);
  await wizard.next();

  const wrongStep = Object.assign({}, WIZARD_STEP2, {
    wizard: { step: 1, steps: 2 },
    fingerprint: "fpX",
  });
  wizard.feed(wrongStep, "w1:p3");

  assert.equal(wizard.view().mode, "aborted");
  await wizard.confirm();
  assert.equal(send.calls.length, 1);
});

test("wizard: while waiting, the un-advanced same screen is tolerated", async () => {
  const send = recordingSend();
  const wizard = Dialogs.wizardSession(send);
  wizard.feed(WIZARD_STEP1, "w1:p3");
  wizard.pick(1);
  await wizard.next();

  /* The pane's redraw lag: the SAME step, same fingerprint, again. */
  wizard.feed(WIZARD_STEP1, "w1:p3");
  assert.equal(wizard.view().mode, "waiting");

  wizard.feed(WIZARD_STEP2, "w1:p3");
  const view = wizard.view();
  assert.equal(view.mode, "capturing");
  assert.equal(view.current, 2);
});

test("wizard: Back rewinds only local selections, never a sent step", async () => {
  const send = recordingSend();
  const wizard = Dialogs.wizardSession(send);
  wizard.feed(WIZARD_STEP1, "w1:p3");

  /* Nothing marked yet on the first step: nothing to rewind. */
  let back = wizard.back();
  assert.deepEqual(back, { ok: false, reason: "first" });

  wizard.pick(1);
  back = wizard.back();
  assert.deepEqual(back, { ok: true });
  assert.equal(wizard.pickedIndex(), null);
  assert.equal(send.calls.length, 0);

  /* After a step was submitted, Back has nothing local to rewind and
   * says WHY: an already-sent step cannot be un-sent. */
  wizard.pick(0);
  await wizard.next();
  wizard.feed(WIZARD_STEP2, "w1:p3");
  wizard.toggle(2);
  back = wizard.back();
  assert.deepEqual(back, { ok: false, reason: "sent" });
});

/* ── PN-25: the stepper never ships a stale mark (S1), a refused step
 * aborts out loud (S2), and Back's paint inputs move with the local
 * marks (S3). ── */

test("wizard PN-25 S1: a same-step re-render with changed options resets the marks", async () => {
  const send = recordingSend();
  const wizard = Dialogs.wizardSession(send);
  const stepA = { ...WIZARD_STEP1, fingerprint: "fp-swap-a" };
  const stepB = {
    ...WIZARD_STEP1,
    options: [
      { label: "Pera_v2", description: "" },
      { label: "Manzana", description: "" },
    ],
    fingerprint: "fp-swap-b",
  };
  wizard.feed(stepA, "w1:p3");
  wizard.pick(0);

  const noticed = wizard.feed(stepB, "w1:p3");

  /* The machine announces the reset so the card can tell the operator. */
  assert.deepEqual(noticed, { optionsChanged: true });
  const view = wizard.view();
  assert.equal(view.mode, "capturing");      /* the stepper stays on the step */
  assert.equal(view.current, 1);
  assert.equal(wizard.pickedIndex(), null);  /* the stale pick is gone */
  assert.equal(view.structured.fingerprint, "fp-swap-b");
  /* A Next with nothing marked declines exactly as an empty step. */
  const result = await wizard.next();
  assert.deepEqual(result, { ok: false, reason: "empty" });
  assert.equal(send.calls.length, 0);        /* no stale POST ever leaves */
});

test("wizard PN-25 S1: identical options under a new fingerprint keep the marks", () => {
  const send = recordingSend();
  const wizard = Dialogs.wizardSession(send);
  wizard.feed(WIZARD_STEP1, "w1:p3");
  wizard.pick(0);

  const noticed = wizard.feed(
    { ...WIZARD_STEP1, fingerprint: "fp1b" }, "w1:p3");

  assert.equal(noticed, undefined);
  assert.equal(wizard.pickedIndex(), 0);
  assert.equal(wizard.view().structured.fingerprint, "fp1b");
});

test("wizard PN-25 S2: a refused first step stays aborted until a different fingerprint", async () => {
  const send = recordingSend({ ok: false, status: 409, body: {} });
  const wizard = Dialogs.wizardSession(send);
  wizard.feed(WIZARD_STEP1, "w1:p3");
  wizard.pick(1);
  await wizard.next();
  assert.equal(wizard.view().mode, "aborted");

  /* The stale step-1 screen (the repaint re-feeds it) must NOT
   * silently restart the machine. */
  wizard.feed(WIZARD_STEP1, "w1:p3");
  assert.equal(wizard.view().mode, "aborted");
  await wizard.next();
  assert.equal(send.calls.length, 1);  /* the refused step is never re-sent */

  /* A fresh step-1 wizard with a DIFFERENT fingerprint restarts it. */
  wizard.feed({ ...WIZARD_STEP1, fingerprint: "fp-new-wizard" }, "w1:p3");
  assert.equal(wizard.view().mode, "capturing");
  assert.equal(wizard.pickedIndex(), null);
});

test("wizard PN-25 S3: Back's paint inputs move as soon as the marks do", () => {
  const wizard = Dialogs.wizardSession(recordingSend());
  wizard.feed(WIZARD_STEP1, "w1:p3");

  const pristine = wizard.view();
  assert.equal(pristine.canBack, false);
  assert.equal(pristine.backReason, "first");
  assert.equal(typeof pristine.marksRevision, "number");
  const rev0 = pristine.marksRevision;

  wizard.pick(1);
  let view = wizard.view();
  assert.equal(view.canBack, true);
  assert.equal(view.backReason, "");
  assert.ok(view.marksRevision > rev0);
  const revPicked = view.marksRevision;

  /* Back clears the marks: disabled again, the revision moves with it. */
  assert.deepEqual(wizard.back(), { ok: true });
  view = wizard.view();
  assert.equal(view.canBack, false);
  assert.ok(view.marksRevision > revPicked);
  const revCleared = view.marksRevision;

  /* Typed text moves the revision too (the free-text row). */
  const textStep = {
    ...WIZARD_STEP1,
    options: [
      ...WIZARD_STEP1.options,
      { label: "Type something.", description: "", free_text: true },
    ],
    fingerprint: "fp-text",
  };
  wizard.feed(textStep, "w1:p3");
  assert.equal(wizard.setText("hola"), true);
  view = wizard.view();
  assert.equal(view.canBack, true);
  assert.ok(view.marksRevision > revCleared);
  assert.equal(wizard.freeTextValue(), "hola");
  const revText = view.marksRevision;

  /* A same-options re-render keeps the marks AND the revision: nothing
   * about Back's paint changed, so no repaint is needed. */
  wizard.feed({ ...textStep, fingerprint: "fp-text2" }, "w1:p3");
  view = wizard.view();
  assert.equal(view.marksRevision, revText);
  assert.equal(wizard.freeTextValue(), "hola");
  assert.equal(view.structured.fingerprint, "fp-text2");
});

/* ── PN-26: Edit works where it can (S1), the review shows what was
 * really sent (S2), and the abort card says why (S3). ── */

test("wizard PN-26 S1: the unsubmitted step edits; a sent step refuses", async () => {
  const send = recordingSend();
  const wizard = await wizardAtReview(send);

  /* The step still on screen and not yet sent: Edit restores its
   * marks, nothing is sent, and Next brings the review back with the
   * updated answer. */
  assert.equal(wizard.edit(2), true);
  assert.equal(wizard.view().mode, "capturing");
  assert.equal(wizard.isSelected(0), true);
  assert.equal(wizard.isSelected(1), true);
  wizard.toggle(0);  /* Cheese off: the answer changes */
  const next = await wizard.next();
  assert.ok(next.ok);
  assert.equal(send.calls.length, 1);  /* nothing was sent in between */
  assert.equal(wizard.view().mode, "reviewing");
  assert.deepEqual(wizard.view().answers[1].labels, ["Pepperoni"]);

  /* A step already sent cannot be edited in this wizard: it refuses
   * and nothing moves. */
  assert.equal(wizard.edit(1), false);
  assert.equal(wizard.view().mode, "reviewing");
  assert.equal(send.calls.length, 1);
});

/* A send whose answer the test holds back, so the machine can be fed
 * while the POST is in flight. */
function deferredSend() {
  const calls = [];
  let settle = null;
  const fn = function (payload) {
    calls.push(payload);
    return new Promise(function (resolve) { settle = resolve; });
  };
  fn.calls = calls;
  fn.resolveWith = function (result) { settle(result); };
  return fn;
}

test("wizard PN-26 S2: an accepted step records what was posted, not the re-seeded capture", async () => {
  const send = deferredSend();
  const wizard = Dialogs.wizardSession(send);
  wizard.feed(WIZARD_STEP1, "w1:p3");
  wizard.pick(1);

  const pending = wizard.next();  /* the POST is in flight */
  /* While it flies, the same step re-reads with DIFFERENT options and
   * the capture is re-seeded (PN-25 S1's reset). */
  const noticed = wizard.feed({
    ...WIZARD_STEP1,
    options: [
      { label: "Pera_v2", description: "" },
      { label: "Manzana", description: "" },
    ],
    fingerprint: "fp1-raced",
  }, "w1:p3");
  assert.deepEqual(noticed, { optionsChanged: true });

  send.resolveWith({ ok: true, status: 200, body: {} });
  const result = await pending;
  assert.ok(result.ok);

  /* The accepted record is what was POSTED: the pick, on the options
   * it was picked on — not the re-seeded (empty) capture. */
  const view = wizard.view();
  assert.equal(view.answers[0].submitted, true);
  assert.equal(view.answers[0].question, "Which fruit do you want?");
  assert.deepEqual(view.answers[0].labels, ["Pera"]);
});

/* One wizard run aborted by the send outcome the test chooses. */
async function wizardAbortedBy(sendResult, networkDown) {
  const send = networkDown
    ? function () { return Promise.reject(new Error("network down")); }
    : recordingSend(sendResult);
  const wizard = Dialogs.wizardSession(send);
  wizard.feed(WIZARD_STEP1, "w1:p3");
  wizard.pick(0);
  const result = await wizard.next();
  return { wizard, result };
}

test("wizard PN-26 S3: a failed send says why; the server's refusal keeps the changed card", async () => {
  /* A network error: the answer could not be sent, nothing more was. */
  const net = await wizardAbortedBy(null, true);
  assert.equal(net.result.ok, false);
  assert.equal(net.wizard.view().error, "fail");
  const failed = Dialogs.wizardAbortMessage("fail");
  assert.ok(/no se pudo enviar/i.test(failed));
  assert.ok(/No se envió nada/.test(failed));
  assert.notEqual(failed, Dialogs.wizardChangedMessage());

  /* A non-409 error status is the same failure. */
  const http = await wizardAbortedBy({ ok: false, status: 500, body: {} }, false);
  assert.equal(http.wizard.view().error, "fail");
  assert.equal(Dialogs.wizardAbortMessage("fail"), failed);

  /* The server's 409 refusal keeps today's message. */
  const refused = await wizardAbortedBy({ ok: false, status: 409, body: {} }, false);
  assert.equal(refused.wizard.view().error, "changed");
  assert.equal(Dialogs.wizardAbortMessage("changed"),
    Dialogs.wizardChangedMessage());
});

test("wizard chrome: translated labels with Spanish fallbacks", () => {
  assert.equal(Dialogs.wizardProgressLabel(1, 2), "Paso 1 de 2");
  assert.equal(Dialogs.wizardNextLabel(), "Siguiente");
  assert.equal(Dialogs.wizardBackLabel(), "Atrás");
  assert.ok(/enviad/.test(Dialogs.wizardBackDisabledReason("sent")));
  assert.ok(/nada/i.test(Dialogs.wizardBackDisabledReason("first")));
  assert.ok(/revis/i.test(Dialogs.wizardReviewTitle()));
  assert.ok(/confirmar/i.test(Dialogs.wizardConfirmLabel()));
  assert.equal(Dialogs.wizardEditLabel(), "Editar");
  assert.ok(/cambió/i.test(Dialogs.wizardChangedMessage()));
  /* PN-26: the sent-step note and the failed-send message. */
  assert.ok(/enviad/.test(Dialogs.wizardEditSentNote()));
  assert.ok(/no se pudo enviar/i.test(Dialogs.wizardSendFailedMessage()));
  assert.equal(Dialogs.wizardAbortMessage("fail"),
    Dialogs.wizardSendFailedMessage());
  assert.equal(Dialogs.wizardAbortMessage("changed"),
    Dialogs.wizardChangedMessage());
  assert.equal(Dialogs.wizardAbortMessage(undefined),
    Dialogs.wizardChangedMessage());

  Dialogs.useTranslator(function (key) {
    return ({
      "dialogs.wizard_progress": "Step {step} of {steps}",
      "dialogs.wizard_next": "Next",
      "dialogs.wizard_back": "Back",
      "dialogs.wizard_back_sent": "Sent steps cannot be undone.",
      "dialogs.wizard_review_title": "Review your answers",
      "dialogs.wizard_confirm": "Confirm and send",
      "dialogs.wizard_edit": "Edit",
      "dialogs.wizard_changed": "The wizard changed; nothing further was sent.",
      "dialogs.wizard_edit_sent": "Sent steps cannot be edited.",
      "dialogs.wizard_send_failed":
        "The answer could not be sent; nothing more was sent.",
    })[key] || key;
  });
  assert.equal(Dialogs.wizardProgressLabel(2, 3), "Step 2 of 3");
  assert.equal(Dialogs.wizardNextLabel(), "Next");
  assert.equal(Dialogs.wizardBackLabel(), "Back");
  assert.equal(Dialogs.wizardBackDisabledReason("sent"),
    "Sent steps cannot be undone.");
  assert.equal(Dialogs.wizardReviewTitle(), "Review your answers");
  assert.equal(Dialogs.wizardConfirmLabel(), "Confirm and send");
  assert.equal(Dialogs.wizardEditLabel(), "Edit");
  assert.ok(/changed/.test(Dialogs.wizardChangedMessage()));
  assert.equal(Dialogs.wizardEditSentNote(), "Sent steps cannot be edited.");
  assert.equal(
    Dialogs.wizardSendFailedMessage(),
    "The answer could not be sent; nothing more was sent.");
  Dialogs.useTranslator(null);
});

/* ── parity-f7d S2: the model picker card + the "Cambiar modelo"
 * affordance. The card is the SAME generic option surface (recipes
 * stay server-side); the affordance decides whether the sheet offers
 * the switch and which command the reply path sends. */

const MODEL_PICKER = {
  agent: "claude",
  kind: "model_picker",
  question: "Select model",
  options: [
    { label: "Default (recommended) ✔", description: "Opus 5 with 1M context" },
    { label: "Opus (1M context)", description: "Opus 5 with 1M context" },
    { label: "Fable", description: "Fable 5" },
    { label: "Sonnet", description: "Sonnet 5" },
    { label: "Haiku", description: "Haiku 4.5" },
  ],
  fingerprint: "mp1",
  recipe: "walk",
};

test("isModelPicker: only a claimed, non-unread model_picker payload", () => {
  assert.equal(Dialogs.isModelPicker(MODEL_PICKER), true);
  assert.equal(Dialogs.isModelPicker(STRUCTURED), false);
  assert.equal(Dialogs.isModelPicker(null), false);
  assert.equal(Dialogs.isModelPicker({ unread: true, kind: "model_picker" }), false);
});

test("model picker card: the generic buttons render every option", () => {
  const buttons = Dialogs.buttonsFor(MODEL_PICKER);
  assert.equal(buttons.length, 5);
  assert.deepEqual(
    buttons.map((b) => b.label),
    ["Default (recommended) ✔", "Opus (1M context)", "Fable", "Sonnet", "Haiku"]);
  // No executable material rides the payload — a tap names an index.
  assert.ok(buttons.every((b) => !("keys" in b)));
});

test("modelPickerTitle: the card's own chrome", () => {
  assert.equal(Dialogs.modelPickerTitle(), "Cambiar modelo");
});

test("modelSwitchOffer: only harnesses with a verified picker command", () => {
  assert.deepEqual(Dialogs.modelSwitchOffer("claude"), {
    command: "/model", label: "Cambiar modelo",
  });
  assert.deepEqual(Dialogs.modelSwitchOffer("grok"), {
    command: "/model", label: "Cambiar modelo",
  });
  assert.deepEqual(Dialogs.modelSwitchOffer("omp"), {
    command: "/switch", label: "Cambiar modelo",
  });
  // pi draws omp's Switch Model box (same TUI): /switch opens it.
  assert.deepEqual(Dialogs.modelSwitchOffer("pi"), {
    command: "/switch", label: "Cambiar modelo",
  });
  // opencode 1.19.5, live-verified: the composer command is /models
  // (/model only filters the command palette).
  assert.deepEqual(Dialogs.modelSwitchOffer("opencode"), {
    command: "/models", label: "Cambiar modelo",
  });
  assert.deepEqual(Dialogs.modelSwitchOffer("opencode2"), {
    command: "/models", label: "Cambiar modelo",
  });
  // agy 1.5.18, live-verified 2026-11-26 (POST-09): /model opens the
  // Switch Model picker; both pane spellings route.
  assert.deepEqual(Dialogs.modelSwitchOffer("antigravity"), {
    command: "/model", label: "Cambiar modelo",
  });
  assert.deepEqual(Dialogs.modelSwitchOffer("agy"), {
    command: "/model", label: "Cambiar modelo",
  });
  assert.equal(Dialogs.modelSwitchOffer("codex"), null);
  assert.equal(Dialogs.modelSwitchOffer(""), null);
  assert.equal(Dialogs.modelSwitchOffer(null), null);
});

test("modelSwitchPayload: the plain reply body, command verbatim", () => {
  assert.deepEqual(Dialogs.modelSwitchPayload("w1:p3", "/model"), {
    pane_id: "w1:p3",
    text: "/model",
  });
});

test("model switch toasts", () => {
  assert.match(Dialogs.modelSwitchOpenedToast("Claude"), /selector/);
  assert.match(Dialogs.modelSwitchNoneToast(), /no puede cambiar/);
});

/* ── model picker search + scroll (2026-11-19 operator report: "no me
 * deja hacer scroll… incluiría un buscador… un autocomplete… si clico
 * tiene que seleccionarse"). The filter is PURE and client-side; a
 * filtered row always answers with its ORIGINAL option index. */

const OPENCODE_PICKER = {
  agent: "opencode",
  kind: "model_picker",
  question: "Select model",
  options: [
    { label: "Qwen3.8 Max OpenCode Go", model: "Qwen3.8 Max", provider: "OpenCode Go" },
    { label: "GPT-5.6 Terra OpenAI", model: "GPT-5.6 Terra", provider: "OpenAI" },
    { label: "Claude Opus 5.5 Anthropic", model: "Claude Opus 5.5", provider: "Anthropic", current: true },
    { label: "Ñandú Pro DeepSeek", model: "Ñandú Pro", provider: "DeepSeek" },
    { label: "GLM-5.3 Z.AI Coding Plan", model: "GLM-5.3", provider: "Z.AI Coding Plan" },
  ],
  fingerprint: "oc1",
  recipe: "walk",
};

test("modelPickerRows: clean model, provider, current — original indexes", () => {
  const rows = Dialogs.modelPickerRows(OPENCODE_PICKER);
  assert.deepEqual(
    rows.map((r) => [r.index, r.model, r.provider, r.current]),
    [
      [0, "Qwen3.8 Max", "OpenCode Go", false],
      [1, "GPT-5.6 Terra", "OpenAI", false],
      [2, "Claude Opus 5.5", "Anthropic", true],
      [3, "Ñandú Pro", "DeepSeek", false],
      [4, "GLM-5.3", "Z.AI Coding Plan", false],
    ]);
});

test("modelPickerRows: a harness without model/provider falls back to label + description", () => {
  const rows = Dialogs.modelPickerRows(MODEL_PICKER);
  assert.equal(rows[2].model, "Fable");
  assert.equal(rows[2].provider, "Fable 5");
  assert.equal(Dialogs.modelPickerRows(STRUCTURED), null);
  assert.equal(Dialogs.modelPickerRows(null), null);
});

test("filterModelRows: case-insensitive substring over the model name", () => {
  const rows = Dialogs.modelPickerRows(OPENCODE_PICKER);
  assert.deepEqual(
    Dialogs.filterModelRows(rows, "GPT").map((r) => r.index), [1]);
  assert.deepEqual(
    Dialogs.filterModelRows(rows, "opus").map((r) => r.index), [2]);
});

test("filterModelRows: accent-insensitive both ways", () => {
  const rows = Dialogs.modelPickerRows(OPENCODE_PICKER);
  assert.deepEqual(
    Dialogs.filterModelRows(rows, "nandu").map((r) => r.index), [3]);
  assert.deepEqual(
    Dialogs.filterModelRows(rows, "ÑANDÚ").map((r) => r.index), [3]);
});

test("filterModelRows: provider is secondary searchable text", () => {
  const rows = Dialogs.modelPickerRows(OPENCODE_PICKER);
  assert.deepEqual(
    Dialogs.filterModelRows(rows, "anthropic").map((r) => r.index), [2]);
  // Every token must match somewhere (model or provider).
  assert.deepEqual(
    Dialogs.filterModelRows(rows, "terra openai").map((r) => r.index), [1]);
  assert.deepEqual(
    Dialogs.filterModelRows(rows, "terra anthropic").map((r) => r.index), []);
});

test("filterModelRows: empty / blank query keeps every row in order", () => {
  const rows = Dialogs.modelPickerRows(OPENCODE_PICKER);
  assert.deepEqual(
    Dialogs.filterModelRows(rows, "").map((r) => r.index), [0, 1, 2, 3, 4]);
  assert.deepEqual(
    Dialogs.filterModelRows(rows, "   ").map((r) => r.index), [0, 1, 2, 3, 4]);
  assert.deepEqual(
    Dialogs.filterModelRows(rows, null).map((r) => r.index), [0, 1, 2, 3, 4]);
});

test("filterModelRows: a filtered row keeps the ORIGINAL index a tap sends", () => {
  const rows = Dialogs.modelPickerRows(OPENCODE_PICKER);
  const hit = Dialogs.filterModelRows(rows, "glm")[0];
  assert.equal(hit.index, 4);
  assert.deepEqual(
    Dialogs.answerPayload("w1:p4", "oc1", hit.index),
    { pane_id: "w1:p4", fingerprint: "oc1", option: 4 });
});

test("model picker search chrome is translatable text", () => {
  assert.equal(Dialogs.modelSearchPlaceholder(), "Buscar modelo…");
  assert.equal(Dialogs.modelSearchNone(), "Ningún modelo coincide.");
});

/* ── the full opencode catalog (GET /pane/models) ─────────────────────
 * The on-screen picker paints only a window of its list; the PWA card
 * lists the FULL connected catalog and answers a tap by NAME. */

const CATALOG = [
  { id: "opencode-go/glm-5.3", name: "GLM-5.3", provider: "opencode-go",
    provider_name: "OpenCode Go", current: false },
  { id: "zai-coding-plan/glm-5.3", name: "GLM-5.3", provider: "zai-coding-plan",
    provider_name: "Z.AI Coding Plan", current: false },
  { id: "anthropic/claude-opus-5-5", name: "Claude Opus 5.5", provider: "anthropic",
    provider_name: "Anthropic", current: true },
];

test("wantsModelCatalog: only an opencode model picker asks for the catalog", () => {
  assert.equal(Dialogs.wantsModelCatalog(OPENCODE_PICKER), true);
  assert.equal(
    Dialogs.wantsModelCatalog({ ...OPENCODE_PICKER, agent: "opencode2" }), true);
  // POST-09: the agy card asks for the catalog too (the structured
  // payload's agent is the recognizer's canonical "antigravity").
  assert.equal(
    Dialogs.wantsModelCatalog({ ...OPENCODE_PICKER, agent: "antigravity" }), true);
  assert.equal(Dialogs.wantsModelCatalog({ ...OPENCODE_PICKER, agent: "claude" }), false);
  assert.equal(Dialogs.wantsModelCatalog(STRUCTURED), false);
  assert.equal(Dialogs.wantsModelCatalog({ ...OPENCODE_PICKER, unread: true }), false);
  assert.equal(Dialogs.wantsModelCatalog(null), false);
});

test("modelCatalogRows: display name, provider name, current — catalog order kept", () => {
  const rows = Dialogs.modelCatalogRows(CATALOG);
  assert.deepEqual(
    rows.map((r) => [r.index, r.model, r.provider, r.current]),
    [
      [0, "GLM-5.3", "OpenCode Go", false],
      [1, "GLM-5.3", "Z.AI Coding Plan", false],
      [2, "Claude Opus 5.5", "Anthropic", true],
    ]);
});

test("modelCatalogRows: garbage in, nothing out (never a throw)", () => {
  assert.deepEqual(Dialogs.modelCatalogRows(null), []);
  assert.deepEqual(Dialogs.modelCatalogRows({}), []);
  assert.deepEqual(
    Dialogs.modelCatalogRows([null, 3, { id: "x" }, { name: "" }, CATALOG[0]])
      .map((r) => r.model),
    ["GLM-5.3"]);
});

test("modelCatalogRows: an unnamed provider falls back to its id", () => {
  const rows = Dialogs.modelCatalogRows([
    { id: "mystery/unnamed", name: "unnamed", provider: "mystery", current: false },
  ]);
  assert.equal(rows[0].provider, "mystery");
});

test("modelCatalogRows: with no catalog current, the screen's current row marks it", () => {
  const noCurrent = CATALOG.map((m) => ({ ...m, current: false }));
  const rows = Dialogs.modelCatalogRows(noCurrent, OPENCODE_PICKER);
  // OPENCODE_PICKER's current is "Claude Opus 5.5" / "Anthropic".
  assert.deepEqual(rows.map((r) => r.current), [false, false, true]);
  // An ambiguous screen current (same name, no provider) marks nothing.
  const ambiguous = {
    ...OPENCODE_PICKER,
    options: [{ label: "GLM-5.3", model: "GLM-5.3", provider: "", current: true }],
  };
  assert.deepEqual(
    Dialogs.modelCatalogRows(noCurrent, ambiguous).map((r) => r.current),
    [false, false, false]);
});

test("filterModelRows works over a 264-entry catalog (name, provider, tokens)", () => {
  const many = [];
  for (let i = 0; i < 264; i++) {
    many.push({
      id: `p${i % 12}/model-${i}`, name: `Model ${i}`, provider: `p${i % 12}`,
      provider_name: `Provider ${i % 12}`, current: false,
    });
  }
  many.push({ id: "opencode-go/glm-5.3", name: "GLM-5.3", provider: "opencode-go",
              provider_name: "OpenCode Go", current: false });
  const rows = Dialogs.modelCatalogRows(many);
  assert.equal(rows.length, 265);
  assert.equal(Dialogs.filterModelRows(rows, "").length, 265);
  assert.deepEqual(
    Dialogs.filterModelRows(rows, "glm opencode").map((r) => r.model), ["GLM-5.3"]);
  assert.deepEqual(
    Dialogs.filterModelRows(rows, "opencode go").map((r) => r.model), ["GLM-5.3"]);
  assert.equal(Dialogs.filterModelRows(rows, "model 263").length, 1);
  assert.equal(Dialogs.filterModelRows(rows, "zzz").length, 0);
});

test("catalogAnswerPayload: the guarded endpoint's model_name form, no option", () => {
  const row = Dialogs.modelCatalogRows(CATALOG)[1];
  assert.deepEqual(
    Dialogs.catalogAnswerPayload("w1:p4", "fp1", row),
    { pane_id: "w1:p4", fingerprint: "fp1", model_name: "GLM-5.3",
      provider_name: "Z.AI Coding Plan" });
  const bare = { index: 0, model: "Solo", provider: "", current: false };
  const payload = Dialogs.catalogAnswerPayload("w1:p4", "fp1", bare);
  assert.deepEqual(payload, { pane_id: "w1:p4", fingerprint: "fp1", model_name: "Solo" });
  assert.ok(!("option" in payload) && !("provider_name" in payload));
});

test("modelCatalogUrl: the read route for one exact pane", () => {
  assert.equal(Dialogs.modelCatalogUrl("w1:p4"), "/pane/models?pane_id=w1%3Ap4");
});

/* ── PN-19b: the server's `unavailable_reason` signal ─────────────────
 * Only an unsupported Claude multiselect checkbox row carries
 * `options[i].unavailable_reason` (display-only; no key recipes ride
 * the payload). The page NEVER decides a row is unsupported on its
 * own: it only renders what the server marks. The row shows the
 * terminal's checked state, can never enter the local toggling, and
 * a submit that reaches it refused (409 unsupported_checkbox) gets
 * its own honest line — not the "dialog changed" one. */

const UNAVAILABLE_MULTI = {
  agent: "claude",
  kind: "multiselect",
  question: "¿Qué tipos de pruebas quieres ejecutar en este repo?",
  options: [
    { label: "Cheese", description: "", checked: false },
    {
      label: "Locked off", description: "", checked: false,
      unavailable_reason: "unsupported_checkbox",
    },
    {
      label: "Locked on", description: "", checked: true,
      unavailable_reason: "unsupported_checkbox",
    },
    { label: "Submit", description: "", checked: null },
  ],
  fingerprint: "m19b",
  recipe: "keys",
};

test("selectionModel: a row the server marked unavailable never enters the local toggling", () => {
  const model = Dialogs.selectionModel(UNAVAILABLE_MULTI.options);
  model.toggle(1);  // unavailable, unchecked: refused — the state cannot move
  assert.equal(model.isSelected(1), false);
  assert.deepEqual(model.choices(), [2]);  // only the terminal's own precheck
  model.toggle(0);  // a supported row still toggles as today
  model.toggle(2);  // unavailable AND prechecked: still refused
  assert.deepEqual(model.choices(), [0, 2]);
});

test("selectionModel sync: an unavailable row follows the agent's fresh state", () => {
  const model = Dialogs.selectionModel(UNAVAILABLE_MULTI.options);
  /* The terminal unchecked its own prechecked row: the mark follows
   * the screen (the row was never locally edited, so nothing holds it). */
  const fresh = UNAVAILABLE_MULTI.options.map((option, index) =>
    index === 2 ? { ...option, checked: false } : { ...option });
  assert.equal(model.sync(fresh), true);
  assert.deepEqual(model.choices(), []);
});

test("wizard: an unavailable checkbox row never enters the step's toggling and the precheck rides the payload", async () => {
  const send = recordingSend();
  const wizard = Dialogs.wizardSession(send);
  const step = Object.assign({}, WIZARD_STEP2, {
    options: [
      { label: "Cheese", description: "", checked: false },
      {
        label: "Locked on", description: "", checked: true,
        unavailable_reason: "unsupported_checkbox",
      },
      { label: "Submit", description: "", checked: null },
    ],
  });
  wizard.feed(step, "w1:p3");
  wizard.toggle(1);  // routed to the capture, but the model refuses the flip
  assert.equal(wizard.isSelected(1), true);  // the terminal's precheck stands
  wizard.toggle(0);
  assert.equal(wizard.isSelected(0), true);
  await wizard.next();  // last step: stops at the review
  const result = await wizard.confirm();
  assert.ok(result.ok);
  assert.deepEqual(send.calls[0],
    { pane_id: "w1:p3", fingerprint: "fp2", choices: [0, 1] });
});

test("selectionModel: the submitted choices stay honest with unavailable rows", () => {
  const model = Dialogs.selectionModel(UNAVAILABLE_MULTI.options);
  /* The prechecked unavailable row rides the payload (the terminal
   * shows it checked); an unchecked one can never enter. */
  assert.deepEqual(Dialogs.choicesPayload("w1:p3", "m19b", model.choices()),
    { pane_id: "w1:p3", fingerprint: "m19b", choices: [2] });
});

test("selectionModel: a supported-only selection sends exactly today's payload", () => {
  const model = Dialogs.selectionModel(MULTI.options);
  model.toggle(0);
  model.toggle(2);  // MULTI's Pepperoni precheck rides along, as today
  assert.deepEqual(Dialogs.choicesPayload("w1:p3", "m1234", model.choices()),
    { pane_id: "w1:p3", fingerprint: "m1234", choices: [0, 1, 2] });
});

test("statusFor: the structured unsupported_checkbox refusal gets its own honest line", () => {
  /* The REAL wire shape: FastAPI wraps HTTPException's detail, so the
   * parsed body is {"detail": {reason, message}} (probe with
   * fastapi.testclient; server.py raises at the answer endpoint with
   * no custom handler). */
  const status = Dialogs.statusFor(
    { status: 409,
      body: { detail: { reason: "unsupported_checkbox",
                        message: "This checkbox cannot be answered safely." } } },
    ["A"]);
  /* It says why (this checkbox cannot be changed from here) and that
   * nothing was sent — never the "dialog changed" misread. */
  assert.ok(/no se envió nada/.test(status));
  assert.ok(/casilla/i.test(status));
  assert.ok(!/cambió/i.test(status));
  Dialogs.useTranslator(function (key) {
    return key === "dialogs.unsupported_checkbox"
      ? "A checkbox here cannot be changed from here; nothing was sent."
      : key;
  });
  assert.ok(/nothing was sent/.test(Dialogs.statusFor(
    { status: 409, body: { detail: { reason: "unsupported_checkbox" } } }, ["A"])));
  Dialogs.useTranslator(null);
});

test("statusFor: a string-detail 409 keeps the changed line; 422 and 502 paths unchanged", () => {
  assert.ok(/cambió/i.test(Dialogs.statusFor({ status: 409 }, ["A"])));
  /* The real drift refusal rides wrapped too: {"detail": "..."}. */
  assert.ok(/cambió/i.test(Dialogs.statusFor(
    { status: 409, body: { detail: "El diálogo cambió antes de responder." } }, ["A"])));
  assert.ok(/teclado/.test(Dialogs.statusFor({ status: 422 }, ["A"])));
  assert.ok(/teclado/.test(Dialogs.statusFor({ status: 502 }, ["A"])));
});

/* ---- PN-21 S2: feedback.focused — disabled options with a cause ---- */

const FOCUSED_WIZARD = {
  agent: "codex",
  kind: "wizard_step",
  wizard: { step: 1, steps: 1 },
  feedback: { focused: true, cause: "notes_own_keyboard" },
  question: "Tabs or spaces?",
  options: [
    { label: "Tabs (Recommended)", description: "Indent code with tab characters." },
    { label: "Spaces", description: "Indent code with space characters." },
  ],
  fingerprint: "fpnotes",
  recipe: "walk",
};

test("focusedFeedbackOf: the focused cause only on focused dialogs", () => {
  assert.deepEqual(
    Dialogs.focusedFeedbackOf(FOCUSED_WIZARD),
    { cause: "notes_own_keyboard",
      note: "El campo de notas del agente tiene el foco: ningún botón puede responder con seguridad." });
  /* Absent field, unread card, not-focused, junk: all null. */
  assert.equal(Dialogs.focusedFeedbackOf(STRUCTURED), null);
  assert.equal(Dialogs.focusedFeedbackOf(
    { unread: true, agent: "codex",
      feedback: { focused: true, cause: "x" } }), null);
  assert.equal(Dialogs.focusedFeedbackOf(
    Object.assign({}, STRUCTURED,
      { feedback: { focused: false, cause: "x" } })), null);
  assert.equal(Dialogs.focusedFeedbackOf(null), null);
  /* An unknown cause key still counts as focused; the note falls
   * back to the built-in line. */
  assert.deepEqual(
    Dialogs.focusedFeedbackOf(
      Object.assign({}, FOCUSED_WIZARD,
        { feedback: { focused: true, cause: "mystery" } })).cause,
    "mystery");
});

test("focusedFeedbackOf: the cause key translates through the page language", () => {
  Dialogs.useTranslator(function (key) {
    return key === "dialogs.focused_notes_own_keyboard"
      ? "The agent's notes field has focus; no button can answer safely."
      : key;
  });
  assert.equal(
    Dialogs.focusedFeedbackOf(FOCUSED_WIZARD).note,
    "The agent's notes field has focus; no button can answer safely.");
  Dialogs.useTranslator(null);
});

test("wizardOf: a focused wizard payload is never a wizard", () => {
  assert.equal(Dialogs.wizardOf(FOCUSED_WIZARD), null);
});

test("wizard: an idle machine never captures a focused payload", () => {
  const wizard = Dialogs.wizardSession(recordingSend());
  wizard.feed(FOCUSED_WIZARD, "w1:p3");

  assert.equal(wizard.view().mode, "idle");
  assert.equal(wizard.pick(0), false);
});

test("wizard: a focused payload mid-capture aborts honestly, nothing posts", async () => {
  const send = recordingSend();
  const wizard = Dialogs.wizardSession(send);
  wizard.feed(WIZARD_STEP1, "w1:p3");
  wizard.pick(1);

  /* The notes box opened while the operator was deciding. */
  wizard.feed(Object.assign({}, FOCUSED_WIZARD,
    { wizard: { step: 1, steps: 2 }, fingerprint: "fpnotes" }), "w1:p3");

  assert.equal(wizard.view().mode, "aborted");
  assert.equal(send.calls.length, 0);
});

test("wizard: pick/toggle/setText refuse a focused capture", () => {
  const wizard = Dialogs.wizardSession(recordingSend());
  wizard.feed(WIZARD_STEP1, "w1:p3");
  /* Force the capture's own dialog into the focused state (the belt
   * behind the feed seam: the machine aborts before a focused payload
   * can normally be captured). */
  wizard.view().structured.feedback = { focused: true, cause: "notes_own_keyboard" };

  assert.equal(wizard.pick(0), false);
  assert.equal(wizard.pickedIndex(), null);
});
