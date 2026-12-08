import ast
import importlib.util
import sys
import types
import unittest
from datetime import datetime, time, timedelta
from pathlib import Path
from types import SimpleNamespace


ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))


def _load_true_orochi_script_task():
    """加载 TrueOrochi.script_task.ScriptTask，避免导入真实设备与 OCR 依赖。"""
    source = (ROOT / 'tasks/TrueOrochi/script_task.py').read_text(encoding='utf-8')
    tree = ast.parse(source)
    class_node = next(
        n for n in tree.body if isinstance(n, ast.ClassDef) and n.name == 'ScriptTask'
    )

    class _FakeBase:
        def _default_detect_categories(self):
            return {'global'}

    class _TaskEnd(Exception):
        pass

    class _GameStuckError(Exception):
        pass

    class_node.bases = [ast.Name(id='_FakeBase', ctx=ast.Load())]
    module_ast = ast.Module(body=[class_node], type_ignores=[])
    ast.fix_missing_locations(module_ast)

    logs = []
    fake_logger = SimpleNamespace(
        info=lambda msg: logs.append(('INFO', msg)),
        warning=lambda msg: logs.append(('WARNING', msg)),
        hr=lambda msg: logs.append(('HR', msg)),
    )
    scope = {
        '_FakeBase': _FakeBase,
        'TaskEnd': _TaskEnd,
        'GameStuckError': _GameStuckError,
        'datetime': datetime,
        'time': time,
        'timedelta': timedelta,
        'logger': fake_logger,
        'page_orochi': 'page_orochi',
        'page_main': 'page_main',
        'page_shikigami_records': 'page_shikigami_records',
    }
    exec(compile(module_ast, str(ROOT / 'tasks/TrueOrochi/script_task.py'), 'exec'), scope)
    return scope['ScriptTask'], _TaskEnd, logs


ScriptTask, FakeTaskEnd, LOGS = _load_true_orochi_script_task()


def _make_task(
    now: datetime,
    *,
    current_success: int = 0,
    current_success_week: str = '',
    find_true_orochi: bool = False,
    server_update: time = time(hour=9, minute=0, second=0),
    success_interval: timedelta = timedelta(days=3),
    failure_interval: timedelta = timedelta(days=1),
):
    task = ScriptTask()
    conf = SimpleNamespace(
        find_true_orochi=find_true_orochi,
        current_success=current_success,
        current_success_week=current_success_week,
    )
    scheduler = SimpleNamespace(
        success_interval=success_interval,
        failure_interval=failure_interval,
        server_update=server_update,
    )
    saved = []
    scheduled = []
    visited = []
    battles = []

    task.config = SimpleNamespace(
        true_orochi=SimpleNamespace(
            true_orochi_config=conf,
            scheduler=scheduler,
        ),
        save=lambda: saved.append((conf.current_success, conf.current_success_week)),
    )
    task._now = lambda: now
    task.set_next_run = lambda **kwargs: scheduled.append(kwargs)
    task.goto_page = lambda page: visited.append(page)
    task.check_true_orochi = lambda screenshot=False: False
    task.run_true_orochi_battle = lambda: battles.append(True)
    return task, conf, saved, scheduled, visited, battles


class TrueOrochiWeeklyResetTest(unittest.TestCase):
    def setUp(self):
        LOGS.clear()

    def test_config_hides_weekly_fields_and_loads_legacy_json(self):
        from tasks.TrueOrochi.config import TrueOrochiConfig

        legacy = TrueOrochiConfig.model_validate({'find_true_orochi': True, 'current_success': 2})
        self.assertEqual(legacy.current_success, 2)
        self.assertEqual(legacy.current_success_week, '')

        hidden = legacy.model_dump(context={'hide': True})
        self.assertEqual(hidden['current_success'], 0xABCDEF)
        self.assertEqual(hidden['current_success_week'], 0xABCDEF)

        persisted = legacy.model_dump()
        self.assertEqual(persisted['current_success'], 2)
        self.assertEqual(persisted['current_success_week'], '')

    def test_cross_week_monday_resets_full_counter_instead_of_skipping(self):
        # 上周（2026-W49）已打满 2 次，本周一（2026-12-07，2026-W50）启动必须清零并进入检查
        monday = datetime(2026, 12, 7, 12, 58, 57)
        task, conf, saved, scheduled, visited, _ = _make_task(
            monday,
            current_success=2,
            current_success_week='2026-W49',
            find_true_orochi=False,
        )
        with self.assertRaises(FakeTaskEnd):
            task.run()

        self.assertEqual(conf.current_success, 0)
        self.assertEqual(conf.current_success_week, '2026-W50')
        self.assertIn('page_orochi', visited)
        self.assertEqual(len(scheduled), 1)
        self.assertEqual(scheduled[0]['target'], monday + timedelta(days=1))

    def test_legacy_config_without_week_resets_stale_full_counter(self):
        # 老配置文件升级后首次运行（缺少 current_success_week 且遗留 current_success=2）应自动恢复
        monday = datetime(2026, 12, 7, 12, 58, 57)
        task, conf, _, _, visited, _ = _make_task(
            monday,
            current_success=2,
            current_success_week='',
            find_true_orochi=False,
        )
        with self.assertRaises(FakeTaskEnd):
            task.run()

        self.assertEqual(conf.current_success, 0)
        self.assertEqual(conf.current_success_week, '2026-W50')
        self.assertIn('page_orochi', visited)

    def test_same_week_full_skips_and_schedules_next_monday(self):
        # 本周（2026-W50）已打满 2 次，周三再次被御魂唤醒时应跳过并延后到下周一，且保留满次标记
        wednesday = datetime(2026, 12, 9, 18, 30, 0)
        task, conf, _, scheduled, visited, battles = _make_task(
            wednesday,
            current_success=2,
            current_success_week='2026-W50',
        )
        with self.assertRaises(FakeTaskEnd):
            task.run()

        self.assertEqual(visited, [])
        self.assertEqual(battles, [])
        self.assertEqual(conf.current_success, 2)
        self.assertEqual(conf.current_success_week, '2026-W50')
        self.assertEqual(len(scheduled), 1)
        self.assertEqual(scheduled[0]['task'], 'TrueOrochi')
        self.assertFalse(scheduled[0]['server'])
        self.assertEqual(scheduled[0]['target'], datetime(2026, 12, 14, 0, 5, 0))

    def test_first_win_uses_success_interval_and_second_win_schedules_next_monday(self):
        # 周一连打两轮真蛇：第一轮后计数=1 按 3 天间隔；第二轮后计数=2 保留本周标识并排到下周一
        monday = datetime(2026, 12, 7, 13, 0, 0)
        task, conf, _, scheduled, visited, battles = _make_task(
            monday,
            current_success=0,
            current_success_week='2026-W50',
        )
        task.check_true_orochi = lambda screenshot=False: True

        with self.assertRaises(FakeTaskEnd):
            task.run()

        self.assertEqual(len(battles), 2)
        self.assertEqual(conf.current_success, 2)
        self.assertEqual(conf.current_success_week, '2026-W50')
        self.assertEqual(len(scheduled), 2)
        self.assertEqual(scheduled[0]['target'], monday + timedelta(days=3))
        self.assertFalse(scheduled[1]['server'])
        self.assertEqual(scheduled[1]['target'], datetime(2026, 12, 14, 0, 5, 0))
        self.assertEqual(visited[-1], 'page_main')

    def test_custom_server_update_time_preserved_on_next_monday(self):
        thursday = datetime(2026, 12, 10, 15, 0, 0)
        task, conf, _, scheduled, _, _ = _make_task(
            thursday,
            current_success=1,
            current_success_week='2026-W50',
            server_update=time(hour=7, minute=30, second=0),
        )
        task.check_times(battle=True, now=thursday)

        self.assertEqual(conf.current_success, 2)
        self.assertEqual(scheduled[0]['server'], False)
        self.assertEqual(scheduled[0]['target'], datetime(2026, 12, 14, 7, 30, 0))

    def test_year_boundary_iso_week_change_resets_counter(self):
        # 跨年周切换：2026-W53 → 2027-W01
        new_year_monday = datetime(2027, 1, 4, 9, 0, 0)
        task, conf, _, _, visited, _ = _make_task(
            new_year_monday,
            current_success=2,
            current_success_week='2026-W53',
            find_true_orochi=False,
        )
        with self.assertRaises(FakeTaskEnd):
            task.run()

        self.assertEqual(conf.current_success, 0)
        self.assertEqual(conf.current_success_week, '2027-W01')
        self.assertIn('page_orochi', visited)


if __name__ == '__main__':
    unittest.main()
