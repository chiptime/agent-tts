import asyncio
import contextlib
import io
import os
import shutil
import struct
import sys
import tempfile
import types
import unittest
from unittest import mock

from agent_tts.providers import KokoroTTSProvider, get_provider
from agent_tts.providers.kokoro import DEFAULT_INTRA_OP_THREADS

try:
    import numpy  # noqa: F401  (required by the real inference input builder)

    NUMPY_AVAILABLE = True
except ImportError:
    NUMPY_AVAILABLE = False

try:
    import onnxruntime  # noqa: F401  (_get_session validates this import even for a fake session)

    ORT_AVAILABLE = True
except ImportError:
    ORT_AVAILABLE = False

# Only the synthesis tests that reach _get_session need the kokoro extra:
# that method validates the onnxruntime import even when a fake
# session_factory is injected. The short-circuit/caching tests must stay
# runnable with numpy alone (baseline [dev]-only CI behavior).
_SYNTHESIS_AVAILABLE = NUMPY_AVAILABLE and ORT_AVAILABLE
_SYNTHESIS_SKIP_REASON = (
    "onnxruntime (kokoro extra) required: _get_session validates the import "
    "even for a fake session"
)


SAMPLES = 32  # fake float32 samples produced by the fake session


def _fake_audio_f32() -> bytes:
    """Deterministic float32 PCM bytes (small sine-ish ramp)."""
    return struct.pack(f"<{SAMPLES}f", *([0.1 * (i % 10) - 0.4 for i in range(SAMPLES)]))


class _InputInfo:
    """Mimics onnxruntime NodeArg: `.name` and `.shape` feed rank negotiation."""

    def __init__(self, name: str, shape=None):
        self.name = name
        self.shape = shape if shape is not None else []


class FakeSession:
    """Stand-in for onnxruntime.InferenceSession recording the run inputs.

    By default it mirrors the real onnx-community/Kokoro-82M-v1.0-ONNX
    export: token input named ``input_ids`` and a rank-1 ``speed`` input
    (the regressions that shipped as synthesis failures on the real model).
    """

    def __init__(self, token_input_name: str = "input_ids", introspectable: bool = True):
        self.token_input_name = token_input_name
        self.introspectable = introspectable
        self.return_numpy = False  # True mimics real onnxruntime float32 output
        self.calls = []

    def get_inputs(self):
        if not self.introspectable:
            raise RuntimeError("fake session cannot introspect inputs")
        return [
            _InputInfo(self.token_input_name),
            _InputInfo("style", shape=[1, 256]),
            _InputInfo("speed", shape=[1]),  # rank-1, as in the shipped export
        ]

    def run(self, output_names, input_feed):
        self.calls.append(dict(input_feed))
        assert set(input_feed) == {self.token_input_name, "style", "speed"}
        tokens = input_feed[self.token_input_name]
        assert tokens.dtype.name == "int64" and tokens.shape[0] == 1
        style = input_feed["style"]
        assert style.dtype.name == "float32" and tuple(style.shape) == (1, 256)
        if self.return_numpy:
            import numpy as np

            values = struct.unpack(f"<{SAMPLES}f", _fake_audio_f32())
            return [np.array(values, dtype=np.float32).reshape(1, SAMPLES)]
        return [_fake_audio_f32()]


def _make_store(tmp: str, vocab: dict = None) -> str:
    """Creates a minimal kokoro bundle layout: model.onnx + config + one voice."""
    bundle = os.path.join(tmp, "kokoro")
    os.makedirs(os.path.join(bundle, "voices"))
    with open(os.path.join(bundle, "model.onnx"), "wb") as f:
        f.write(b"fake-kokoro-onnx")
    vocab = vocab or {"$": 0, "h": 50, "o": 57, "l": 54, "a": 43, "ɐ": 32}
    with open(os.path.join(bundle, "config.json"), "w", encoding="utf-8") as f:
        import json

        json.dump({"vocab": vocab}, f)
    with open(os.path.join(bundle, "voices", "ef_dora.bin"), "wb") as f:
        f.write(b"\x00\x00\x80?\x00\x00\x00\x00" * 128)  # 256 float32 values
    return bundle


class TestKokoroVoiceResolution(unittest.TestCase):
    def test_unknown_and_edge_defaults_map_to_es_default(self):
        prov = KokoroTTSProvider()
        self.assertEqual(prov.resolve_voice(""), "ef_dora")
        self.assertEqual(prov.resolve_voice("es-ES-ElviraNeural"), "ef_dora")
        self.assertEqual(prov.resolve_voice("nova"), "ef_dora")

    def test_kokoro_shaped_names_are_kept(self):
        prov = KokoroTTSProvider()
        self.assertEqual(prov.resolve_voice("af_heart"), "af_heart")
        self.assertEqual(prov.resolve_voice("em_alex"), "em_alex")

    def test_env_override_selects_voice(self):
        with mock.patch.dict(os.environ, {"AGENT_TTS_KOKORO_VOICE": "em_alex"}):
            self.assertEqual(KokoroTTSProvider().resolve_voice(""), "em_alex")

    def test_env_model_override(self):
        with mock.patch.dict(os.environ, {"AGENT_TTS_KOKORO_MODEL": "/custom/model.onnx"}):
            self.assertEqual(KokoroTTSProvider().model_path, "/custom/model.onnx")

    def test_get_provider_returns_kokoro(self):
        self.assertIsInstance(get_provider("kokoro"), KokoroTTSProvider)

    def test_streaming_not_supported(self):
        self.assertFalse(KokoroTTSProvider.supports_stream)
        with self.assertRaises(NotImplementedError):
            KokoroTTSProvider().synthesize_stream("hola", "ef_dora")


class TestKokoroLazyDependencies(unittest.TestCase):
    def test_short_circuit_synthesis_tests_stay_runnable_without_onnxruntime(self):
        """Regression pin (PN-36): only the _get_session tests may need ort.

        With numpy present but onnxruntime absent, the synthesis class must
        stay unskipped and the tests that never reach _get_session (caching,
        stop-checker, empty-text short-circuits) must remain runnable: the
        class guard must not widen beyond numpy.
        """
        if not (NUMPY_AVAILABLE and not ORT_AVAILABLE):
            self.skipTest("only meaningful with numpy present and onnxruntime absent")
        self.assertFalse(
            getattr(TestKokoroSynthesis, "__unittest_skip__", False),
            "TestKokoroSynthesis must not skip when numpy is available",
        )
        for name in (
            "test_token_input_name_is_cached_per_session",
            "test_stop_checker_discards_synthesis",
            "test_empty_text_short_circuits",
        ):
            test = getattr(TestKokoroSynthesis, name)
            self.assertFalse(
                getattr(test, "__unittest_skip__", False),
                f"{name} must stay runnable without onnxruntime",
            )

    def test_missing_model_raises_install_hint(self):
        prov = KokoroTTSProvider(model_path="/nonexistent/kokoro.onnx")
        with self.assertRaises(RuntimeError) as ctx:
            asyncio.run(prov.synthesize("hola", "ef_dora", "+0%"))
        self.assertIn("agent-tts voice install kokoro", str(ctx.exception))

    def test_missing_onnxruntime_raises_actionable_error(self):
        with tempfile.TemporaryDirectory() as tmp:
            bundle = _make_store(tmp)
            # No session_factory injected: the real lazy import path runs.
            prov = KokoroTTSProvider(store_root=tmp)
            self.assertTrue(prov.is_available())
            self.assertEqual(prov.model_path, os.path.join(bundle, "model.onnx"))
            # sys.modules[name] = None makes `import onnxruntime` raise ImportError.
            with mock.patch.dict(sys.modules, {"onnxruntime": None}):
                with self.assertRaises(RuntimeError) as ctx:
                    asyncio.run(prov.synthesize("hola", "ef_dora", "+0%"))
            self.assertIn("pip install onnxruntime", str(ctx.exception))

    def test_default_session_factory_disables_the_cpu_arena(self):
        """Issue #1: the default ORT session bounds retention (no memory arena)."""
        created = {}

        class FakeOptions:
            enable_cpu_mem_arena = True  # ORT's default until the factory turns it off

        def fake_session(path, sess_options=None, providers=None):
            created["path"] = path
            created["options"] = sess_options
            created["providers"] = providers
            return FakeSession()

        fake_ort = types.SimpleNamespace(
            SessionOptions=lambda: FakeOptions(),
            InferenceSession=fake_session,
        )
        with tempfile.TemporaryDirectory() as tmp:
            _make_store(tmp)
            prov = KokoroTTSProvider(store_root=tmp)  # no session_factory: default path
            with mock.patch.dict(sys.modules, {"onnxruntime": fake_ort}):
                session = prov._get_session()
        self.assertIsInstance(session, FakeSession)
        self.assertEqual(created["path"], prov.model_path)
        self.assertEqual(created["providers"], ["CPUExecutionProvider"])
        self.assertFalse(created["options"].enable_cpu_mem_arena)

    def _factory_session_options(self, thread_env=None):
        """Runs the real default factory with a fake onnxruntime; returns its options."""
        created = {}

        class FakeOptions:
            enable_cpu_mem_arena = True  # ORT's default until the factory turns it off
            intra_op_num_threads = None

        def fake_session(path, sess_options=None, providers=None):
            created["options"] = sess_options
            return FakeSession()

        fake_ort = types.SimpleNamespace(
            SessionOptions=lambda: FakeOptions(),
            InferenceSession=fake_session,
        )
        env = {"AGENT_TTS_KOKORO_THREADS": thread_env} if thread_env is not None else {}
        with tempfile.TemporaryDirectory() as tmp:
            _make_store(tmp)
            prov = KokoroTTSProvider(store_root=tmp)  # no session_factory: default path
            with mock.patch.dict(sys.modules, {"onnxruntime": fake_ort}), mock.patch.dict(os.environ, env):
                prov._get_session()
        return created["options"]

    def test_default_factory_caps_intra_op_threads(self):
        """PN-31 S1: the factory caps ORT intra-op threads by default.

        A fresh session must not grow a per-core thread pool: the default
        cap is small (4..8), so synthesis CPU no longer scales with the
        machine's core count.
        """
        options = self._factory_session_options()
        self.assertEqual(options.intra_op_num_threads, DEFAULT_INTRA_OP_THREADS)
        self.assertGreaterEqual(DEFAULT_INTRA_OP_THREADS, 4)
        self.assertLessEqual(DEFAULT_INTRA_OP_THREADS, 8)

    def test_thread_cap_env_knob_overrides_the_default(self):
        """AGENT_TTS_KOKORO_THREADS is the documented knob; it is honored."""
        options = self._factory_session_options(thread_env="3")
        self.assertEqual(options.intra_op_num_threads, 3)

    def test_thread_cap_invalid_values_keep_the_default(self):
        """Invalid or non-positive knobs warn once and keep the default."""
        for bad in ("not-a-number", "0", "-2", "3.5"):
            with self.subTest(bad=bad):
                stderr = io.StringIO()
                with contextlib.redirect_stderr(stderr):
                    options = self._factory_session_options(thread_env=bad)
                self.assertEqual(options.intra_op_num_threads, DEFAULT_INTRA_OP_THREADS)
                self.assertIn("Ignoring invalid AGENT_TTS_KOKORO_THREADS", stderr.getvalue())

    def test_thread_cap_default_is_measured_not_env_dependent(self):
        """Without the knob, no stale AGENT_TTS_KOKORO_THREADS leaks in."""
        options = self._factory_session_options()
        self.assertIsInstance(options.intra_op_num_threads, int)


def _reference_floats_to_wav(raw_f32: bytes, sample_rate: int = 24000) -> bytes:
    """The pre-PN-31 per-sample algorithm, kept as the golden reference.

    PN-31 S2 pins byte identity against exactly this loop: unpack
    little-endian float32, clamp to [-1, 1] with Python min/max (NaN
    becomes 1.0 through the min/max chain), truncate toward zero after a
    double-precision *32767, then wrap in the 16-bit PCM WAV header.
    """
    count = len(raw_f32) // 4
    floats = struct.unpack(f"<{count}f", raw_f32[: count * 4])
    pcm = bytearray(count * 2)
    for i, sample in enumerate(floats):
        clamped = max(-1.0, min(1.0, sample))
        pcm[i * 2 : i * 2 + 2] = struct.pack("<h", int(clamped * 32767))
    data = bytes(pcm)
    header = b"RIFF" + struct.pack("<I", 36 + len(data)) + b"WAVE"
    header += b"fmt " + struct.pack("<IHHIIHH", 16, 1, 1, sample_rate, sample_rate * 2, 2, 16)
    header += b"data" + struct.pack("<I", len(data))
    return header + data


class TestFloatsToWav(unittest.TestCase):
    """PN-31 S2: fast conversion, byte-identical output."""

    @staticmethod
    def _deterministic_buffer(n: int) -> bytes:
        import array
        import math

        # float32 values sweep the [-1.2, 1.2] range (clamping included)
        # with fractional steps that exercise both truncation directions.
        vals = [math.sin(i * 0.0007) * 1.2 for i in range(n)]
        return array.array("f", vals).tobytes()

    def _edge_buffer(self) -> bytes:
        import array

        vals = [
            0.0,
            -0.0,
            1.0,
            -1.0,
            0.9999999,
            0.5 / 32767,
            -0.5 / 32767,
            1.0 / 32767,
            -1.0 / 32767,
            0.4999999 / 32767,
            float("nan"),
            float("inf"),
            float("-inf"),
            1e-40,
            -1e-40,  # subnormal float32 territory
            0.9999,
            -0.9999,
            0.123456789,
        ]
        return array.array("f", vals).tobytes()

    def test_matches_reference_algorithm_byte_for_byte(self):
        """Golden: vectorized output == the historical per-sample loop."""
        buffers = [
            b"",
            self._edge_buffer(),
            self._deterministic_buffer(1),
            self._deterministic_buffer(1000),
            self._deterministic_buffer(100_003),  # odd count, truncation exercised
            struct.pack("<3f", 1.0, -1.0, 0.0),
        ]
        for i, raw in enumerate(buffers):
            with self.subTest(buffer=i, samples=len(raw) // 4):
                expected = _reference_floats_to_wav(raw)
                actual = KokoroTTSProvider._floats_to_wav(raw, 24000)
                self.assertEqual(actual, expected)

    def test_wav_container_is_mono_16bit_pcm(self):
        """The container format stays 16-bit mono PCM at the sample rate."""
        wav = KokoroTTSProvider._floats_to_wav(struct.pack("<2f", 0.25, -0.25), 24000)
        riff_size = struct.unpack("<I", wav[4:8])[0]
        fmt = struct.unpack("<IHHIIHH", wav[16:36])
        data_size = struct.unpack("<I", wav[40:44])[0]
        self.assertEqual(wav[:4], b"RIFF")
        self.assertEqual(wav[8:12], b"WAVE")
        self.assertEqual(riff_size, 36 + 4)
        self.assertEqual(fmt, (16, 1, 1, 24000, 48000, 2, 16))
        self.assertEqual(data_size, 4)
        self.assertEqual(len(wav), 44 + 4)

    def test_long_render_converts_quickly(self):
        """PN-31 S2: a long render no longer costs minutes in the loop.

        4M samples (~2.8 minutes of audio at 24 kHz): the historical
        per-sample Python loop takes seconds on this box; the vectorized
        path must finish well under a second of wall time.
        """
        raw = self._deterministic_buffer(4_000_000)
        import time

        start = time.perf_counter()
        wav = KokoroTTSProvider._floats_to_wav(raw, 24000)
        elapsed = time.perf_counter() - start
        self.assertEqual(len(wav), 44 + 2 * 4_000_000)
        self.assertLess(elapsed, 1.0, f"conversion too slow: {elapsed:.2f}s")

    def test_missing_espeak_and_phonemizer_raises_actionable_error(self):
        prov = KokoroTTSProvider()
        with mock.patch.dict(sys.modules, {"phonemizer": None}), mock.patch(
            "agent_tts.providers.kokoro.shutil.which", return_value=None
        ):
            with self.assertRaises(RuntimeError) as ctx:
                prov._default_phonemize("hola", "ef_dora")
        self.assertIn("espeak-ng", str(ctx.exception))

    def test_espeak_binary_phonemizes_via_subprocess(self):
        import subprocess

        real_run = subprocess.run
        with tempfile.TemporaryDirectory() as tmp:
            script = os.path.join(tmp, "fake-espeak-ng.py")
            with open(script, "w", encoding="utf-8") as f:
                f.write(
                    "import sys\n"
                    "assert sys.stdin.buffer.read() == b'hola mundo'\n"
                    "sys.stdout.buffer.write('holɐ'.encode('utf-8'))\n"
                )
            prov = KokoroTTSProvider()
            with mock.patch.dict(sys.modules, {"phonemizer": None}), mock.patch(
                "agent_tts.providers.kokoro.shutil.which", return_value=script
            ), mock.patch("agent_tts.providers.kokoro.subprocess.run") as run:
                # Keep a real UTF-8 subprocess on every OS without relying on
                # Windows executing a POSIX shell-script shebang.
                run.side_effect = lambda argv, **kwargs: real_run([sys.executable, script], **kwargs)
                self.assertEqual(prov._default_phonemize("hola mundo", "ef_dora"), "holɐ")
                run.assert_called_once_with(
                    [script, "--ipa", "-q", "--stdin", "-v", "es"],
                    input=b"hola mundo",
                    stdout=subprocess.PIPE,
                    stderr=subprocess.DEVNULL,
                    timeout=30,
                    check=True,
                )

    def test_espeak_voice_mapping(self):
        prov = KokoroTTSProvider()
        self.assertEqual(prov._espeak_voice("ef_dora"), "es")
        self.assertEqual(prov._espeak_voice("em_alex"), "es")
        self.assertEqual(prov._espeak_voice("af_heart"), "en-us")
        self.assertEqual(prov._espeak_voice("x_mystery"), "en-us")

    def test_missing_voice_bin_raises_actionable_error(self):
        with tempfile.TemporaryDirectory() as tmp:
            _make_store(tmp)
            prov = KokoroTTSProvider(
                store_root=tmp,
                session_factory=lambda p: FakeSession(),
                phonemize_fn=lambda text, voice: "hola",
            )
            with self.assertRaises(RuntimeError) as ctx:
                asyncio.run(prov.synthesize("hola", "af_heart", "+0%"))
            self.assertIn("voice install kokoro", str(ctx.exception))


@unittest.skipUnless(NUMPY_AVAILABLE, "numpy required for inference input building")
class TestKokoroSynthesis(unittest.TestCase):
    @unittest.skipUnless(_SYNTHESIS_AVAILABLE, _SYNTHESIS_SKIP_REASON)
    def test_happy_path_produces_wav_with_boundaries(self):
        with tempfile.TemporaryDirectory() as tmp:
            _make_store(tmp)
            session = FakeSession()
            prov = KokoroTTSProvider(
                store_root=tmp,
                session_factory=lambda p: session,
                phonemize_fn=lambda text, voice: "hola",
            )
            self.assertTrue(prov.is_available())
            result = asyncio.run(prov.synthesize("Hola mundo", "ef_dora", "+0%"))

            # WAV container: RIFF header, 16-bit mono 24 kHz.
            self.assertTrue(bytes(result).startswith(b"RIFF"))
            self.assertEqual(struct.unpack("<I", result[24:28])[0], 24000)
            self.assertGreater(len(result), 44)
            self.assertEqual(result.boundaries.sentences[0].text, "Hola mundo")

            # Inference inputs: padded token ids, 1x256 style, speed scalar.
            self.assertEqual(len(session.calls), 1)
            feed = session.calls[0]
            tokens = feed["input_ids"].tolist()[0]
            self.assertEqual(tokens, [0, 50, 57, 54, 43, 0])  # pad + hola + pad
            self.assertEqual(float(feed["speed"][0]), 1.0)

    @unittest.skipUnless(_SYNTHESIS_AVAILABLE, _SYNTHESIS_SKIP_REASON)
    def test_long_text_is_split_into_chunks_within_model_context(self):
        # The real model's BERT encoder has 512 positions (510 ids + 2 pads);
        # a whole agent message in one run failed with "invalid expand shape".
        vocab = {"$": 0, " ": 16, ".": 4, "h": 50, "o": 57, "l": 54, "a": 43}
        phonemes = " ".join(["hola."] * 400)  # 2399 ids, far above 510
        with tempfile.TemporaryDirectory() as tmp:
            _make_store(tmp, vocab=vocab)
            session = FakeSession()
            prov = KokoroTTSProvider(
                store_root=tmp,
                session_factory=lambda p: session,
                phonemize_fn=lambda text, voice: phonemes,
            )
            result = asyncio.run(prov.synthesize("Hola. " * 400, "ef_dora", "+0%"))

            self.assertGreater(len(session.calls), 1)
            chunks = [c["input_ids"].tolist()[0] for c in session.calls]
            for chunk in chunks:
                self.assertLessEqual(len(chunk), 512)
                self.assertEqual((chunk[0], chunk[-1]), (0, 0))  # padded per run
            # Every id is kept, in order, and splits land after a word.
            inner = [chunk[1:-1] for chunk in chunks]
            self.assertEqual(sum(inner, []), [vocab[ch] for ch in phonemes])
            for part in inner[:-1]:
                self.assertIn(part[-1], (vocab[" "], vocab["."]))
            # The audio of every run is concatenated into one WAV.
            self.assertEqual(len(result) - 44, len(session.calls) * SAMPLES * 2)

    @unittest.skipUnless(_SYNTHESIS_AVAILABLE, _SYNTHESIS_SKIP_REASON)
    def test_long_text_without_separators_is_hard_split(self):
        with tempfile.TemporaryDirectory() as tmp:
            _make_store(tmp)
            session = FakeSession()
            prov = KokoroTTSProvider(
                store_root=tmp,
                session_factory=lambda p: session,
                phonemize_fn=lambda text, voice: "hola" * 300,
            )
            asyncio.run(prov.synthesize("x", "ef_dora", "+0%"))

            chunks = [c["input_ids"].tolist()[0] for c in session.calls]
            self.assertEqual([len(c) for c in chunks], [512, 512, 182])

    @unittest.skipUnless(_SYNTHESIS_AVAILABLE, _SYNTHESIS_SKIP_REASON)
    def test_legacy_tokens_export_falls_back_to_tokens_name(self):
        with tempfile.TemporaryDirectory() as tmp:
            _make_store(tmp)
            session = FakeSession(token_input_name="tokens")
            prov = KokoroTTSProvider(
                store_root=tmp,
                session_factory=lambda p: session,
                phonemize_fn=lambda text, voice: "hola",
            )
            asyncio.run(prov.synthesize("Hola", "ef_dora", "+0%"))
            self.assertIn("tokens", session.calls[0])
            self.assertNotIn("input_ids", session.calls[0])

    @unittest.skipUnless(_SYNTHESIS_AVAILABLE, _SYNTHESIS_SKIP_REASON)
    def test_non_introspectable_session_falls_back_to_tokens_name(self):
        with tempfile.TemporaryDirectory() as tmp:
            _make_store(tmp)
            session = FakeSession(token_input_name="tokens", introspectable=False)
            prov = KokoroTTSProvider(
                store_root=tmp,
                session_factory=lambda p: session,
                phonemize_fn=lambda text, voice: "hola",
            )
            asyncio.run(prov.synthesize("Hola", "ef_dora", "+0%"))
            self.assertIn("tokens", session.calls[0])

    @unittest.skipUnless(_SYNTHESIS_AVAILABLE, _SYNTHESIS_SKIP_REASON)
    def test_speed_rank_matches_declared_model_shape(self):
        # Shipped export: speed declared [1] -> rank-1 feed.
        with tempfile.TemporaryDirectory() as tmp:
            _make_store(tmp)
            session = FakeSession()  # declares shape [1]
            prov = KokoroTTSProvider(
                store_root=tmp,
                session_factory=lambda p: session,
                phonemize_fn=lambda text, voice: "hola",
            )
            asyncio.run(prov.synthesize("Hola", "ef_dora", "+20%"))
            import numpy as np

            speed = session.calls[0]["speed"]
            self.assertIsInstance(speed, np.ndarray)
            self.assertEqual(speed.shape, (1,))
            self.assertAlmostEqual(float(speed[0]), 1.2)

        # Legacy rank-0 export: speed declared [] -> scalar feed.
        with tempfile.TemporaryDirectory() as tmp:
            _make_store(tmp)

            class Rank0Session(FakeSession):
                def get_inputs(self):
                    return [
                        _InputInfo(self.token_input_name),
                        _InputInfo("style", shape=[1, 256]),
                        _InputInfo("speed", shape=[]),
                    ]

            session = Rank0Session()
            prov = KokoroTTSProvider(
                store_root=tmp,
                session_factory=lambda p: session,
                phonemize_fn=lambda text, voice: "hola",
            )
            asyncio.run(prov.synthesize("Hola", "ef_dora", "+0%"))
            self.assertIsInstance(session.calls[0]["speed"], float)

    def test_token_input_name_is_cached_per_session(self):
        with tempfile.TemporaryDirectory() as tmp:
            _make_store(tmp)
            session = FakeSession()
            prov = KokoroTTSProvider(
                store_root=tmp,
                session_factory=lambda p: session,
                phonemize_fn=lambda text, voice: "hola",
            )
            name_first = prov._token_input_name_for(session)
            session.introspectable = False  # would raise on a second introspection
            self.assertEqual(prov._token_input_name_for(session), name_first)

    @unittest.skipUnless(_SYNTHESIS_AVAILABLE, _SYNTHESIS_SKIP_REASON)
    @unittest.skipUnless(NUMPY_AVAILABLE, "numpy required for real session output shape")
    def test_numpy_session_output_is_normalized_to_f32_bytes(self):
        with tempfile.TemporaryDirectory() as tmp:
            _make_store(tmp)
            session = FakeSession()
            session.return_numpy = True  # real sessions: 2-D float32 arrays
            prov = KokoroTTSProvider(
                store_root=tmp,
                session_factory=lambda p: session,
                phonemize_fn=lambda text, voice: "hola",
            )
            result = asyncio.run(prov.synthesize("Hola", "ef_dora", "+0%"))
            self.assertTrue(bytes(result).startswith(b"RIFF"))
            pcm_len = len(bytes(result)) - 44
            self.assertEqual(pcm_len, SAMPLES * 2)  # 16-bit samples out of 32 f32
            # Determinism: same fake waveform, same PCM bytes.
            import struct as _struct

            expected = b"".join(
                _struct.pack("<h", int(max(-1.0, min(1.0, v)) * 32767))
                for v in struct.unpack(f"<{SAMPLES}f", _fake_audio_f32())
            )
            self.assertEqual(bytes(result)[44:], expected)

    @unittest.skipUnless(_SYNTHESIS_AVAILABLE, _SYNTHESIS_SKIP_REASON)
    def test_rate_maps_to_speed_multiplier(self):
        with tempfile.TemporaryDirectory() as tmp:
            _make_store(tmp)
            session = FakeSession()
            prov = KokoroTTSProvider(
                store_root=tmp,
                session_factory=lambda p: session,
                phonemize_fn=lambda text, voice: "hola",
            )
            asyncio.run(prov.synthesize("Hola", "ef_dora", "+20%"))
            self.assertAlmostEqual(float(session.calls[0]["speed"][0]), 1.2)

    def test_stop_checker_discards_synthesis(self):
        with tempfile.TemporaryDirectory() as tmp:
            _make_store(tmp)
            prov = KokoroTTSProvider(
                store_root=tmp,
                session_factory=lambda p: FakeSession(),
                phonemize_fn=lambda text, voice: "hola",
            )
            result = asyncio.run(prov.synthesize("Hola", "ef_dora", "+0%", stop_checker=lambda: True))
            self.assertEqual(bytes(result), b"")

    def test_empty_text_short_circuits(self):
        with tempfile.TemporaryDirectory() as tmp:
            _make_store(tmp)
            prov = KokoroTTSProvider(
                store_root=tmp,
                session_factory=lambda p: FakeSession(),
                phonemize_fn=lambda text, voice: "hola",
            )
            result = asyncio.run(prov.synthesize("   ", "ef_dora", "+0%"))
            self.assertEqual(bytes(result), b"")


class TestKokoroStoreIntegration(unittest.TestCase):
    def test_installed_store_voice_is_available(self):
        from agent_tts.voices import install_voice

        tmp = tempfile.mkdtemp(prefix="agent-tts-kokoro-itest-")
        self.addCleanup(shutil.rmtree, tmp, ignore_errors=True)
        sources = os.path.join(tmp, "sources")

        def write(rel: str, payload: bytes):
            path = os.path.join(sources, rel)
            os.makedirs(os.path.dirname(path), exist_ok=True)
            with open(path, "wb") as f:
                f.write(payload)

        write("onnx/model.onnx", b"kokoro-weights")
        write("config.json", b'{"vocab": {"$": 0}}')
        for voice in ("ef_dora", "em_alex", "em_santa", "af_heart"):
            write(f"voices/{voice}.bin", b"\x00" * 1024)

        def fetch(url: str, dest: str) -> None:
            rel = url.split("/resolve/", 1)[1].split("/", 1)[1]
            shutil.copyfile(os.path.join(sources, rel), dest)

        install_voice("kokoro", store_root=os.path.join(tmp, "store"), fetch=fetch, progress=False)
        prov = KokoroTTSProvider(store_root=os.path.join(tmp, "store"))
        self.assertTrue(prov.is_available())
        self.assertTrue(os.path.isfile(os.path.join(prov.voices_dir, "ef_dora.bin")))


if __name__ == "__main__":
    unittest.main()
