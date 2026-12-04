from __future__ import annotations

import json
import sys
import unittest
from pathlib import Path
from types import SimpleNamespace


ROOT = Path(__file__).resolve().parent.parent
AGENT_DIR = ROOT / "agent"
if str(AGENT_DIR) not in sys.path:
    sys.path.insert(0, str(AGENT_DIR))

from qjnn_foreground import (  # noqa: E402
    PackageForegroundRecognition,
    focused_package,
    parse_focused_package,
)
from qjnn_privacy import PrivateLoginForegroundRecognition  # noqa: E402
from check_project import check_pipeline_references  # noqa: E402


class FakeController:
    info = {
        "adb_path": r"D:\fake\adb.exe",
        "adb_serial": "127.0.0.1:5555",
    }


def completed(stdout: str, returncode: int = 0):
    return SimpleNamespace(stdout=stdout, stderr="", returncode=returncode)


class ForegroundParsingTests(unittest.TestCase):
    def test_android_15_top_resumed_activity(self):
        output = (
            "topResumedActivity=ActivityRecord{67614038 u0 "
            "app.lawnchair/.LawnchairLauncher t2}"
        )
        self.assertEqual(parse_focused_package(output), "app.lawnchair")

    def test_legacy_current_focus(self):
        output = (
            "mCurrentFocus=Window{123 u0 "
            "com.tencent.tmgp.qjnn/com.tencent.tmgp.qjnn.MainActivity}"
        )
        self.assertEqual(parse_focused_package(output), "com.tencent.tmgp.qjnn")

    def test_window_query_avoids_android_15_activity_dump_crash(self):
        calls = []

        def runner(command, *, timeout):
            calls.append((command, timeout))
            if command[-2:] == ["activity", "activities"]:
                return completed("no resumed activity")
            return completed(
                "mFocusedApp=ActivityRecord{1 u0 "
                "com.tencent.tmgp.qjnn/.MainActivity t1}"
            )

        self.assertEqual(
            focused_package(FakeController(), process_runner=runner),
            "com.tencent.tmgp.qjnn",
        )
        self.assertEqual(len(calls), 1)
        self.assertEqual(calls[0][0][-2:], ["window", "displays"])

    def test_missing_display_focus_falls_back_to_full_window_dump(self):
        calls = []
        def runner(command, *, timeout):
            calls.append(command)
            if command[-1] == 'displays':
                return completed('no display focus')
            return completed('mCurrentFocus=Window{1 u0 app.lawnchair/.LawnchairLauncher}')
        self.assertEqual(focused_package(FakeController(), process_runner=runner), 'app.lawnchair')
        self.assertEqual(calls[-1][-1], 'window')
        self.assertTrue(all('activity' not in call for call in calls))

    def test_unresolved_window_focus_does_not_query_activity_service(self):
        calls = []
        def runner(command, *, timeout):
            calls.append(command)
            return completed('mCurrentFocus=null')
        self.assertIsNone(focused_package(FakeController(), process_runner=runner))
        self.assertEqual(len(calls), 2)
        self.assertTrue(all('activity' not in call for call in calls))


class ForegroundRecognitionTests(unittest.TestCase):
    @staticmethod
    def context():
        return SimpleNamespace(tasker=SimpleNamespace(controller=FakeController()))

    @staticmethod
    def argv(package: str = "com.tencent.tmgp.qjnn"):
        return SimpleNamespace(custom_recognition_param=json.dumps({"package": package}))

    def test_desktop_does_not_match_qjnn(self):
        recognition = PackageForegroundRecognition(lambda _: "app.lawnchair")
        result = recognition.analyze(self.context(), self.argv())
        self.assertIsNone(result.box)
        self.assertFalse(result.detail["foreground"])

    def test_unknown_foreground_fails_closed(self):
        recognition = PackageForegroundRecognition(lambda _: None)
        result = recognition.analyze(self.context(), self.argv())
        self.assertIsNone(result.box)
        self.assertFalse(result.detail["foreground"])

    def test_qjnn_matches_exact_package_only(self):
        recognition = PackageForegroundRecognition(
            lambda _: "com.tencent.tmgp.qjnn.fake"
        )
        self.assertIsNone(recognition.analyze(self.context(), self.argv()).box)

        recognition = PackageForegroundRecognition(lambda _: "com.tencent.tmgp.qjnn")
        self.assertIsNotNone(recognition.analyze(self.context(), self.argv()).box)

    def test_private_login_requires_known_package(self):
        desktop = PrivateLoginForegroundRecognition(lambda _: "app.lawnchair")
        qq = PrivateLoginForegroundRecognition(lambda _: "com.tencent.mobileqq")
        argv = SimpleNamespace(custom_recognition_param="")
        self.assertIsNone(desktop.analyze(self.context(), argv).box)
        self.assertIsNotNone(qq.analyze(self.context(), argv).box)


class StartupRoutingTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        pipeline_path = ROOT / "assets" / "resource" / "pipeline" / "10_startup.json"
        cls.pipeline = json.loads(pipeline_path.read_text(encoding="utf-8"))

    def test_desktop_falls_through_to_existing_start_app(self):
        entry_next = self.pipeline["QJNN_StartAndEnterHome"]["next"]
        self.assertEqual(
            entry_next[-2:],
            ["QJNN_QjnnForeground", "QJNN_StartAppAndEnterHome"],
        )
        self.assertNotIn("QJNN_PrivateLoginWait", entry_next)
        self.assertEqual(
            self.pipeline["QJNN_StartAppAndEnterHome"]["action"],
            "StartApp",
        )
        self.assertEqual(
            self.pipeline["QJNN_StartAppAndEnterHome"]["next"],
            ["QJNN_WaitForGameState"],
        )

    def test_unknown_frames_do_not_fall_through_to_privacy_wait(self):
        for node_name in ("QJNN_WaitForGameState", "QJNN_StartAppAndEnterHome"):
            self.assertNotIn(
                "QJNN_PrivateLoginWait",
                self.pipeline[node_name]["next"],
                node_name,
            )

    def test_privacy_wait_has_explicit_predecessors(self):
        self.assertEqual(
            self.pipeline["QJNN_LoginScreenGate"]["next"],
            ["QJNN_LoginScreen"],
        )
        self.assertEqual(
            self.pipeline["QJNN_PrivateLoginForeground"]["next"],
            ["QJNN_PrivateLoginWait"],
        )

    def test_desktop_start_app_then_start_button_mock(self):
        end_to_end_path = (
            ROOT / "assets" / "resource" / "pipeline" / "40_start_and_signin.json"
        )
        end_to_end = json.loads(end_to_end_path.read_text(encoding="utf-8"))

        trace = ["QJNN_StartAndSignin"]
        entry_target = next(
            target
            for target in end_to_end["QJNN_StartAndSignin"]["next"]
            if isinstance(target, dict) and target.get("name") == "QJNN_StartAndEnterHome"
        )
        trace.append(entry_target["name"])

        # Desktop: all visual/foreground candidates miss, so the final existing
        # StartApp node is selected. No action is executed by this mock.
        trace.append(self.pipeline["QJNN_StartAndEnterHome"]["next"][-1])
        trace.extend(self.pipeline["QJNN_StartAppAndEnterHome"]["next"])

        # Next frame: the existing OCR/template-backed StartButton node hits.
        # Stop before executing its action.
        wait_candidates = self.pipeline["QJNN_WaitForGameState"]["next"]
        self.assertIn("QJNN_StartButton", wait_candidates)
        trace.append("QJNN_StartButton")

        self.assertEqual(
            trace,
            [
                "QJNN_StartAndSignin",
                "QJNN_StartAndEnterHome",
                "QJNN_StartAppAndEnterHome",
                "QJNN_WaitForGameState",
                "QJNN_StartButton",
            ],
        )
        self.assertNotIn("", trace)
        self.assertNotIn("QJNN_SafeStop", trace)
        self.assertNotIn("QJNN_PrivateLoginWait", trace)

    def test_start_button_returns_to_named_wait(self):
        self.assertEqual(
            self.pipeline["QJNN_StartButton"]["next"],
            ["QJNN_WaitForGameState"],
        )

    def test_home_stable_confirms_any_home_without_waiting_for_signin_text(self):
        gate=self.pipeline['QJNN_HomeScreenTemplateGate']
        stable=self.pipeline['QJNN_HomeStable']
        self.assertEqual(gate['custom_recognition'],'qjnn_home_any_page')
        self.assertEqual(gate['custom_recognition_param'],{'strict':True})
        self.assertEqual(gate['next'],['QJNN_StartupActivityDismiss', 'QJNN_HomeStable'])
        self.assertGreaterEqual(gate['post_delay'],400)
        self.assertEqual(stable['custom_recognition'],'qjnn_home_any_page')
        self.assertEqual(stable['custom_recognition_param'],{'strict':True})
        self.assertEqual(stable['action'],'DoNothing')
        self.assertNotIn('next',stable)
        self.assertNotIn('all_of',stable)

    def test_home_stable_timeout_stops_before_signin(self):
        timeout_node = self.pipeline["QJNN_HomeStableTimeout"]
        self.assertEqual(timeout_node["recognition"], "DirectHit")
        self.assertEqual(timeout_node["action"], "DoNothing")
        self.assertEqual(timeout_node["next"], ["QJNN_SafeStop"])
        self.assertEqual(
            timeout_node["focus"]["Node.Action.Starting"],
            "[Startup] Home base UI detected, but async home controls did not become ready",
        )

        trace = [
            "QJNN_EnterGameScreen",
            "QJNN_HomeScreen",
            "QJNN_HomeStableTimeout",
            "QJNN_SafeStop",
        ]
        self.assertNotIn("QJNN_HomeStable", trace)
        self.assertNotIn("QJNN_Signin", trace)
        self.assertNotIn("QJNN_SigninSkip", trace)

    def test_activity_closes_outside_before_home_navigation(self):
        for entry in ('QJNN_StartAndEnterHome', 'QJNN_WaitForGameState'):
            candidates = self.pipeline[entry]['next']
            self.assertLess(candidates.index('QJNN_StartupActivityDismiss'),
                            candidates.index('QJNN_InGamePage'))
        signin = json.loads((ROOT / 'assets/resource/pipeline/30_signin.json').read_text(encoding='utf-8'))
        candidates = signin['QJNN_Signin']['next']
        self.assertLess(candidates.index('QJNN_SigninActivityDismiss'),
                        candidates.index('QJNN_SigninHomeToP2'))
        for node, target in ((self.pipeline['QJNN_StartupActivityDismiss'], 'QJNN_WaitForGameState'),
                             (signin['QJNN_SigninActivityDismiss'], 'QJNN_Signin')):
            if target == 'QJNN_WaitForGameState':
                self.assertEqual(node['action'], 'Custom')
                self.assertEqual(node['custom_action'], 'qjnn_limited_signin')
                self.assertEqual(node['custom_action_param'], {'enabled': False, 'startup_popup': True})
            else:
                self.assertEqual(node['action'], 'Click')
                self.assertEqual(node['target'], [300, 110, 120, 40])
            self.assertEqual(node['next'], [target])
            self.assertEqual(node['all_of'], ['QJNN_QjnnForeground', 'QJNN_ActivityPopupSurface'])
            self.assertEqual(node['max_hit'], 5)

    def test_static_reference_check_rejects_invalid_targets(self):
        malformed = {
            "Node": {
                "next": ["", None, {}, "MissingNode"],
                "on_success": [],
            }
        }
        errors = []
        check_pipeline_references(
            malformed,
            {"Node"},
            ROOT / "assets" / "resource" / "pipeline" / "mock.json",
            errors,
        )
        self.assertEqual(len(errors), 5)


if __name__ == "__main__":
    unittest.main()
