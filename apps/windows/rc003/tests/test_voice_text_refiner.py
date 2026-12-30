import io
import json
import logging
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import threading
import unittest
import urllib.error

from ovb_rc003 import config as app_config
from ovb_rc003 import local_speech_provider as speech
from ovb_rc003 import voice_text_refiner as refiner


class _FakeHttpResponse:
    def __init__(self, body: bytes, status: int = 200):
        self._body = body
        self.status = status

    def read(self, n: int = -1) -> bytes:
        if n < 0:
            return self._body
        return self._body[:n]

    def __enter__(self):
        return self

    def __exit__(self, exc_type, exc, tb):
        return False


class _RecordingHandler(logging.Handler):
    def __init__(self):
        super().__init__()
        self.messages: list[str] = []

    def emit(self, record: logging.LogRecord) -> None:
        self.messages.append(self.format(record))


def _fake_worker(pipe, engine, model, threads, root):
    pipe.send(("ready", None))
    try:
        while True:
            op, payload = pipe.recv()
            if op == "reset":
                pipe.send(("ok", None))
            elif op == "feed":
                pipe.send(("ok", None))
            elif op == "finish":
                pipe.send(("text", "哎就是帮我写个脚本"))
    except (EOFError, BrokenPipeError, OSError):
        pass
    finally:
        pipe.close()


class VoiceTextRefinerUrlTests(unittest.TestCase):
    def test_valid_urls_normalize_to_chat_completions(self):
        cases = (
            (
                "https://dashscope.aliyuncs.com/compatible-mode/v1",
                "https://dashscope.aliyuncs.com/compatible-mode/v1/chat/completions",
            ),
            (
                "https://llm-abc123.cn-beijing.maas.aliyuncs.com/compatible-mode/v1/",
                "https://llm-abc123.cn-beijing.maas.aliyuncs.com/compatible-mode/v1/chat/completions",
            ),
            (
                "https://open.bigmodel.cn/api/paas/v4/chat/completions",
                "https://open.bigmodel.cn/api/paas/v4/chat/completions",
            ),
            (
                "http://127.0.0.1:8000/v1",
                "http://127.0.0.1:8000/v1/chat/completions",
            ),
            (
                "http://localhost:11434/v1/",
                "http://localhost:11434/v1/chat/completions",
            ),
        )
        for raw, expected in cases:
            with self.subTest(raw=raw):
                self.assertEqual(refiner.resolve_chat_completions_url(raw), expected)

    def test_invalid_urls_are_rejected(self):
        bad_urls = (
            "",
            "   ",
            "http://example.com/v1",
            "ftp://example.com/v1",
            "https://user:pass@example.com/v1",
            "https://example.com/v1?key=123",
            "https://example.com/v1#frag",
            "https://example.com/v1 bad",
        )
        for raw in bad_urls:
            with self.subTest(raw=raw):
                with self.assertRaises(ValueError):
                    refiner.resolve_chat_completions_url(raw)


class VoiceTextRefinerSecretAndConfigTests(unittest.TestCase):
    def test_api_key_roundtrip_and_clear_windows_or_mock_dpapi(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            secret = "sk-test-secret-key-987654321"
            if sys.platform == "win32":
                refiner.save_api_key(root, secret)
                raw_bytes = refiner.secret_path(root).read_bytes()
                self.assertTrue(raw_bytes.startswith(b"VNRK1"))
                self.assertNotIn(secret.encode("utf-8"), raw_bytes)
                self.assertTrue(refiner.has_api_key(root))
                self.assertEqual(refiner.load_api_key(root), secret)
                refiner.clear_api_key(root)
                self.assertFalse(refiner.has_api_key(root))
                self.assertEqual(refiner.load_api_key(root), "")
            else:
                refiner.save_api_key(
                    root,
                    secret,
                    platform="win32",
                    protect_bytes=lambda data: b"ENC:" + data[::-1],
                )
                raw_bytes = refiner.secret_path(root).read_bytes()
                self.assertTrue(raw_bytes.startswith(b"VNRK1ENC:"))
                self.assertNotIn(secret.encode("utf-8"), raw_bytes)
                loaded = refiner.load_api_key(
                    root,
                    platform="win32",
                    unprotect_bytes=lambda data: data[4:][::-1],
                )
                self.assertEqual(loaded, secret)
                refiner.clear_api_key(root)
                self.assertFalse(refiner.secret_path(root).exists())

    def test_config_roundtrip_normalizes_and_never_stores_api_key(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            cfg = app_config.default_config()
            cfg["voice_text_refine"] = {
                "mode": "prompt",
                "preset": "aliyun_bailian",
                "base_url": "https://dashscope.aliyuncs.com/compatible-mode/v1",
                "model": "qwen-flash",
                "hotwords": "VibeNano, Fun-ASR-Nano",
                "custom_prompt": "",
                "timeout_seconds": 99.0,
                "api_key": "sk-should-be-stripped",
            }
            cfg_path = root / app_config.CONFIG_FILENAME
            app_config.save_config(cfg_path, cfg)
            raw_json = cfg_path.read_text(encoding="utf-8")
            self.assertNotIn("sk-should-be-stripped", raw_json)
            self.assertNotIn('"api_key"', raw_json)

            loaded = app_config.load_config(cfg_path)
            refine_cfg = loaded["voice_text_refine"]
            self.assertEqual(refine_cfg["mode"], refiner.MODE_PROMPT)
            self.assertEqual(refine_cfg["model"], "qwen-flash")
            self.assertEqual(refine_cfg["timeout_seconds"], refiner.MAX_TIMEOUT_SECONDS)


class VoiceTextRefinerProtocolTests(unittest.TestCase):
    def test_payload_sets_provider_thinking_flags_and_hotwords(self):
        aliyun_payload = refiner._build_request_payload(
            {
                "mode": "cleanup",
                "preset": "aliyun_bailian",
                "base_url": "https://dashscope.aliyuncs.com/compatible-mode/v1",
                "model": "qwen-flash",
                "hotwords": "VibeNano, Fun-ASR-Nano",
            },
            "哎就是打开维纳诺",
            "https://dashscope.aliyuncs.com/compatible-mode/v1/chat/completions",
        )
        self.assertIs(aliyun_payload.get("enable_thinking"), False)
        self.assertIn("VibeNano, Fun-ASR-Nano", aliyun_payload["messages"][0]["content"])
        self.assertGreater(len(aliyun_payload["messages"]), 2)
        self.assertIn("<transcript>", aliyun_payload["messages"][-1]["content"])
        self.assertIn("哎就是打开维纳诺", aliyun_payload["messages"][-1]["content"])

        zhipu_payload = refiner._build_request_payload(
            {
                "mode": "cleanup",
                "preset": "zhipu",
                "base_url": "https://open.bigmodel.cn/api/paas/v4",
                "model": "glm-4.7-flash",
            },
            "你好",
            "https://open.bigmodel.cn/api/paas/v4/chat/completions",
        )
        self.assertEqual(zhipu_payload.get("thinking"), {"type": "disabled"})

        generic_payload = refiner._build_request_payload(
            {
                "mode": "prompt",
                "preset": "cerebras",
                "base_url": "https://api.cerebras.ai/v1",
                "model": "qwen-3-32b",
            },
            "帮我写个单元测试",
            "https://api.cerebras.ai/v1/chat/completions",
        )
        self.assertNotIn("enable_thinking", generic_payload)
        self.assertNotIn("thinking", generic_payload)

    def test_extract_strips_think_tags_and_wrapping_quotes(self):
        payload = {
            "choices": [
                {
                    "message": {
                        "content": "<think>internal reasoning</think>\n“帮我写一个读取 CSV 并统计总数的 Python 脚本。”"
                    }
                }
            ]
        }
        cleaned = refiner._extract_refined_text(json.dumps(payload).encode("utf-8"))
        self.assertEqual(cleaned, "帮我写一个读取 CSV 并统计总数的 Python 脚本。")

        tagged_payload = {
            "choices": [
                {"message": {"content": "<transcript>今天天气怎么样？</transcript>"}}
            ]
        }
        self.assertEqual(
            refiner._extract_refined_text(json.dumps(tagged_payload).encode("utf-8")),
            "今天天气怎么样？",
        )

    def test_cleanup_mode_rejects_assistant_style_reply_and_falls_back(self):
        settings = {
            "mode": "cleanup",
            "preset": "aliyun_bailian",
            "base_url": "https://dashscope.aliyuncs.com/compatible-mode/v1",
            "model": "qwen-flash",
        }
        original = "帮我查一下今天北京天气怎么样"

        def answer_opener(req, timeout=None, context=None):
            body = json.dumps(
                {
                    "choices": [
                        {
                            "message": {
                                "content": "好的，我可以帮你查一下天气，不过作为AI我无法获取实时天气信息。"
                            }
                        }
                    ]
                }
            ).encode("utf-8")
            return _FakeHttpResponse(body)

        outcome = refiner.refine_text(original, settings, "sk-key", opener=answer_opener)
        self.assertFalse(outcome.used_cloud)
        self.assertEqual(outcome.text, original)
        self.assertEqual(outcome.reason, "output_length_anomaly")

    def test_refine_text_for_delivery_success_and_privacy_safe_logging(self):
        captured_requests = []

        def fake_opener(req, timeout=None, context=None):
            captured_requests.append((req.full_url, req.get_header("Authorization"), timeout))
            body = json.dumps(
                {
                    "choices": [
                        {
                            "message": {
                                "content": "请帮我编写一个读取 CSV 文件并统计总数的 Python 脚本。"
                            }
                        }
                    ]
                }
            ).encode("utf-8")
            return _FakeHttpResponse(body)

        logger = logging.getLogger("test.voice_text_refiner.privacy")
        logger.setLevel(logging.INFO)
        logger.propagate = False
        handler = _RecordingHandler()
        logger.addHandler(handler)
        self.addCleanup(lambda: logger.removeHandler(handler))

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            secret = "sk-very-secret-token-xyz"
            refiner.save_api_key(root, secret)
            settings = {
                "mode": "prompt",
                "preset": "aliyun_bailian",
                "base_url": "https://dashscope.aliyuncs.com/compatible-mode/v1",
                "model": "qwen-flash",
                "timeout_seconds": 4.5,
            }
            raw_speech = "哎那个帮我写个读csv统计总数的python脚本敏感词测试"
            refined = refiner.refine_text_for_delivery(
                raw_speech,
                settings,
                root,
                logger=logger,
                opener=fake_opener,
            )
            self.assertEqual(
                refined,
                "请帮我编写一个读取 CSV 文件并统计总数的 Python 脚本。",
            )
            self.assertEqual(len(captured_requests), 1)
            self.assertEqual(
                captured_requests[0][0],
                "https://dashscope.aliyuncs.com/compatible-mode/v1/chat/completions",
            )
            self.assertEqual(captured_requests[0][1], f"Bearer {secret}")
            joined_logs = "\n".join(handler.messages)
            self.assertIn("voice-text-refine outcome=ok", joined_logs)
            self.assertNotIn(secret, joined_logs)
            self.assertNotIn("敏感词测试", joined_logs)

    def test_failures_fall_back_to_original_text(self):
        settings = {
            "mode": "cleanup",
            "preset": "aliyun_bailian",
            "base_url": "https://dashscope.aliyuncs.com/compatible-mode/v1",
            "model": "qwen-flash",
        }
        original = "原始识别内容"

        def raise_http_401(req, timeout=None, context=None):
            raise urllib.error.HTTPError(
                req.full_url, 401, "Unauthorized", {}, io.BytesIO(b"unauthorized")
            )

        def raise_timeout(req, timeout=None, context=None):
            raise TimeoutError("timed out")

        def return_empty(req, timeout=None, context=None):
            return _FakeHttpResponse(json.dumps({"choices": [{"message": {"content": ""}}]}).encode("utf-8"))

        for opener, expected_reason in (
            (raise_http_401, "http_error"),
            (raise_timeout, "timeout"),
            (return_empty, "empty_output"),
        ):
            with self.subTest(expected_reason=expected_reason):
                outcome = refiner.refine_text(original, settings, "sk-key", opener=opener)
                self.assertFalse(outcome.ok)
                self.assertFalse(outcome.used_cloud)
                self.assertEqual(outcome.text, original)
                self.assertEqual(outcome.reason, expected_reason)

    def test_test_connection_formats_success_and_error(self):
        settings = {
            "mode": "off",
            "preset": "aliyun_bailian",
            "base_url": "https://dashscope.aliyuncs.com/compatible-mode/v1",
            "model": "qwen-flash",
        }

        def ok_opener(req, timeout=None, context=None):
            body = json.dumps(
                {"choices": [{"message": {"content": "帮我写一个读取 CSV 文件并统计总数的 Python 脚本。"}}]}
            ).encode("utf-8")
            return _FakeHttpResponse(body)

        ok_res = refiner.test_connection(settings, "sk-live", opener=ok_opener)
        self.assertTrue(ok_res.ok)
        self.assertIn("连接成功", ok_res.message)
        self.assertIn("Python 脚本", ok_res.preview)

        no_key = refiner.test_connection(settings, "", opener=ok_opener)
        self.assertFalse(no_key.ok)
        self.assertIn("API Key", no_key.message)

        def fail_401(req, timeout=None, context=None):
            raise urllib.error.HTTPError(req.full_url, 401, "Unauthorized", {}, io.BytesIO(b""))

        auth_fail = refiner.test_connection(settings, "sk-bad", opener=fail_401)
        self.assertFalse(auth_fail.ok)
        self.assertIn("401", auth_fail.message)


class LocalSpeechRefinerIntegrationTests(unittest.TestCase):
    def test_local_speech_runtime_applies_text_refiner_and_recovers_on_error(self):
        delivered = []
        done = threading.Event()

        def on_text(owner, value, target):
            delivered.append(value)
            done.set()
            return True

        with tempfile.TemporaryDirectory() as tmp:
            runtime = speech.LocalSpeechRuntime(
                Path(tmp),
                on_status=lambda *args: None,
                on_text=on_text,
                logger=None,
                engine=speech.NANO,
                worker_target=_fake_worker,
                text_refiner=lambda raw: f"规范后：{raw}",
            )
            self.addCleanup(lambda: runtime.close(timeout=3))
            self.assertTrue(runtime.submit(object(), b"\x01\x00" * 100, {}))
            self.assertTrue(done.wait(8))
            self.assertEqual(delivered, ["规范后：哎就是帮我写个脚本"])

        delivered.clear()
        done.clear()
        with tempfile.TemporaryDirectory() as tmp:
            def broken_refiner(raw):
                raise RuntimeError("boom")

            runtime = speech.LocalSpeechRuntime(
                Path(tmp),
                on_status=lambda *args: None,
                on_text=on_text,
                logger=None,
                engine=speech.NANO,
                worker_target=_fake_worker,
                text_refiner=broken_refiner,
            )
            self.addCleanup(lambda: runtime.close(timeout=3))
            self.assertTrue(runtime.submit(object(), b"\x01\x00" * 100, {}))
            self.assertTrue(done.wait(8))
            self.assertEqual(delivered, ["哎就是帮我写个脚本"])


_QML_REFINE_PROBE = r"""
import json
import os
from unittest.mock import Mock

from ovb_rc003 import qt_settings_app as m
from ovb_rc003 import voice_text_refiner as refiner
from ovb_rc003 import chromecast_etw_windows

m.config._frozen_program_root = lambda: None
m.single_instance.bridge_instance_running = lambda: False
m.wetype_control_windows.begin_input_profile_selection = Mock(
    return_value=Mock(result=Mock(return_value=False))
)
chromecast_etw_windows.sensitive_logging_enabled = lambda: True

def find(root, name):
    children = list(root.children())
    child_items = getattr(root, "childItems", None)
    if callable(child_items):
        children.extend(child for child in child_items() if child not in children)
    for child in children:
        if child.objectName() == name:
            return child
        found = find(child, name)
        if found is not None:
            return found
    return None

def render(window, app, count=10):
    for _ in range(count):
        window.grabWindow()
        app.processEvents()

classes = m._load_qt_classes()
QGuiApplication = classes["QGuiApplication"]
QQmlApplicationEngine = classes["QQmlApplicationEngine"]
QQuickStyle = classes["QQuickStyle"]
QUrl = classes["QUrl"]
qmlRegisterSingletonInstance = classes["qmlRegisterSingletonInstance"]
ButtonMappingModel = classes["ButtonMappingModel"]
SettingsController = classes["SettingsController"]
DiagnosticsController = classes["DiagnosticsController"]

QQuickStyle.setStyle("Basic")
app = QGuiApplication.instance() or QGuiApplication([])
config_root = m.config.config_root()
mapping_model = ButtonMappingModel()
settings_controller = SettingsController(mapping_model)
diagnostics_controller = DiagnosticsController(settings_controller, config_root)

qmlRegisterSingletonInstance(SettingsController, "OvbRc003Settings", 1, 0, "SettingsController", settings_controller)
qmlRegisterSingletonInstance(DiagnosticsController, "OvbRc003Settings", 1, 0, "DiagnosticsController", diagnostics_controller)
qmlRegisterSingletonInstance(ButtonMappingModel, "OvbRc003Settings", 1, 0, "ButtonMappingModel", mapping_model)

engine = QQmlApplicationEngine()
qml_dir = m._qml_directory()
engine.addImportPath(str(qml_dir))
warnings = []
engine.warnings.connect(lambda values: warnings.extend([w.toString() for w in values]))
engine.load(QUrl.fromLocalFile(str(qml_dir / "main.qml")))
assert len(engine.rootObjects()) == 1, "QML root failed to load"
window = engine.rootObjects()[0]
window.setProperty("width", 720)
window.setProperty("height", 560)
window.show()
render(window, app)

tab_bar = find(window, "tabBar")
assert tab_bar is not None
tab_bar.setProperty("currentIndex", 2)
render(window, app)

settings_controller.selectVoiceProgramMenuOption(4)
render(window, app)

row = find(window, "voiceRefineRow")
combo = find(window, "voiceRefineModeCombo")
config_btn = find(window, "voiceRefineConfigButton")
dialog = find(window, "voiceRefineDialog")
assert row is not None and row.property("visible")
assert combo is not None and config_btn is not None and dialog is not None

config_btn.clicked.emit()
render(window, app)
assert dialog.property("opened")

base_field = find(dialog, "voiceRefineBaseUrlField")
model_field = find(dialog, "voiceRefineModelField")
key_field = find(dialog, "voiceRefineApiKeyField")
hotwords_field = find(dialog, "voiceRefineHotwordsField")
save_btn = find(dialog, "voiceRefineSaveButton")
assert all(item is not None for item in (base_field, model_field, key_field, hotwords_field, save_btn))

base_field.setProperty("text", "https://dashscope.aliyuncs.com/compatible-mode/v1")
model_field.setProperty("text", "qwen-flash")
key_field.setProperty("text", "sk-qml-test-secret-001")
hotwords_field.setProperty("text", "VibeNano")
dialog.setProperty("draftModeIndex", 2)
save_btn.clicked.emit()
render(window, app)

assert not dialog.property("opened")
assert settings_controller.voiceTextRefineModeIndex == 2
assert settings_controller.voiceTextRefineConfigured
assert settings_controller.voiceTextRefineSummary == "qwen-flash"
assert refiner.load_api_key(config_root) == "sk-qml-test-secret-001"

raw_cfg = (config_root / "config.json").read_text(encoding="utf-8")
assert "sk-qml-test-secret-001" not in raw_cfg

print(json.dumps({"ok": True, "warnings": warnings}, ensure_ascii=False))
"""


class VoiceTextRefineQmlTests(unittest.TestCase):
    def test_qml_voice_refine_dialog_saves_encrypted_key_without_warnings(self):
        try:
            import PySide6  # noqa: F401
        except Exception:
            self.skipTest("PySide6 is not available in this interpreter")

        with tempfile.TemporaryDirectory() as tmp:
            env = dict(os.environ)
            env.pop("VIBENANO_PORTABLE_ROOT", None)
            env.setdefault("QT_QPA_PLATFORM", "offscreen")
            env["LOCALAPPDATA"] = tmp
            env["PYTHONIOENCODING"] = "utf-8"
            env["PYTHONPATH"] = str(Path(__file__).resolve().parents[1] / "src")
            proc = subprocess.run(
                [sys.executable, "-c", _QML_REFINE_PROBE],
                capture_output=True,
                text=True,
                encoding="utf-8",
                errors="replace",
                env=env,
                timeout=60,
                check=False,
            )
            self.assertEqual(
                proc.returncode,
                0,
                f"QML probe failed:\nSTDOUT:\n{proc.stdout}\nSTDERR:\n{proc.stderr}",
            )
            lines = [line for line in proc.stdout.splitlines() if line.strip().startswith("{")]
            self.assertTrue(lines, f"missing JSON probe result:\n{proc.stdout}\n{proc.stderr}")
            data = json.loads(lines[-1])
            self.assertTrue(data["ok"])
            self.assertEqual(data["warnings"], [], f"QML warnings: {data['warnings']}")
