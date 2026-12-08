"""mod_main 연결 확인: FlaskFarm 대신 최소 가짜 모듈로 import 한다."""
import importlib
import os
import sys
import types

import pytest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


@pytest.fixture
def mod_main(monkeypatch):
    settings = {}

    class FakeModelSetting:
        @staticmethod
        def get(key):
            return settings.get(key)

        @staticmethod
        def set(key, value):
            settings[key] = value

    class FakeBase:
        def __init__(self, P, name=None, first_menu=None, scheduler_desc=None):
            self.P = P
            self.name = name

    logger = types.SimpleNamespace(info=lambda *a, **k: None, warning=lambda *a, **k: None, error=lambda *a, **k: None)
    fake_P = types.SimpleNamespace(ModelSetting=FakeModelSetting, logger=logger, package_name="ff_naverpaper")

    setup_mod = types.ModuleType("ff_naverpaper.setup")
    setup_mod.P = fake_P
    setup_mod.F = types.SimpleNamespace()
    setup_mod.PluginModuleBase = FakeBase
    setup_mod.default_route_socketio_module = lambda *a, **k: None
    setup_mod.__all__ = ["P", "F", "PluginModuleBase", "default_route_socketio_module"]

    flask_mod = types.ModuleType("flask")
    flask_mod.jsonify = lambda x: x
    flask_mod.render_template = lambda *a, **k: ""

    pkg = types.ModuleType("ff_naverpaper")
    pkg.__path__ = [ROOT]
    monkeypatch.setitem(sys.modules, "ff_naverpaper", pkg)
    monkeypatch.setitem(sys.modules, "ff_naverpaper.setup", setup_mod)
    monkeypatch.setitem(sys.modules, "flask", flask_mod)
    sys.modules.pop("ff_naverpaper.mod_main", None)
    sys.modules.pop("ff_naverpaper.source_naverpaper", None)
    module = importlib.import_module("ff_naverpaper.mod_main")
    yield module, settings
    sys.modules.pop("ff_naverpaper.mod_main", None)
    sys.modules.pop("ff_naverpaper.source_naverpaper", None)


def test_stop_command_sets_stop_flag_while_running(mod_main):
    module, _ = mod_main
    m = module.ModuleMain.__new__(module.ModuleMain)
    m.collection_running = True
    np = module._load_source_module()
    np.clear_stop_request()

    ret = m.process_command("run_stop", None, None, None, None)

    assert ret["ret"] == "success"
    assert np.is_stop_requested() is True
    np.clear_stop_request()


def test_stop_command_warns_when_idle(mod_main):
    module, _ = mod_main
    m = module.ModuleMain.__new__(module.ModuleMain)
    m.collection_running = False
    np = module._load_source_module()
    np.clear_stop_request()

    ret = m.process_command("run_stop", None, None, None, None)

    assert ret["ret"] == "warning"
    assert np.is_stop_requested() is False


def test_time_limit_setting_passed_to_run(mod_main, monkeypatch, tmp_path):
    module, settings = mod_main
    settings["max_run_minutes"] = "15"
    m = module.ModuleMain.__new__(module.ModuleMain)
    np = module._load_source_module()
    captured = {}

    monkeypatch.setattr(m, "_accounts", lambda *a, **k: [np.AccountConfig(user_id="u", password="p")], raising=False)
    monkeypatch.setattr(m, "_db_path", lambda: str(tmp_path / "x.db"), raising=False)
    monkeypatch.setattr(m, "_cookie_dir", lambda: str(tmp_path), raising=False)
    monkeypatch.setattr(m, "_ensure_dirs", lambda: None, raising=False)
    monkeypatch.setattr(np, "run_sync", lambda config, log=None: captured.setdefault("config", config))

    m._run_now()

    assert captured["config"].max_run_seconds == 15 * 60


def test_cookie_renew_setting_passed_to_run(mod_main, monkeypatch, tmp_path):
    module, settings = mod_main
    settings["cookie_renew_days"] = "10"
    m = module.ModuleMain.__new__(module.ModuleMain)
    np = module._load_source_module()
    captured = {}
    monkeypatch.setattr(m, "_accounts", lambda *a, **k: [np.AccountConfig(user_id="u", password="p")], raising=False)
    monkeypatch.setattr(m, "_db_path", lambda: str(tmp_path / "x.db"), raising=False)
    monkeypatch.setattr(m, "_cookie_dir", lambda: str(tmp_path), raising=False)
    monkeypatch.setattr(m, "_ensure_dirs", lambda: None, raising=False)
    monkeypatch.setattr(np, "run_sync", lambda config, log=None: captured.setdefault("config", config))

    m._run_now()

    assert captured["config"].cookie_renew_days == 10


def test_result_commands_daily_and_lazy_history(mod_main, monkeypatch, tmp_path):
    """일별 상세와 '전체' 탭은 명령으로 조회된다."""
    module, _ = mod_main
    m = module.ModuleMain.__new__(module.ModuleMain)
    np = module._load_source_module()
    db_path = str(tmp_path / "x.db")
    monkeypatch.setattr(m, "_db_path", lambda: db_path, raising=False)
    monkeypatch.setattr(m, "_profiles", lambda *a, **k: [{"user_id": "a"}], raising=False)
    db = np.Database(db_path)
    db.create_all()
    from datetime import datetime
    with db.get_session() as s:
        h = np.RunHistory(started_at=datetime(2026, 12, 6, 9, 0), status="completed", estimated_points=4)
        s.add(h)
        s.flush()
        s.add(np.RunAccountSummary(run_id=h.id, user_id="a", estimated_points=4))

    day = m.process_command("day_details", "2026-12-06", None, None, None)
    assert day["ret"] == "success" and day["data"]["points"] == 4

    tabs = m.process_command("run_account_tabs", None, None, None, None)
    assert tabs["ret"] == "success"
    assert tabs["data"][0]["user_id"] == "a"


def test_run_installs_missing_playwright_before_collecting(mod_main, monkeypatch, tmp_path):
    """FF 컨테이너가 다시 만들어져 playwright가 지워졌으면 → 실행 전에 스스로 설치하고 이어서 수집한다."""
    module, _ = mod_main
    m = module.ModuleMain.__new__(module.ModuleMain)
    np = module._load_source_module()
    installed = {"playwright": False, "playwright-stealth": True, "chromium": False}
    commands = []

    def fake_installed(key):
        return installed.get(key, True)

    def fake_run(cmd, **kwargs):
        commands.append(cmd)
        if "pip" in cmd:
            installed["playwright"] = True
        if "playwright" in cmd and "install" in cmd and "pip" not in cmd:
            installed["chromium"] = True
        return types.SimpleNamespace(returncode=0, stdout="ok", stderr="")

    monkeypatch.setattr(m, "_is_dependency_installed", fake_installed, raising=False)
    monkeypatch.setattr(module.subprocess, "run", fake_run)
    monkeypatch.setattr(m, "_accounts", lambda *a, **k: [np.AccountConfig(user_id="u", password="p")], raising=False)
    monkeypatch.setattr(m, "_db_path", lambda: str(tmp_path / "x.db"), raising=False)
    monkeypatch.setattr(m, "_cookie_dir", lambda: str(tmp_path), raising=False)
    monkeypatch.setattr(m, "_ensure_dirs", lambda: None, raising=False)
    ran = {}
    monkeypatch.setattr(np, "run_sync", lambda config, log=None: ran.setdefault("ok", installed["playwright"] and installed["chromium"]))

    m._run_now()

    assert any("pip" in c and "playwright>=1.52.0" in c for c in commands)
    assert any(c[-3:] == ["install", "--with-deps", "chromium"] for c in commands)
    assert ran["ok"] is True


def test_run_skips_install_when_everything_present(mod_main, monkeypatch, tmp_path):
    module, _ = mod_main
    m = module.ModuleMain.__new__(module.ModuleMain)
    np = module._load_source_module()
    commands = []
    monkeypatch.setattr(m, "_is_dependency_installed", lambda key: True, raising=False)
    monkeypatch.setattr(module.subprocess, "run", lambda cmd, **k: commands.append(cmd))
    monkeypatch.setattr(m, "_accounts", lambda *a, **k: [np.AccountConfig(user_id="u", password="p")], raising=False)
    monkeypatch.setattr(m, "_db_path", lambda: str(tmp_path / "x.db"), raising=False)
    monkeypatch.setattr(m, "_cookie_dir", lambda: str(tmp_path), raising=False)
    monkeypatch.setattr(m, "_ensure_dirs", lambda: None, raising=False)
    monkeypatch.setattr(np, "run_sync", lambda config, log=None: None)

    m._run_now()

    assert commands == []


def test_install_timeout_does_not_abort_run(mod_main, monkeypatch, tmp_path):
    """NAS 부하로 chromium 설치가 제한 시간을 넘겨도(12-08 실측 36분) 실행은 이어간다."""
    module, _ = mod_main
    m = module.ModuleMain.__new__(module.ModuleMain)
    np = module._load_source_module()

    def fake_run(cmd, **kwargs):
        raise module.subprocess.TimeoutExpired(cmd, kwargs.get("timeout"))

    monkeypatch.setattr(m, "_is_dependency_installed", lambda key: key != "chromium", raising=False)
    monkeypatch.setattr(module.subprocess, "run", fake_run)
    monkeypatch.setattr(m, "_accounts", lambda *a, **k: [np.AccountConfig(user_id="u", password="p")], raising=False)
    monkeypatch.setattr(m, "_db_path", lambda: str(tmp_path / "x.db"), raising=False)
    monkeypatch.setattr(m, "_cookie_dir", lambda: str(tmp_path), raising=False)
    monkeypatch.setattr(m, "_ensure_dirs", lambda: None, raising=False)
    ran = {}
    monkeypatch.setattr(np, "run_sync", lambda config, log=None: ran.setdefault("ok", True))

    m._run_now()

    assert ran == {"ok": True}
