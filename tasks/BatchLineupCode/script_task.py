from time import monotonic, sleep

from module.exception import RequestHumanTakeover, TaskEnd
from module.logger import logger
from tasks.BatchLineupCode.assets import BatchLineupCodeAssets
from tasks.GameUi.game_ui import GameUi
from tasks.GameUi.default_pages import page_lineup_helper


class ScriptTask(GameUi, BatchLineupCodeAssets):
    """批量阵容码任务入口。"""

    def run(self):
        settings = self.config.model.batch_lineup_code.lineup_code_config
        if not settings.text.strip():
            logger.info('阵容码文本为空，跳过任务')
            self.finish_batch()
        codes = settings.codes
        if not codes:
            raise RequestHumanTakeover('阵容码文本中未找到 |TA| 阵容码')
        self.goto_page(page_lineup_helper)
        for index, code in enumerate(codes, 1):
            self.import_code(code)
            logger.info(f'阵容码已保存 {index}/{len(codes)}')
        self.finish_batch()

    def import_code(self, code):
        self.screenshot()
        self.ui_click_until_disappear(self.I_UI_CANCEL, interval=1)
        if not self.ui_click_until_appear_or_timeout(
                self.I_LINEUP_TO_CODE, self.I_CHECK_IMPORT, interval=1, timeout=10):
            raise RequestHumanTakeover('未能打开阵容码导入浮窗')
        if not self.ui_click_until_appear_or_timeout(
                self.I_LINEUP_CODE_CLEAR, self.I_LINEUP_CODE_NONE, interval=1, timeout=10):
            raise RequestHumanTakeover('清除阵容码后未能确认输入区为空')
        deadline = monotonic() + 10
        while monotonic() < deadline:
            self.screenshot()
            if self.appear(self.I_CONFIRM) or self.appear(self.I_CANCEL):
                break
            self.click(self.C_OPEN_LINEUP_CODE, interval=1)
        else:
            raise RequestHumanTakeover('未能打开阵容码输入框')
        self.device.adb.shell(['input', 'keyevent', '123'])
        self.device.adb.shell(['input', 'keyevent'] + ['67'] * 128)
        self.device.adb.send_keys(code)
        deadline = monotonic() + 15
        submitted = False
        while monotonic() < deadline:
            self.screenshot()
            if self.appear(self.I_CONFIRM):
                self.click(self.I_CONFIRM, interval=1)
                continue
            if self.appear(self.I_CANCEL):
                continue
            if self.appear(self.I_CHECK_LINEUP_MOFIFY):
                break
            if self.appear(self.I_CHECK_IMPORT) and not submitted:
                submitted = self.appear_then_click(self.I_COMFIRMED_CODE, interval=1)
            sleep(0.2)
        else:
            raise RequestHumanTakeover(f'阵容码识别失败，请检查导入浮窗：{code}')
        if not self.ui_click_until_appear_or_timeout(
                self.I_SAVE_LINEUP, self.I_CHECK_LINEUP_HELPER, interval=1, timeout=10):
            raise RequestHumanTakeover('保存阵容后未能确认返回阵容助手')

    def finish_batch(self):
        """导入流程全部完成后关闭本任务。"""
        self.config.reload()
        self.config.model.batch_lineup_code.scheduler.enable = False
        self.config.model.batch_lineup_code.lineup_code_config.text = ''
        self.config.save()
        raise TaskEnd('BatchLineupCode')
