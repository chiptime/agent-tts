"use strict";

const test = require("node:test");
const assert = require("node:assert/strict");
const path = require("node:path");
const TtsEngine = require("../../src/herdr_brain/static/tts-engine.js");

test("TtsEngine module exports createTtsEngine", () => {
  assert.equal(typeof TtsEngine.createTtsEngine, "function");
});

test("splitIntoSentences segments Spanish text into natural sentences", () => {
  const engine = TtsEngine.createTtsEngine();
  const text = "Primera frase completa. Segunda frase con detalles; ¿y una tercera frase? ¡Sí!";
  const segments = engine.splitIntoSentences(text);
  assert.ok(segments.length >= 3);
  assert.ok(segments[0].text.includes("Primera frase completa"));
});

test("cleanTextForSpeech strips permalinks, markdown tags, empty parens and excess spaces", () => {
  const engine = TtsEngine.createTtsEngine();
  const dirty = "  # Título principal [¶] con *negrita* y _cursiva_ () []  y   espacios dobles. ";
  const clean = engine.cleanTextForSpeech(dirty);
  assert.equal(clean, "Título principal con negrita y cursiva y espacios dobles.");
});

test("mock Web Speech state transitions and playback", () => {
  const voices = [
    { name: "Google Español", lang: "es-ES" },
    { name: "Siri Spanish", lang: "es-ES" }
  ];

  let spokenUtterances = [];
  let cancelled = 0;

  const mockSynth = {
    getVoices: () => voices,
    cancel: () => { cancelled++; },
    resume: () => {},
    pause: () => {},
    speak: (utt) => { spokenUtterances.push(utt); }
  };

  function MockUtterance(text) {
    this.text = text;
    this.rate = 1.0;
    this.lang = "es-ES";
  }

  const mockWin = {
    speechSynthesis: mockSynth,
    SpeechSynthesisUtterance: MockUtterance,
    innerHeight: 800
  };

  const engine = TtsEngine.createTtsEngine({ win: mockWin });
  assert.equal(engine.supported, true);

  // Manually push mock sentences to simulate an indexed document
  engine.state.sentences = [
    { id: 0, text: "Frase cero.", elements: [] },
    { id: 1, text: "Frase uno.", elements: [] }
  ];

  engine.playFromIndex(0);
  assert.equal(engine.state.currentIndex, 0);
  assert.equal(engine.state.isPlaying, true);
  assert.equal(spokenUtterances.length, 1, 'speak inside the tap');

  // Speed cycling
  assert.equal(engine.state.rate, 1.0);
  engine.cycleSpeed();
  assert.equal(engine.state.rate, 1.25);
  engine.cycleSpeed();
  assert.equal(engine.state.rate, 1.5);
  spokenUtterances[0].onend();
  assert.equal(engine.state.currentIndex, 0);
  spokenUtterances.at(-1).onend();
  assert.equal(engine.state.currentIndex, 1);

  // Stop playback
  engine.stopPlayback();
  assert.ok(cancelled > 0);
  assert.equal(engine.state.isPlaying, false);
  assert.equal(engine.state.currentIndex, -1);
});

test('silent startup and speech errors allow retrying the selected phrase', t => {
  t.mock.timers.enable({ apis: ['setTimeout'] });
  const status = {};
  const doc = { getElementById: id => id === 'tts-status-text' ? status : null, querySelectorAll: () => [] };
  let current;
  const win = { SpeechSynthesisUtterance: class {}, speechSynthesis: {
    cancel() {}, speak(u) { current = u; }
  } };
  const engine = TtsEngine.createTtsEngine({ win, doc });
  engine.state.sentences = [{ text: 'Uno.' }, { text: 'Dos.' }];
  engine.playFromIndex(0);
  const stale = current;
  engine.playFromIndex(1);
  stale.onstart();
  stale.onend();
  stale.onerror({ error: 'canceled' });
  assert.equal(engine.state.isPlaying, true);
  const timedOut = current;
  t.mock.timers.tick(6000);
  assert.equal(engine.state.isPlaying, false);
  assert.equal(status.textContent, 'La voz no responde · Reintentar: ▶');
  engine.togglePlayPause();
  timedOut.onerror({ error: 'late' });
  assert.equal(engine.state.isPlaying, true);
  assert.equal(engine.state.currentIndex, 1);
  current.onerror({ error: 'synthesis-failed' });
  assert.match(status.textContent, /synthesis-failed/);
  engine.togglePlayPause();
  assert.ok(!current.lang, 'retry without forcing es-ES even when voices are empty');
  current.onstart();
  t.mock.timers.tick(6000);
  assert.equal(engine.state.isPlaying, true);
  assert.match(status.textContent, /Frase 2/);
});

test('retry uses browser defaults for the failed sentence and the rest of the reading', () => {
  const voice = { name: 'Google Español', lang: 'es-ES' };
  const spoken = [];
  const win = {
    SpeechSynthesisUtterance: class { constructor(text) { this.text = text; } },
    speechSynthesis: { getVoices: () => [voice], cancel() {}, speak(u) { spoken.push(u); } }
  };
  const engine = TtsEngine.createTtsEngine({ win });
  engine.state.sentences = [{ text: 'Uno.' }, { text: 'Dos.' }];
  engine.playFromIndex(0);
  assert.equal(spoken[0].voice, voice);
  assert.equal(spoken[0].pitch, 1, 'pass neutral pitch explicitly like the working MDN sample');
  assert.equal(spoken[0].lang, undefined, 'an explicit browser voice supplies its own language');
  spoken[0].onerror({ error: 'synthesis-failed' });
  assert.equal(spoken.length, 1);
  engine.togglePlayPause();
  assert.equal(spoken[1].pitch, 1, 'also set neutral pitch on system voice retry');
  spoken[1].onend();
  spoken[2].onerror({ error: 'synthesis-failed' });
  assert.deepEqual(spoken.slice(1).map(u => [u.text, u.voice, u.lang]), [
    ['Uno.', undefined, undefined], ['Dos.', undefined, undefined]
  ]);
  assert.equal(engine.state.isPlaying, false);
});
