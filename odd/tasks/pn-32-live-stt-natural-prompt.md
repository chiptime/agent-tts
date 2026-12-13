# PN-32 — live STT natural prompt (parity-next)

Objective: the live transcription prompt becomes a natural sentence in the app's language by
default (accents + punctuation kept), while the echo guard and the hallucination filter keep
protecting without dropping real speech. Branch `feat/pn-32-live-stt-natural-prompt`, worktree
`/home/bruno/Code/personal/agent-tts-worktrees/pn-32-live-stt-natural-prompt`, base `main` @
`80d1fa7` (branch tip == merge-base at start). Test runner: `uv run --offline --no-sync --extra
dev python -m pytest` from `hosts/herdr/brain` with the `_COMMON.md` isolation
(`HOME`/`TMPDIR`/`HERDR_BRAIN_STATE_DIR`/`XDG_CONFIG_HOME`/`XDG_STATE_HOME` → `/tmp/pn32`).

## Specs (verbatim from odd/roadmaps/parity-next/briefs/PN-32.md)

- **S1 — A natural sentence, in the app's language, is the default.** The live transcription prompt is a natural sentence built from the same configurable vocabulary, with correct accents and punctuation: for Spanish the measured one, «Conversación técnica en español: commit, push, PR, rama, herdr, opencode.»; for English an equivalent sentence you write and pin. The unknown-language case falls back to today's behavior or to Spanish, stated and pinned. The operator's overrides keep working (the vocabulary through its environment variable; an empty value still disables the hint), and the three limits still apply. The old list style stays available through the existing style knob, so the change can be rolled back without a deploy.
- **S2 — An echo of the prompt is never taken as speech, and real speech is never dropped.** `transcript_is_hint_capture` recognizes an echo of the natural sentence in both languages (pinned), and does not drop a real utterance that merely contains vocabulary terms or shares words with the sentence: pin cases such as «Haz un commit y un push», «abre una rama», «¿qué es un PR?», «push it», «the commit is fine».
- **S3 — The known hallucinations stay filtered.** The sign-off hallucinations («Gracias por ver el video», its variants, and the English ones) are still filtered; pin the existing set and add any variant the natural sentence could plausibly elicit, without over-filtering: an utterance that merely thanks someone is kept.
- **S4 — The proof moves with the change.** Unit tests for S1 to S3 (RED on the base first); every existing STT and call-stream test keeps passing or is moved to the new default with its new contract named; the documented behavior of the two environment variables is updated in the brain's README or docs. If you can measure with the real engine in isolation without disturbing the machine (the operator's live service already holds a speech model), paste the comparison of the two prompts on a short synthesized clip; if not, say so.
- **S5 — Nothing else moves.** The `/transcribe` contract and its 503 semantics, the `/health` `stt` field, the STT engine and hub modules, and everything under `static/` are untouched.

## Tasks

- T1 (S1) ✅ db69343 — feat(stt): natural default in `live_vocabulary_hint` (stt.py); exact style semantics: unset or `natural` → sentence, any other value → legacy list, unknown locale → bare list under every style; overrides/disable/limits untouched. Tests: test_stt.py (natural default pins, legacy knob, unknown-locale fallback, override/disable/bounds; moved `test_localized_default_vocabulary_hint` → natural pins; style-garbage parametrization dropped `None`).
- T2 (S1/S4 docs) ✅ db69343 — README.md env rows 84-85 and docs/HANDS-FREE.md prompt-style/echo paragraphs describe the new default, the `legacy` rollback and the anchored echo detector.
- T3 (S2) ✅ 142467b + 720444d + 6cc79e1 — fix(call_stream): `capture_hint = live_vocabulary_hint(locale)` + `capture_anchor = live_vocabulary_hint()`; anchored echo rule (pure vocabulary turns OR prompt words in order with a vocabulary core); unit pins + socket tests `test_natural_prompt_echo_degrades_to_empty` (es/en) and `test_real_short_utterances_are_not_hint_echoes` + `test_altered_vocabulary_echo_is_filtered`.
- T4 (S3) ✅ 142467b — `_HALLUCINATED_SIGNOFFS` + 4 whole-turn variants ("gracias por ver el video de hoy", "gracias por ver el vídeo de hoy", "thanks for watching the video", "thank you all for watching"); mere-thanks pins ("muchas gracias", "gracias por la ayuda") stay dispatched.
- T5 (S4 verify) ✅ — commands below.
- T6 (S5 verify) ✅ — `git diff --stat main...HEAD`: exactly 6 files (stt.py, call_stream.py guards-only hunks @@210/@@236/@@246/@@1174, test_stt.py, test_call_stream.py, README.md, docs/HANDS-FREE.md). No server.py, engine, hub, or static/ change.

## Verification (observed results)

- `uv sync --extra dev` (worktree brain): OK, venv provisioned.
- RED (base source, new tests in place): `pytest tests/test_stt.py tests/test_call_stream.py -q` → **11 failed, 171 passed** (default flip ×3, hallucination variants ×4, natural echo socket ×2, moved model-hint contract ×2). All base-pinned behaviors green (differential: legacy strings, unknown-locale, explicit natural, /transcribe, /health byte-identical pins).
- GREEN after db69343+142467b: same command → **182 passed**.
- Verifier round 1 (gentle-ai-verify, read-only): S2 blocker — template words made real utterances capturable ("en español", "in English", legacy "push and commit").
- Correction RED: verifier's regression test + anchor pins → **5 failed** (TypeError 4-arg + anchors). Fix 720444d → focused **186 passed**.
- Verifier round 2 (scoped recheck): blocker resolved; NEW finding — altered echoes ("commit push rama herdr opencode", "commit commit") slipped the contiguous rule. Fix 6cc79e1 (anchor-subset half restored) → RED **3 failed** first, then focused **188 passed**.
- Full unit/API suite (final, after 6cc79e1): `pytest tests/ --ignore=tests/browser --ignore=tests/e2e --ignore=tests/test_mux_tmux_live.py --ignore=tests/test_mux_zellij_live.py -q -p no:cacheprovider` → **5883 passed, 2 skipped, 0 failed** (one unrelated flake in test_conversation_cancel in the previous run passed 10/10 in isolation and did not reproduce; both full runs otherwise green).
- Real-engine measurement (S4): **not performed** — loading another speech model would compete with the operator's live service (its venv/GPU holds the model), there is no network budget for a small model, and synthesizing intelligible speech would need the heavy TTS engine. The operator's own 2026-12-13 Whisper measurement (brief evidence) is quoted in HANDS-FREE.md; live A/B stays available via the documented env toggle.

## Verdict per S#

- S1 pass — natural default pinned (es measured string verbatim; en "Technical conversation in English: …"), unknown-locale bare-list fallback pinned, overrides/disable/limits pinned, legacy knob pinned. Verifier: consistent (concerns were S2-side).
- S2 pass after verifier rounds 1-2 — both echo shapes caught, all real-speech pins kept; every counterexample is a pinned deterministic test. Round-3 verifier sweep not run (correction bounds); all its counterexamples are mechanically pinned.
- S3 pass — existing set intact + 4 unambiguous variants; mere thanks kept.
- S4 pass — RED-first evidence above; moved tests named (test_localized_default_vocabulary_hint, test_locale_and_vocabulary_hint_reach_the_model, style-garbage parametrization); docs updated; real-engine measurement declared not performed with reason.
- S5 pass — guards-only hunks in call_stream.py; six-file diff; endpoint/health contracts green in the full suite.

## Log

- L1 (2026-12-13) — Operator kickoff (fleet parity-next → pn-sttprompt), verbatim: "Implement PN-32, a speech-recognition change in the Herdr Brain: the prompt Whisper receives during live calls becomes a natural sentence in the app's language by default, so technical terms keep their accents, without letting an echo of the prompt count as speech and without dropping real speech." Approved: the roadmap and wave 1 are the plan; start now. Constraints: worktree-only, no merge/push/service restart, English artifacts, commit window OK (Sunday night).
- L2 (2026-12-13) — Verifier round 1 S2 blocker (template-word captures) fixed in 720444d; round 2 confirmed the fix and found the altered-echo false-negative class, fixed in 6cc79e1. Both fixes RED-first; final suite 5883 passed / 2 skipped / 0 failed. Worktree clean; scratch at /tmp/pn32 (lead removes).
