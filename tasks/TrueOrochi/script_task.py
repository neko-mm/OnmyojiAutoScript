# This Python file uses the following encoding: utf-8
# @author runhey
# github https://github.com/runhey
from time import sleep
from datetime import datetime, time, timedelta

from module.logger import logger
from module.exception import TaskEnd, GameStuckError
from module.base.timer import Timer
from tasks.Orochi.page import page_orochi
from tasks.Orochi.script_task import ScriptTask as OrochiScriptTask
from tasks.Orochi.config import Layer
from tasks.GameUi.page import page_main, page_soul_zones, page_shikigami_records
from tasks.TrueOrochi.assets import TrueOrochiAssets


class ScriptTask(OrochiScriptTask, TrueOrochiAssets):

    WEEKLY_MAX_SUCCESS = 2

    def _default_detect_categories(self) -> set[str]:
        categories = super()._default_detect_categories()
        categories.add("orochi")
        return categories

    @staticmethod
    def _week_key(dt: datetime) -> str:
        iso_year, iso_week, _ = dt.isocalendar()
        return f'{iso_year}-W{iso_week:02d}'

    def _now(self) -> datetime:
        return datetime.now()

    def _next_week_start(self, now: datetime) -> datetime:
        """计算下周一的调度时间，避免打满次数后在本周内空转。"""
        days_until_monday = 7 - now.weekday()
        next_monday = now.date() + timedelta(days=days_until_monday)
        scheduler = self.config.true_orochi.scheduler
        run_time = getattr(scheduler, 'server_update', time(hour=9))
        if run_time == time(hour=9):
            run_time = time(hour=0, minute=5, second=0)
        return datetime.combine(next_monday, run_time)

    def _sync_weekly_progress(self, now: datetime | None = None) -> bool:
        """按当前 ISO 周校验并重置真蛇周次数，避免跨周后沿用上周满次记录。"""
        now = now or self._now()
        conf = self.config.true_orochi.true_orochi_config
        current_week = self._week_key(now)
        recorded_week = (getattr(conf, 'current_success_week', '') or '').strip()

        if recorded_week == current_week:
            return False

        if recorded_week:
            if conf.current_success != 0:
                logger.info(
                    f'真蛇已跨周（{recorded_week} → {current_week}），重置本周成功次数：{conf.current_success} → 0'
                )
            conf.current_success = 0
            conf.current_success_week = current_week
            self.config.save()
            return True

        # 兼容旧配置（尚无 current_success_week）：若存在非零次数，无法确认是否属于本周，重置为 0 以免跨周误跳过。
        if conf.current_success > 0:
            logger.info(
                f'旧配置缺少真蛇周记录且次数为 {conf.current_success}，重置为 0 并记入当前周 {current_week}'
            )
            conf.current_success = 0
        conf.current_success_week = current_week
        self.config.save()
        return True

    def run(self):
        self._sync_weekly_progress()
        conf = self.config.true_orochi.true_orochi_config
        if conf.current_success >= self.WEEKLY_MAX_SUCCESS:
            # 本周已打满 2 次，不再进图，直接延后到下周一
            logger.warning(f'本周真蛇已打满 {self.WEEKLY_MAX_SUCCESS} 次，跳过本次执行')
            self.check_times(battle=False)
            raise TaskEnd('TrueOrochi')
        self.goto_page(page_orochi)
        battle = self.check_true_orochi(True)
        if not battle:
            logger.warning('Not find true orochi')
            logger.warning('Try to battle orochi for ten times')
            # 判断是否需要挑战十层触发真蛇
            if not conf.find_true_orochi:
                logger.info('Not find_true_orochi_help')
                self.check_times(False)
                raise TaskEnd('TrueOrochi')
            battle = self.get_true_orochi()
        if not battle:
            # 如果还没有真蛇，那么就退出
            self.check_times(battle)
            raise TaskEnd('TrueOrochi')
        # 如果有真蛇，那么就开始战斗
        self.run_true_orochi_battle()
        self.check_times(True)

        if conf.current_success < self.WEEKLY_MAX_SUCCESS:
            self.goto_page(page_orochi)
            if self.check_true_orochi(True):
                logger.info('Find another true orochi entry, continue')
                self.run_true_orochi_battle()
                self.check_times(True)

        self.goto_page(page_main)
        raise TaskEnd('TrueOrochi')

    def run_true_orochi_battle(self):
        """执行一次真蛇战斗"""
        conf = self.config.true_orochi.true_orochi_config
        logger.hr('True Orochi Battle')
        # 御魂切换方式一
        if self.config.true_orochi.switch_soul.enable:
            self.goto_page(page_shikigami_records)
            self.run_switch_soul(self.config.true_orochi.switch_soul.switch_group_team)
        # 御魂切换方式二
        if self.config.true_orochi.switch_soul.enable_switch_by_name:
            self.goto_page(page_shikigami_records)
            self.run_switch_soul_by_name(self.config.true_orochi.switch_soul.group_name,
                                         self.config.true_orochi.switch_soul.team_name)
        self.goto_page(page_orochi)
        while 1:
            self.screenshot()
            if self.appear(self.I_ST_CREATE_ROOM):
                break
            if self.appear_then_click(self.I_UI_CONFIRM, interval=1):
                continue
            # 每周奖励次数确认弹窗（新版小按钮）
            if self.appear_then_click(self.I_ST_FIRE_CONFIRM, interval=1):
                continue
            if self.appear_then_click(self.I_ST_FIRE, interval=4):
                # 修正已经挑战的次数, 注意这个是战斗开始之前的次数
                current, current_success, total = self.O_TIMES.ocr(self.device.image)
                if current_success < 0 or current_success > 2:
                    continue
                logger.info(f'真蛇进度：当前 {current}，已成功 {current_success}，总计 {total}')
                conf.current_success = current_success
                conf.current_success_week = self._week_key(self._now())
                self.config.save()
                continue
            if self.appear_then_click(self.I_FIND_TS, interval=1):
                continue
        self.ensure_private()
        while 1:
            self.screenshot()
            if self.appear(self.I_ST_FIRE_PREPARE):
                break
            if self.appear_then_click(self.I_FIRE, interval=3, threshold=0.7):
                continue
            if self.appear_then_click(self.I_UI_CONFIRM, interval=1):
                continue
            if self.appear_then_click(self.I_ST_CREATE_ROOM, interval=1):
                continue
        # 战斗准备
        logger.info('Battle prepare')
        self.ui_click(self.I_ST_FIRE_PREPARE, self.I_BUFF)
        while 1:
            self.screenshot()
            if not self.appear(self.I_BUFF):
                break
            if self.appear_then_click(self.I_ST_AUTO_FALSE, interval=1.8):
                continue

            # 下面代码 "点击准备" 会造成，点击了准备打第一层 循环 if not self.appear(self.I_BUFF): 时候跳出while循环，导致真蛇卡在第二层
            # if self.appear_then_click(self.I_PREPARE_HIGHLIGHT, interval=1.8):
            #     continue
        self.device.stuck_record_add('BATTLE_STATUS_S')
        self.device.click_record_clear()
        logger.info("Start battle process")
        check_timer = Timer(280)
        check_timer.start()
        check_count = 0
        while 1:
            self.screenshot()
            if self.appear(self.I_GREED_GHOST):
                sleep(0.7)
                self.screenshot()
                if not self.appear(self.I_GREED_GHOST):
                    continue
                # 左上角的贪吃鬼
                while 1:
                    self.screenshot()
                    if not self.appear(self.I_GREED_GHOST):
                        break
                    if self.appear_then_click(self.I_GREED_GHOST, interval=1):
                        continue
                    if self.appear_then_click(self.I_ST_FRAME, interval=1):
                        continue
                break
            if self.appear_then_click(self.I_ST_FRAME, interval=1):
                continue
            if check_timer.reached():
                if check_count > 3:
                    raise GameStuckError
                check_count += 1
                logger.warning('Battle timeout')
                check_timer.reset()
                self.device.stuck_record_clear()
                self.device.stuck_record_add('BATTLE_STATUS_S')
            sleep(0.5)

        logger.info("Battle process end")

    def get_true_orochi(self) -> bool:
        """获取真蛇(攻打十层10次, 发现真蛇就退出, 会更改limit_count)"""
        self.config.orochi.orochi_config.layer = Layer.TEN
        self.limit_count = 0
        self.limit_time = timedelta(hours=10)
        # 切换十层御魂
        if self.config.true_orochi.switch_soul.enable_switch_layer_soul:
            self.switch_orochi_souls()
            self.goto_page(page_orochi)
        while True:
            self.screenshot()
            if self.check_true_orochi(False):
                logger.info('Find true orochi')
                return True
            if self.limit_count >= 10:
                logger.warning('Not find true orochi')
                break
            self.limit_count += 1
            self.run_alone()
        return False

    def check_true_orochi(self, screenshot=False) -> bool:
        """
        检查是否出现真蛇（要求当前的界面必须是在御魂挑战的界面）
        :return:
        """
        if screenshot:
            self.screenshot()
        return self.appear(self.I_FIND_TS)

    def check_times(self, battle: bool, now: datetime | None = None):
        """
        后续的次数和时间设置。
        保留本周实际成功次数与 ISO 周标识，避免周内被御魂发现真蛇误唤醒多打；
        跨周时由 run() 入口自动清零，满 2 次后直接调度到下周一。
        :param battle: 本次是否成功完成一场真蛇战斗
        :param now: 可选当前时间（便于测试注入）
        :return:
        """
        now = now or self._now()
        conf = self.config.true_orochi.true_orochi_config
        current_week = self._week_key(now)
        conf.current_success_week = current_week

        if battle:
            conf.current_success = min(self.WEEKLY_MAX_SUCCESS, conf.current_success + 1)
            logger.info(f'真蛇本周成功次数更新为 {conf.current_success}/{self.WEEKLY_MAX_SUCCESS}（{current_week}）')

        self.config.save()

        if conf.current_success >= self.WEEKLY_MAX_SUCCESS:
            next_run = self._next_week_start(now)
            logger.info(f'本周真蛇已打满 {self.WEEKLY_MAX_SUCCESS} 次，下次运行安排到下周一：{next_run}')
            self.set_next_run(task='TrueOrochi', server=False, target=next_run)
            return

        if battle:
            next_run = now + self.config.true_orochi.scheduler.success_interval
        else:
            next_run = now + self.config.true_orochi.scheduler.failure_interval
        self.set_next_run(task='TrueOrochi', target=next_run)


if __name__ == '__main__':
    from module.config.config import Config
    from module.device.device import Device

    c = Config('oas1')
    d = Device(c)
    t = ScriptTask(c, d)
    t.screenshot()

    t.run()
