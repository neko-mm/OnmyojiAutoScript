"""协同对弈：cleanup。"""

import time
from module.exception import TaskEnd
from module.logger import logger
from tasks.GameUi.page import page_main, page_town
from tasks.GameUi.draft_duel_navigation import handle_draft_duel_exit


class DraftDuelCleanupMixin:
    def _leave_draft_team(self, reason: str, *, success=True):
        """登记任务结果后离队，并确认已回到公共页面。"""
        logger.info(f'DraftDuel {reason}，离队返回町中或庭院')
        self._publish_draft_abort(reason)
        self._finalize_round_stats(completed=False, reason=reason)
        # 按对弈结果登记收尾，避免界面确认超时后调度器按旧时间立即重开。
        self.set_next_run(task='DraftDuel', finish=success, success=success)
        deadline = time.monotonic() + 30
        while True:
            self.device.stuck_record_clear()
            self.screenshot()
            if page_town.recognizer.evaluate(self):
                destination = '町中'
                break
            if page_main.recognizer.evaluate(self):
                destination = '庭院'
                break
            if time.monotonic() >= deadline:
                message = f'协同对弈{reason}，离队返回町中或庭院未确认'
                logger.warning(message)
                raise TaskEnd(message)
            handle_draft_duel_exit(self)
            time.sleep(0.3)
        self._clear_draft_checkpoint()
        self.config.notifier.push(title='协同对弈', content=f'{reason}，已离队返回{destination}并结束任务。')
        raise TaskEnd(f'协同对弈{reason}，已离队返回{destination}')

    def _finish_member_wait_timeout(self):
        self._finish_wait_timeout('等待开始过长', '600秒内队长未开始')

    def _finish_invite_wait_timeout(self):
        timeout = self.config.draft_duel.invite_config.wait_time_v.total_seconds()
        self._finish_wait_timeout('等待邀请过久', f'{timeout:g}秒内队友未接受邀请')

    def _finish_wait_timeout(self, message: str, detail: str):
        """队长/队员等待超时统一退出大厅，并按任务完成收尾。"""
        logger.warning(f'DraftDuel {message}：{detail}，返回町中并结束任务')
        # 复用已注册的黄色返回按钮路线；结束后停在町中。
        self.goto_page(page_town)
        self._clear_draft_checkpoint()
        self.set_next_run(task='DraftDuel', finish=True, success=True)
        self.config.notifier.push(
            title='协同对弈', content=f'{message}：{detail}，已返回町中并结束任务。',
        )
        raise TaskEnd(message)
