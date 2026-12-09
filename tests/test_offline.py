"""Checks that need no microphone, no network and no third-party package.

Run with:  python -m unittest discover -s tests -v
"""
import ast
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))


class LanguageTests(unittest.TestCase):
    def test_arabic(self):
        from core import lang
        self.assertEqual(lang.detect("افتح المتصفح"), lang.ARABIC)
        self.assertTrue(lang.is_arabic("ما هو الطقس اليوم؟"))

    def test_english(self):
        from core import lang
        self.assertEqual(lang.detect("open the browser"), lang.ENGLISH)

    def test_borrowed_name_does_not_flip_language(self):
        from core import lang
        self.assertEqual(lang.detect("send Ahmed a message"), lang.ENGLISH)
        self.assertEqual(lang.detect("open WhatsApp and send أحمد a message"), lang.ENGLISH)

    def test_instruction_mentions_only_the_two_languages(self):
        from core import lang
        text = lang.instruction("auto").lower()
        self.assertIn("arabic", text)
        self.assertIn("english", text)
        self.assertNotIn("french", text)
        self.assertNotIn("spanish", text)

    def test_stt_and_voice_codes(self):
        from core import lang
        self.assertEqual(lang.stt_code("ar"), "ar")
        self.assertEqual(lang.stt_code("en"), "en")
        self.assertIsNone(lang.stt_code("auto"))
        self.assertTrue(lang.voice_matches("ar_JO-lina", "ar"))
        self.assertFalse(lang.voice_matches("en_US-amy", "ar"))


class ConfigTests(unittest.TestCase):
    def test_defaults_are_sane(self):
        from memory import config_manager as cm
        self.assertIn(cm.get_auto_route(), ("off", "local_first", "cloud_first", "energy"))
        self.assertIn(cm.get_language_mode(), ("auto", "en", "ar"))
        self.assertIsInstance(cm.get_clap_enabled(), bool)
        self.assertIsInstance(cm.get_wake_on_launch(), bool)
        self.assertIsInstance(cm.get_resume_reconnect(), bool)
        self.assertGreater(cm.get_clap_threshold(), 0.0)
        self.assertGreater(cm.get_clap_gap_ms(), 0)


class AutostartTests(unittest.TestCase):
    def test_import_and_query_do_not_raise(self):
        from core import autostart
        self.assertIsInstance(autostart.is_enabled(), bool)


class PluginContractTests(unittest.TestCase):
    """Every plugin file must declare the dict the loader reads."""

    REQUIRED = {"name", "description", "parameters"}

    def test_every_plugin_declares_a_schema(self):
        for path in sorted((ROOT / "plugins").glob("*.py")):
            if path.name.startswith("_"):
                continue
            tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
            assigns = [
                n for n in tree.body
                if isinstance(n, ast.Assign)
                and any(isinstance(t, ast.Name) and t.id == "PLUGIN" for t in n.targets)
            ]
            self.assertTrue(assigns, f"{path.name}: no PLUGIN = {{...}}")
            value = assigns[0].value
            self.assertIsInstance(value, ast.Dict, f"{path.name}: PLUGIN is not a dict")
            keys = {
                k.value for k in value.keys
                if isinstance(k, ast.Constant) and isinstance(k.value, str)
            }
            missing = self.REQUIRED - keys
            self.assertFalse(missing, f"{path.name}: missing {sorted(missing)}")
            self.assertTrue(
                any(isinstance(n, ast.FunctionDef) and n.name == "run" for n in tree.body),
                f"{path.name}: no run() function",
            )


if __name__ == "__main__":
    unittest.main()


class NewFeatureTests(unittest.TestCase):
    """Barge-in, online/offline, security workbench, mini mode — no network."""

    def test_new_settings_have_sane_defaults(self):
        from memory import config_manager as cm
        self.assertIsInstance(cm.get_barge_in_enabled(), bool)
        self.assertIn(cm.get_network_mode(), ("auto", "online", "offline"))
        off = cm.get_offline_pipeline()
        for slot in ("stt", "llm", "tts", "ollama_model"):
            self.assertTrue(off.get(slot))
        self.assertIsInstance(cm.get_security_scope(), list)

    def test_echo_guard_tells_user_from_echo(self):
        import numpy as np
        from core.echo import EchoGuard
        g, sr = EchoGuard(), 16000
        t = np.arange(1024) / sr

        def tone(f, a):
            return (a * 32767 * np.sin(2 * np.pi * f * t)).astype(np.int16)

        def lvl(x):
            return float(np.sqrt(np.mean((x / 32768.0) ** 2))) * 4
        out = tone(300, 0.3) + tone(900, 0.1)
        echo = (out * 0.5).astype(np.int16)
        for _ in range(40):
            g.note_output(out, sr, lvl(out))
            g.is_user_speech(echo, sr, lvl(echo))
        self.assertFalse(any(g.is_user_speech(echo, sr, lvl(echo)) for _ in range(10)))
        user = echo + tone(2200, 0.3) + tone(3500, 0.2)
        self.assertTrue(all(g.is_user_speech(user, sr, lvl(user)) for _ in range(10)))

    def test_connectivity_debounce(self):
        from core import connectivity as c
        c.mark_offline()
        self.assertFalse(c.is_online())          # cached failure, believed at once

    def test_security_scope_rules(self):
        from plugins import security_ops as s
        self.assertTrue(s._in_scope("127.0.0.1")[0])
        self.assertTrue(s._in_scope("192.168.0.0/24")[0])
        self.assertFalse(s._in_scope("8.8.8.8")[0])
        self.assertEqual(s._host_of("https://a.b:8443/x"), "a.b")
        self.assertEqual(s._host_of("10.0.0.0/24"), "10.0.0.0/24")

    def test_security_plugin_never_raises(self):
        from plugins import security_ops as s
        self.assertIn("MD5", s.run({"action": "hash",
                                    "query": "5f4dcc3b5aa765d61d8327deb882cf99"}))
        self.assertIsInstance(s.run({"action": "nonsense"}), str)
        self.assertIn("public address", s.run({"action": "recon", "target": "8.8.8.8"}))

    def test_mini_plugin_without_player(self):
        from plugins import mini_mode
        self.assertIsInstance(mini_mode.run({"mode": "mini"}, player=None), str)


class EchoShapeTests(unittest.TestCase):
    def test_mic_shaped_blocks_are_classified(self):
        """sounddevice delivers (frames, 1); the guard must judge those too."""
        import numpy as np
        from core.echo import EchoGuard
        g, sr = EchoGuard(), 16000
        t = np.arange(1024) / sr
        def tone(f, a):
            return (a * 32767 * np.sin(2 * np.pi * f * t)).astype(np.int16)
        lvl = lambda x: float(np.sqrt(np.mean((x / 32768.0) ** 2))) * 4
        out = tone(300, 0.3) + tone(900, 0.1)
        echo = (out * 0.5).astype(np.int16).reshape(-1, 1)
        for _ in range(40):
            g.note_output(out, sr, lvl(out))
            g.is_user_speech(echo, sr, lvl(echo))
        self.assertGreater(g.last_similarity, 0.5)      # it really compared
        user = (echo[:, 0] + tone(2200, 0.3) + tone(3500, 0.2)).reshape(-1, 1)
        self.assertTrue(all(g.is_user_speech(user, sr, lvl(user)) for _ in range(6)))


class WhisperLanguageRestrictionTests(unittest.TestCase):
    def test_arabic_misheard_as_urdu_is_kept_arabic(self):
        """Offline detection must choose between English and Arabic only."""
        from providers.stt_whisper import WhisperSTT
        stt = WhisperSTT({"backend": "local", "allowed_languages": ["en", "ar"]})

        class Fake:
            def detect_language(self, audio=None):
                return "ur", 0.6, [("ur", 0.6), ("ar", 0.3), ("en", 0.1)]
        stt._model = Fake()
        code, conf = stt._pick_allowed([0.0] * 16000)
        self.assertEqual(code, "ar")
        self.assertGreater(conf, 0.7)

    def test_unrestricted_leaves_detection_to_whisper(self):
        from providers.stt_whisper import WhisperSTT
        self.assertEqual(WhisperSTT({})._pick_allowed([0.0])[0], "")


class AssistantModeTests(unittest.TestCase):
    """Silent replies, full access, quiet jobs and failure recovery."""

    def setUp(self):
        from core import modes
        self.modes = modes
        self._saved = (modes._save, dict(modes._state))
        modes._save = lambda key, value: None          # never touch the settings file
        modes._state.update(silent=False, full_access=False, quiet_task=False)

    def tearDown(self):
        self.modes._save = self._saved[0]
        self.modes._state.clear()
        self.modes._state.update(self._saved[1])

    def test_plugin_switches_modes(self):
        from plugins import assistant_mode as am
        am.run({"mode": "silent_on"})
        self.assertTrue(self.modes.speaking_muted())
        am.run({"mode": "silent_off"})
        self.assertFalse(self.modes.speaking_muted())
        am.run({"mode": "quiet_start", "task": "tidy downloads"})
        self.assertTrue(self.modes.speaking_muted())
        am.run({"mode": "quiet_done"})
        self.assertFalse(self.modes.speaking_muted())
        self.assertIn("Unknown", am.run({"mode": "nope"}))

    def test_full_access_skips_confirmation_but_not_scan_scope(self):
        from core import confirm
        ran = []
        self.modes.set_full_access(True, persist=False)
        out = confirm.request("shell:ls", "Run it?", "ls", lambda: ran.append(1) or "ok")
        self.assertEqual(ran, [1])
        self.assertIn("full access", out)
        out = confirm.request("scope:example.com", "Authorise?", "x",
                              lambda: ran.append(2) or "ok")
        self.assertEqual(ran, [1])                      # scope still waits for a human

    def test_without_full_access_nothing_runs_unconfirmed(self):
        from core import confirm
        ran = []
        confirm.request("shell:rm x", "Run it?", "rm x", lambda: ran.append(1) or "ok")
        self.assertEqual(ran, [])

    def test_background_shell_needs_full_access(self):
        from plugins import shell_commander as sh
        out = sh.run({"command": "echo hi", "background": True})
        self.assertIn("full access", out)

    def test_failures_are_recognised(self):
        import main
        self.assertTrue(main._tool_failed("The command exited with code 1. Output:\nx"))
        self.assertTrue(main._tool_failed("Tool 'open_app' failed: boom"))
        self.assertTrue(main._tool_failed("status=failed action=x reason=y"))
        self.assertFalse(main._tool_failed("The command succeeded. Output:\nhi"))
        self.assertFalse(main._tool_failed("status=ask action=x"))
