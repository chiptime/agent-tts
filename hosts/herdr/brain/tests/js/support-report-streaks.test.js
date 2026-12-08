/* POST-13B: the volatile per-pane streak of consecutive composer send
 * failures behind the "Prepare support report?" card. Pure logic lives
 * in send-track.js (same discipline as the tracker map); app.js owns
 * the wiring (sendComposerReply outcomes) and the DOM. No persistence:
 * a page reload resets every streak — the offer is a hint about the
 * current session, not state worth keeping. */

const test = require("node:test");
const assert = require("node:assert");

const mod = require("../../src/herdr_brain/static/send-track.js");
const SendTrack = mod.SendTrack;

test("three consecutive failures open the offer, fewer do not", () => {
  const streaks = SendTrack.createFailureStreaks();
  assert.equal(streaks.shouldOffer("w1:p2"), false);
  assert.equal(streaks.recordFailure("w1:p2"), 1);
  assert.equal(streaks.shouldOffer("w1:p2"), false);
  assert.equal(streaks.recordFailure("w1:p2"), 2);
  assert.equal(streaks.shouldOffer("w1:p2"), false);
  assert.equal(streaks.recordFailure("w1:p2"), 3);
  assert.equal(streaks.shouldOffer("w1:p2"), true);
});

test("a success resets the streak and clears a dismissal", () => {
  const streaks = SendTrack.createFailureStreaks();
  for (let i = 0; i < 3; i++) streaks.recordFailure("w1:p2");
  streaks.dismiss("w1:p2");
  assert.equal(streaks.shouldOffer("w1:p2"), false);
  assert.equal(streaks.recordSuccess("w1:p2"), 0);
  assert.equal(streaks.count("w1:p2"), 0);
  // The cleared dismissal lets a NEW full streak offer again.
  for (let i = 0; i < 3; i++) streaks.recordFailure("w1:p2");
  assert.equal(streaks.shouldOffer("w1:p2"), true);
});

test("a dismissal holds through extra failures until a success", () => {
  const streaks = SendTrack.createFailureStreaks();
  for (let i = 0; i < 3; i++) streaks.recordFailure("w1:p2");
  streaks.dismiss("w1:p2");
  assert.equal(streaks.shouldOffer("w1:p2"), false);
  streaks.recordFailure("w1:p2"); // 4th
  streaks.recordFailure("w1:p2"); // 5th — no re-nagging
  assert.equal(streaks.shouldOffer("w1:p2"), false);
  assert.equal(streaks.count("w1:p2"), 5); // the streak keeps counting
});

test("streaks are per-pane and unknown panes read zero", () => {
  const streaks = SendTrack.createFailureStreaks();
  for (let i = 0; i < 3; i++) streaks.recordFailure("w1:p2");
  assert.equal(streaks.count("w1:p3"), 0);
  assert.equal(streaks.shouldOffer("w1:p3"), false);
  streaks.recordFailure("w1:p3");
  assert.equal(streaks.count("w1:p2"), 3);
  assert.equal(streaks.count("w1:p3"), 1);
});

test("the threshold is configurable for tests", () => {
  const streaks = SendTrack.createFailureStreaks({ threshold: 2 });
  streaks.recordFailure("w1:p2");
  assert.equal(streaks.shouldOffer("w1:p2"), false);
  streaks.recordFailure("w1:p2");
  assert.equal(streaks.shouldOffer("w1:p2"), true);
});

test("pane ids are normalized to strings", () => {
  const streaks = SendTrack.createFailureStreaks();
  streaks.recordFailure(2);
  assert.equal(streaks.count("2"), 1);
  assert.equal(streaks.shouldOffer(2), false); // 1 < 3
  streaks.recordFailure(2);
  streaks.recordFailure(2);
  assert.equal(streaks.shouldOffer(2), true);
});
