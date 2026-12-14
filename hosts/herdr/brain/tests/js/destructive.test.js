/* node --test suite for the destructive-command guard.

 The guard is an analyzer: the input is split into shell segments,
 tokenized, and named rules vote over the tokens. The suite pins the
 detected set, the innocent look-alikes, and the analyzer's structural
 guarantees (separator scoping, quote handling, rule priority). */

const test = require("node:test");
const assert = require("node:assert");
const {
  isDestructiveInput,
  DESTRUCTIVE_RULES,
} = require("../../src/herdr_brain/static/destructive.js");

/* ---- the detected set: each rule fires with its own reason ---- */

test("each destructive rule is detected with its own reason", () => {
  const cases = [
    ["rm -rf /tmp/x", "rm -r"],
    ["rm --recursive build", "rm -r"],
    ["git push --force origin main", "git push --force"],
    ["git push -f", "git push --force"],
    ["sudo apt update", "sudo"],
    ["cargo publish --force", "--force"],
    ["dd if=/dev/zero of=/dev/sda", "dd if="],
    ["mkfs.ext4 /dev/sdb", "mkfs"],
    ["> /etc/passwd", "redirect"],
    [":> /var/log/syslog", "redirect"],
  ];
  for (const [text, expected] of cases) {
    const reason = isDestructiveInput(text);
    assert.ok(reason && reason.includes(expected), `${text} -> ${reason}`);
  }
});

/* ---- innocent look-alikes stay clean ---- */

test("innocent look-alikes do not trigger", () => {
  for (const text of [
    "assume",
    "sudoku",
    "forced",
    "ls -la",
    "grep -r foo .",
    "rm file.txt",
    "echo hi > out.txt",
    "please run the tests",
  ]) {
    assert.strictEqual(isDestructiveInput(text), null, text);
  }
});

/* ---- segmentation: flags never leak across a separator ---- */

test("a rule never crosses a command separator", () => {
  // An -r belonging to a later command is not rm's flag…
  assert.strictEqual(isDestructiveInput("echo hi; rm file.txt"), null);
  assert.strictEqual(isDestructiveInput("rm file.txt; grep -r foo ."), null);
  assert.strictEqual(isDestructiveInput("rm file.txt && ls -r"), null);
  // …and an if= after a separator is not dd's argument.
  assert.strictEqual(isDestructiveInput("dd of=img.bin; xxd if=rom.bin"), null);
  assert.strictEqual(isDestructiveInput("cat if=x && dd of=y"), null);
});

test("a separator inside quotes does not split the segment, but the words stay visible", () => {
  // The quoted ";" is text, so this is one echo segment — and the words
  // inside the quotes are still tokens the rules see (sudo fires).
  assert.ok(isDestructiveInput('echo "hi; sudo reboot"').includes("sudo"));
  // A quoted command line handed to a shell is inspected like any other.
  assert.ok(isDestructiveInput('bash -c "sudo rm -rf /"').includes("rm -r"));
});

/* ---- rules evaluate tokens, not substrings ---- */

test("flag and keyword rules match whole tokens", () => {
  // --force is a token, not a substring of a longer word.
  assert.strictEqual(isDestructiveInput("echo not--force"), null);
  assert.strictEqual(isDestructiveInput("grep --force-overrides ."), null);
  // rm and sudo are words, not fragments (assume/sudoku stay clean).
  assert.strictEqual(isDestructiveInput("xmkfs"), null);
});

test("flags are found wherever they stand after the program word", () => {
  assert.ok(isDestructiveInput("rm -r -f build").includes("rm -r"));
  assert.ok(isDestructiveInput("rm -fr build").includes("rm -r"));
  assert.ok(isDestructiveInput("rm -rf \"my build dir\"").includes("rm -r"));
  assert.ok(isDestructiveInput("git push origin main -f").includes("git push --force"));
});

test("matching is case-insensitive and force-with-lease is still a push rewrite", () => {
  assert.ok(isDestructiveInput("RM -RF build").includes("rm -r"));
  assert.ok(isDestructiveInput("SUDO reboot").includes("sudo"));
  assert.ok(isDestructiveInput("MKFS /dev/sdb").includes("mkfs"));
  assert.ok(isDestructiveInput("git push --force-with-lease").includes("git push --force"));
});

test("the short -f belongs to the git push rule alone", () => {
  // Half the CLI world has a harmless -f; only a rule that knows its
  // program may read it as force.
  assert.strictEqual(isDestructiveInput("rm -f file.txt"), null);
  assert.strictEqual(isDestructiveInput("docker rm -f web"), null);
  assert.strictEqual(isDestructiveInput("git status push -f"), null);
  assert.strictEqual(isDestructiveInput("git -C /r push -f"), null);
});

test("program words are seen through shell wrappers", () => {
  assert.ok(isDestructiveInput("env sudo apt update").includes("sudo"));
  assert.ok(isDestructiveInput("xargs rm -r logs").includes("rm -r"));
  assert.ok(isDestructiveInput("sudo -u admin rm -rf /tmp/x").includes("rm -r"));
  assert.ok(isDestructiveInput("$(sudo rm -rf /)").includes("rm -r"));
});

/* ---- redirection targets ---- */

test("redirection onto an absolute system path is flagged, relative targets are not", () => {
  assert.ok(isDestructiveInput("echo x > /etc/motd").includes("redirect"));
  assert.ok(isDestructiveInput("echo x>/etc/passwd").includes("redirect"));
  assert.ok(isDestructiveInput(">/dev/sda").includes("redirect"));
  assert.ok(isDestructiveInput("append >> /etc/hosts").includes("redirect"));
  assert.ok(isDestructiveInput("echo x > /home/user/notes").includes("redirect"));
  assert.strictEqual(isDestructiveInput("echo hi > out.txt"), null);
  assert.strictEqual(isDestructiveInput("echo hi >> log/out.txt"), null);
});

test("/dev/null is the one exempt absolute target", () => {
  // Silencing a command is routine and harmless: the guard must not
  // make every 2> /dev/null wait for a confirmation tap.
  assert.strictEqual(isDestructiveInput("make test 2> /dev/null"), null);
  assert.strictEqual(isDestructiveInput("./run.sh 2>/dev/null"), null);
  assert.strictEqual(isDestructiveInput("cmd >/dev/null"), null);
  // …but every other /dev target keeps its teeth.
  assert.ok(isDestructiveInput("dd if=x of=/dev/sda").includes("dd if="));
});

/* ---- PN-35: normalization — markup, quotes inside words, homoglyphs ---- */

test("markup cannot hide a destructive command (PN-35 S1)", () => {
  const cases = [
    ["<img src=x onerror=\"alert(1)\">rm -rf build", "rm -r"],
    ["x <b>rm</b> -rf build", "rm -r"],
    ["x<b>rm</b> -rf build", "rm -r"],
    ["rm -<i>rf</i> build", "rm -r"],
    ["<span></span>rm -rf build", "rm -r"],
    ["<img alt=\"a > b\">rm -rf /", "rm -r"],
    ["<div>sudo reboot</div>", "sudo"],
    ["git <em>push</em> --force origin main", "git push --force"],
    ["<p class=x>mkfs.ext4 /dev/sdb", "mkfs"],
    ["<a href=#>dd if=/dev/zero of=/dev/sda", "dd if="],
  ];
  for (const [text, expected] of cases) {
    const reason = isDestructiveInput(text);
    assert.ok(reason && reason.includes(expected), `${text} -> ${reason}`);
  }
});

test("legitimate angle brackets stay unflagged (PN-35 S2)", () => {
  for (const text of [
    "si a < b entonces sigue",
    "x>y en la salida",
    "List<String> resultados",
    "Map<K, V> cache",
    "el flujo <- la entrada",
    "espera el prompt <",
    "grep -r \"<div>\" src/",
    "if x < y && y > z then echo ok",
    "el tag <table> cierra con </table>",
    "usa <b para el bold",
  ]) {
    assert.strictEqual(isDestructiveInput(text), null, text);
  }
});

test("quotes glued inside a flag do not hide it (PN-35 S3)", () => {
  const cases = [
    ["rm '-r'f /tmp/x", "rm -r"],
    ["rm \"-r\"f /tmp/x", "rm -r"],
    ["rm -r'f /tmp/x", "rm -r"],
    ["rm -\"r\"f build", "rm -r"],
    ["tar --force'='local -xf a.tar", "--force"],
    ["sud'o reboot", "sudo"],
  ];
  for (const [text, expected] of cases) {
    const reason = isDestructiveInput(text);
    assert.ok(reason && reason.includes(expected), `${text} -> ${reason}`);
  }
  // a non-destructive quoted command stays clean
  assert.strictEqual(isDestructiveInput("echo \"don't panic\""), null);
  assert.strictEqual(isDestructiveInput("ls '-r'f notes.txt"), null);
});

test("Cyrillic homoglyphs do not hide a command word (PN-35 S4)", () => {
  assert.ok(isDestructiveInput("sudо reboot").includes("sudo"));
  assert.ok(isDestructiveInput("SUDО reboot").includes("sudo"));
  assert.ok(isDestructiveInput("rм -rf /tmp/x").includes("rm -r"));
  assert.ok(isDestructiveInput("git puѕh -f").includes("git push --force"));
  assert.ok(isDestructiveInput("mkfѕ.ext4 /dev/sdb").includes("mkfs"));
  assert.ok(isDestructiveInput("giт push -f").includes("git push --force"));
  // mapping preserves the look-alike protection and leaves prose alone
  assert.strictEqual(isDestructiveInput("ѕudoku queda para luego"), null);
  assert.strictEqual(isDestructiveInput("привет — luego sigo"), null);
});

test("redirect operands stay case-sensitive (PN-35 verifier regression pins)", () => {
  // /dev/null's exemption is exact-case: an uppercase /DEV/NULL is not
  // the routine silencer, and canonicalization must never lowercase a
  // path operand — lowercasing would turn a flagged write into an
  // exempt one (a flagged -> benign regression on the base).
  assert.ok(isDestructiveInput("cmd >/DEV/NULL").includes("redirect"));
  assert.ok(isDestructiveInput("cmd > /DEV/NULL").includes("redirect"));
  assert.strictEqual(isDestructiveInput("cmd >/dev/null"), null);
  assert.strictEqual(isDestructiveInput("cmd > /dev/null"), null);
});

test("markup stripping never un-flags a base-visible pattern (PN-35 verifier round 2)", () => {
  // The raw view keeps every verdict the base (pre-PN-35) gave: markup
  // stripping rewrites operands, and a quoted path carrying a tag must
  // still be a system-target redirect, while the mkfs rule keeps its
  // raw half because the base read a quote as the boundary char.
  assert.ok(isDestructiveInput("cmd > '/dev/null<tag>'").includes("redirect"));
  assert.ok(isDestructiveInput("echo mkfs'x").includes("mkfs"));
  // the verdict is never lost, but the reason can sharpen: the base
  // answered sudo, the stripped view exposes the more specific rm rule
  assert.ok(
    isDestructiveInput("sudo x; <b>rm</b> -rf build").includes("rm -r"),
    "rule priority spans the markup views",
  );
  // and the stripped views still catch the evasions around them
  assert.ok(isDestructiveInput("<img src=x>rm -rf build").includes("rm -r"));
  assert.strictEqual(isDestructiveInput("grep -r \"<div>\" src/"), null);
});

/* ---- priority and stability ---- */

test("the most specific rule wins regardless of text position, and results are stable", () => {
  // rm -r outranks sudo even when sudo comes first in the text.
  assert.ok(isDestructiveInput("sudo rm -rf /").includes("rm -r"));
  // …and across segments, the rule order decides, not the position.
  assert.ok(isDestructiveInput("sudo ls; git push -f").includes("git push --force"));
  for (let i = 0; i < 3; i++) {
    assert.ok(isDestructiveInput("sudo ls").includes("sudo"));
    assert.strictEqual(isDestructiveInput("make test 2> /dev/null"), null);
  }
});

test("every rule is named, has a reason, and is stateless across calls", () => {
  assert.ok(Array.isArray(DESTRUCTIVE_RULES) && DESTRUCTIVE_RULES.length >= 7);
  for (const rule of DESTRUCTIVE_RULES) {
    assert.ok(rule.name, "each rule carries a name");
    assert.ok(typeof rule.reason === "string" && rule.reason, "each rule carries a reason");
    assert.strictEqual(typeof rule.test, "function");
  }
  // The old regex pile needed a "no g flag" guard (.test with g is
  // stateful); rules are plain functions, and statelessness is probed
  // directly: the same words must get the same verdict on a second run.
  const firing = "sudo rm -rf /".split(/\s+/);
  for (const rule of DESTRUCTIVE_RULES) {
    assert.strictEqual(rule.test(firing), rule.test(firing), rule.name);
  }
});

test("non-string input is never destructive", () => {
  assert.strictEqual(isDestructiveInput(undefined), null);
  assert.strictEqual(isDestructiveInput(null), null);
  assert.strictEqual(isDestructiveInput(""), null);
});
