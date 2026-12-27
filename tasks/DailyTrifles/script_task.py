# This Python file uses the following encoding: utf-8
# @author runhey
# github https://github.com/runhey
import copy
from time import sleep

import difflib
from datetime import time, datetime, timedelta
from module.atom.image import RuleImage
from ppocronnx.predict_system import BoxedResult

from tasks.Component.config_base import Time
from tasks.DailyTrifles.page import page_store_gift_room, page_friends_luck, page_guild_wish

from tasks.GameUi.game_ui import GameUi
from tasks.GameUi.page import page_main, page_summon, page_guild, page_mall, page_friends, page_courtyard_affairs
from tasks.DailyTrifles.config import DailyTriflesConfig, COURTYARD_SOUL_PRIORITY
from tasks.DailyTrifles.assets import DailyTriflesAssets
from tasks.Component.Summon.summon import Summon

from module.logger import logger
from module.exception import TaskEnd, GamePageUnknownError
from module.base.timer import Timer
from tasks.DailyTrifles.config import SummonType
import re
from typing import Any, Optional, List, Callable


class ScriptTask(GameUi, Summon, DailyTriflesAssets):

    def run(self):
        con = self.config.daily_trifles.trifles_config
        # 每日召唤
        if con.one_summon:
            self.run_one_summon()
        if con.courtyard_affairs:
            self.run_courtyard_affairs()
        if con.pickup_email:
            self.run_pickup_email()
        if self.config.daily_trifles.guild_donate.enable:
            self.run_guild_donate()
        # 吉闻
        if con.luck_msg:
            self.run_luck_msg()
        # 商店签到 or 购买寿司
        if con.store_sign or con.buy_sushi_count > 0:
            self.run_store()
        self.config.save()
        self.plan_next_dt()
        raise TaskEnd('DailyTrifles')

    def run_one_summon(self):
        logger.hr('每日一抽', 2)
        if self.config.daily_trifles.today_is_done('summon'):
            logger.info('每日一抽今日已完成，跳过')
            return
        self.goto_page(page_summon)
        config = self.config.daily_trifles.trifles_config
        if config.summon_type == SummonType.default:
            self.summon_one(draw_mystery_pattern=config.draw_mystery_pattern)
            self.check_time()
        elif config.summon_type == SummonType.recall:
            self.summon_recall()
        self.back_summon_main()
        self.config.daily_trifles.done_record.summon_dt = datetime.now()

    def check_time(self):
        config = self.config.daily_trifles.trifles_config
        now = datetime.now()
        next_run = now + self.config.daily_trifles.scheduler.success_interval
        # 检查是否跨月（next_run的月份与当前月份不同）
        if next_run.month != now.month:
            # 跨月重置神秘图案触发状态
            if not config.draw_mystery_pattern:
                config.draw_mystery_pattern = True
                logger.info(
                    f"reset draw_mystery_pattern to True, next_run: {next_run}")
        else:
            # 如果还是在同一月份，则没必要再绘制神秘图案
            config.draw_mystery_pattern = False
        self.config.save()

    def summon_recall(self):
        """
        确保在召唤界面,每日召唤一次
        召唤结束后回到 召唤主界面
        :return:
        """
        list = [self.O_SELECT_SM2, self.O_SELECT_SM3, self.O_SELECT_SM4]
        count = 0
        while True:
            count += 1

            for i in range(len(list)):
                sleep(1)
                self.goto_page(page_summon)
                self.appear_then_click(self.I_UI_BACK_RED, interval=1)
                x, y = list[i].coord()
                self.device.click(x, y)
                sleep(1)
                self.screenshot()
                if self.appear(self.I_RECALL_TICKET):
                    break
                logger.info("选择预设召唤分组")

            self.screenshot()
            if self.appear(self.I_RECALL_TICKET):
                break
            if count >= 3:
                self.config.notifier.push(title='今忆召唤抽卡失败', content='每日任务,今忆召唤抽卡失败!!!')
                return

        logger.info('开始每日召唤')
        self.wait_until_appear(self.I_RECALL_TICKET)
        while True:
            ticket_info = self.O_RECALL_TICKET_AREA.ocr(self.device.image)
            # 处理 None 和空字符串
            if ticket_info is None or ticket_info == '':
                ticket_info = 0
            else:
                # 使用正则表达式提取字符串中的数字
                match = re.search(r'\d+', ticket_info)
                if match:
                    ticket_info = int(match.group())
                else:
                    logger.warning(f'召唤券数量识别结果无效：{ticket_info}')
                    ticket_info = 0  # 将无效值设置为默认值 0
            if ticket_info <= 0:
                logger.warning('没有可用的召唤券')
                return
            # 某些情况下滑动异常
            self.S_RANDOM_SWIPE_1.name = 'S_RANDOM_SWIPE'
            self.S_RANDOM_SWIPE_2.name = 'S_RANDOM_SWIPE'
            self.S_RANDOM_SWIPE_3.name = 'S_RANDOM_SWIPE'
            self.S_RANDOM_SWIPE_4.name = 'S_RANDOM_SWIPE'
            while 1:
                self.screenshot()
                if self.appear(self.I_RECALL_ONE_TICKET):
                    break
                if self.appear_then_click(self.I_RECALL_TICKET, interval=1):
                    continue

            # 画一张票
            sleep(1)
            while 1:
                self.screenshot()
                if self.appear(self.I_RECALL_SM_CONFIRM, interval=0.6):
                    self.ui_click_until_disappear(self.I_RECALL_SM_CONFIRM)
                    break
                if self.appear(self.I_SM_CONFIRM_2, interval=0.6):
                    self.ui_click_until_disappear(self.I_SM_CONFIRM_2)
                    break
                if self.appear(self.I_RECALL_ONE_TICKET, interval=1):
                    # 某些时候会点击到 “语言召唤”
                    if self.appear_then_click(self.I_UI_CANCEL, interval=0.8):
                        continue
                    self.summon()
                    continue
            logger.info('每日召唤完成')

    def run_guild_donate(self):
        logger.hr('寮祈愿捐赠', 2)
        if self.config.daily_trifles.today_is_done('guild_donate'):
            logger.info('寮祈愿捐赠今日已完成，跳过')
            return
        self.goto_page(page_guild_wish)
        timeout_timer = Timer(2).start()
        while not timeout_timer.reached():
            self.screenshot()
            if self.appear(self.I_DT_GW_THANKS):
                self.ui_click(self.I_DT_GW_THANKS, self.I_DT_GW_THANKED, interval=0.8)
                timeout_timer.reset()
                continue
        self.appear_then_click(self.I_UI_BACK_RED)
        donate_datas: list = [
            (self.config.daily_trifles.guild_donate.guild_member_list_v,
             lambda : self.switch_select(self.I_DT_GW_GUILD_MEMBER_SELECTED, self.I_DT_GW_FRIEND_SELECTED, self.I_DT_GW_SELECT_GUILD_MEMBER),
             self.config.daily_trifles.guild_donate.name_check),
            (self.config.daily_trifles.guild_donate.friend_list_v,
             lambda : self.switch_select(self.I_DT_GW_FRIEND_SELECTED, self.I_DT_GW_GUILD_MEMBER_SELECTED, self.I_DT_GW_SELECT_FRIEND),
             self.config.daily_trifles.guild_donate.name_check)
        ]
        all_done = True
        for name_list, switch_func, name_check in donate_datas:
            # 分别执行两个名单，前一个名单失败也不能跳过后一个名单。
            donate_ret = self.donate(name_list, switch_func, name_check)
            all_done = all_done and donate_ret
        if self.config.daily_trifles.guild_donate.auto_get_rewards:
            self.guild_donate_get_reward()
        self.config.daily_trifles.done_record.guild_donate_finish = all_done
        self.goto_page(page_main)

    def guild_donate_get_reward(self):
        """领取捐赠碎片的奖励"""
        timeout_timer = Timer(3).start()
        has_reward = False
        while not timeout_timer.reached():
            self.screenshot()
            if self.appear(self.I_UI_BACK_RED, interval=0.6):
                break
            if self.appear(self.I_DT_GW_DONATE_RECORD_RED):
                self.ui_click(self.I_DT_GW_DONATE_RECORD, self.I_UI_BACK_RED, interval=1.2)
                has_reward = True
                continue
        if not has_reward:
            logger.info('当前没有可领取的奖励，结束捐赠')
            return
        timeout_timer.reset()
        while not timeout_timer.reached():
            self.screenshot()
            self.ui_reward_appear_click()
            if self.appear_then_click(self.I_UI_CONFIRM, interval=0.6):
                continue
            if self.appear_then_click(self.I_DT_GW_DONATE_RECORD_THANKS, interval=1.5):  # 受赠界面的一键感谢
                timeout_timer.reset()
                continue
            if self.appear(self.I_DT_GW_DONATE_RED, interval=2.5):  # 赠予界面的一键领取
                self.ui_click(self.I_DT_GW_GIVE, self.I_DT_GW_ONE_COLLECT)
                self.appear_then_click(self.I_DT_GW_ONE_COLLECT, interval=0.6)
                timeout_timer.reset()
                continue
        self.ui_click_until_disappear(self.I_UI_BACK_RED)

    def donate(self, name_list: List[str], switch_func: Callable, name_check: bool) -> bool:
        """执行碎片捐赠流程

        :param name_list: 待捐赠碎皮的名称列表
        :param switch_func: 切换好友/阴阳寮/...的方法
        :param name_check: 是否使用ocr检查用户名
        :return: 是否全部捐赠成功 (出现检索名称后为空或者碎皮不足都是False, 仅全部捐成功才是True)
        """
        all_done = True
        for name in name_list:
            switch_func()
            self.swipe(self.S_DT_GW_OPEN_SEARCH, interval=1.2)  # 向下滑动拉出搜索框
            # 从按照交换搜索切换到按名称搜索
            self.switch_select(self.I_DT_GW_SEARCH_BY_NAME, self.I_DT_GW_SEARCH_BY_SWAP, self.I_DT_GW_SELECT_BY_NAME)
            self.appear_then_click(self.I_DT_GW_CLEAR_SEARCH)  # 清除搜索框内容
            self.ui_click(self.C_DT_GW_INPUT_SEARCH, self.I_DT_GW_CONFIRM, interval=1.5)  # 点击搜索框
            self.click(self.C_DT_GW_CLICK_INPUT)  # 点击名称输入框
            # uiautomator2 通过 FastInputIME 传输 UTF-8 文本，并在必要时回退到 set_text
            logger.info(f'Inputting name using uiautomator2: {name}, waiting start and send')
            self.device.u2.send_keys(name, clear=True)
            self.ui_click_until_disappear(self.I_DT_GW_CONFIRM, interval=1.5)  # 点击确定
            donate_btn = self.I_DT_GW_DONATE
            if name_check:  # 若有多个相同前缀名称, 则需要取出一样的或最相近的名称
                name_roi = self.find_target_name(name)
                if name_roi is None:
                    logger.warning(f'未找到 {name} 的祈愿，跳过')
                    all_done = False
                    continue
                # 设置赠与按钮back与对应name同一行
                donate_btn.roi_back = [name_roi[0]-5, name_roi[1] - 15, 850, 90]  # 设置赠与按钮back区域和对应name同一行
            self.I_DT_GW_FULL.roi_back = donate_btn.roi_back  # 设置已捐满标志back区域和赠与按钮同一行
            self.I_DT_GW_INSUFFICIENT.roi_back = donate_btn.roi_back  # 设置碎片不足标志back区域和赠与按钮同一行
            donate_ret = self.process_donate(donate_btn, name)
            all_done = all_done and donate_ret  # 有一次没成功则all_done永远False
        return all_done

    def process_donate(self, donate_btn: RuleImage, name: str) -> bool:
        """捐赠式神碎片
        TODO: 游戏有bug,搜索结束之后会突然神经展开全部寮友/好友,会有一瞬间识别到了好友,点击捐赠结果实际捐错人了

        :param name: 被捐方名称
        :param donate_btn: 赠与按钮
        :return: 捐赠是否成功(点击了捐赠/确定/识别到已满都认为成功)
        """
        timeout_timer = Timer(3).start()
        donated = False  # 判断是否已执行捐赠
        while not timeout_timer.reached():
            self.screenshot()
            if self.appear(self.I_DT_GW_SEARCH_EMPTY):
                logger.warning('未找到可捐赠的祈愿，跳过')
                if self.config.daily_trifles.guild_donate.notify_enable:
                    self.config.notifier.push(title='好友搜索失败', content=f'{name} 搜索失败, 没有搜索到对应用户, 无法捐赠')
                return False
            if not donated and self.appear_then_click(donate_btn, interval=2.5):
                timeout_timer.reset()
                # 点击后，等待所有弹窗消失（确认、奖励），然后重新定位
                post_click_timeout = Timer(3).start()
                while not post_click_timeout.reached():
                    self.screenshot()
                    # 处理确认弹窗
                    if self.appear(self.I_UI_CONFIRM, interval=0.6):
                        self.ui_get_reward(self.I_UI_CONFIRM, click_interval=1.5)
                        donated = True
                    # 如果没有弹窗了，退出子循环
                    if not self.appear(self.I_UI_REWARD) and not self.appear(self.I_UI_REWARD):
                        break
                if donated:
                    # 处理了弹窗，视为捐赠成功
                    logger.info(f'已向 {name} 捐赠碎片')
                    return True
                else:
                    # 子循环结束后，重新定位目标行（因为如果被搜索到的玩家有多个，被赠与方被赠送满了就会下沉到最后位置）
                    new_roi = self.find_target_name(name)
                    if new_roi is None:
                        logger.warning(f'{name} 的祈愿已消失，跳过')
                        return False
                    # 更新三个按钮的 ROI
                    new_roi_back = [new_roi[0] - 5, new_roi[1] - 15, 850, 90]
                    donate_btn.roi_back = new_roi_back
                    self.I_DT_GW_FULL.roi_back = new_roi_back
                    self.I_DT_GW_INSUFFICIENT.roi_back = new_roi_back
                    logger.info(f"Updated ROI after donation attempt: {new_roi_back}")
                    continue

            if self.appear(self.I_DT_GW_INSUFFICIENT, interval=0.6):
                logger.warning('碎片不足，跳过捐赠')
                if self.config.daily_trifles.guild_donate.notify_enable:
                    self.config.notifier.push(title='捐赠碎片不足', content=f'捐给{name}的碎片不足, 请上线查看')
                return False
            if self.appear(self.I_DT_GW_FULL, interval=0.6):
                logger.info('碎片捐赠完成')
                donated = True
        return donated

    def find_target_name(self, name) -> List[int]:
        """寻找目标名称
        :param name: 名称
        :return: [x, y, w, h]
        """
        timeout_timer = Timer(3).start()
        name_roi: List[int] = None
        # TODO: 这里只找了第一页, 若相似名称过多后续需要添加翻页继续找功能
        while not timeout_timer.reached():
            self.screenshot()
            if self.appear(self.I_DT_GW_SEARCH_EMPTY):  # 空的直接退出
                if self.config.daily_trifles.guild_donate.notify_enable:
                    self.config.notifier.push(title='好友搜索失败', content=f'没有搜索到对应用户 {name}, 无法捐赠')
                return None
            text_results = self.O_DT_GW_NAME.detect_and_ocr(self.device.image)
            mx_similarity = 0.5
            for result in text_results:
                if result.ocr_text == name:
                    return self.extract_roi(result)  # 名称一模一样则直接返回
                similarity = difflib.SequenceMatcher(None, result.ocr_text, name).ratio()
                if similarity > mx_similarity:
                    mx_similarity = similarity
                    name_roi = self.extract_roi(result)
            if name_roi is None:
                continue
            return name_roi  # 找到了直接退出
        return name_roi

    def extract_roi(self, result: BoxedResult) -> list[int]:
        """从ocr结果提取对应的roi坐标"""
        x = self.O_DT_GW_NAME.roi[0] + result.box[0, 0]
        y = self.O_DT_GW_NAME.roi[1] + result.box[0, 1]
        w, h = result.box[1, 0] - result.box[0, 0], result.box[2, 1] - result.box[0, 1]
        return [x, y, w, h]

    def switch_select(self, target: RuleImage, other: RuleImage, select: RuleImage):
        """切换选中的元素"""
        while True:
            self.screenshot()
            if self.appear(target):
                break
            if self.appear_then_click(select, interval=0.6):
                continue
            if self.appear_then_click(other, interval=1.8):
                continue

    def run_luck_msg(self):
        logger.hr('运势签', 2)
        if self.config.daily_trifles.today_is_done('luck_msg'):
            logger.info('运势签今日已完成，跳过')
            return
        self.goto_page(page_friends_luck)
        logger.info('开始领取运势签')
        check_timer = Timer(2)
        check_timer.start()
        while 1:
            self.screenshot()

            if self.appear_then_click(self.I_CLICK_BLESS, interval=1):
                continue
            if self.appear_then_click(self.I_ONE_CLICK_BLESS, interval=1):
                continue
            if self.ui_reward_appear_click():
                logger.info('已领取运势签奖励')
                break
            if check_timer.reached():
                logger.warning('没有可领取的运势签')
                break

        self.goto_page(page_main)
        self.config.daily_trifles.done_record.luck_msg_dt = datetime.now()

    def run_store(self):
        if self.check_store_all_done():
            logger.info('商店签到与购买体力无需执行，跳过商店')
            return
        self.goto_page(page_mall, confirm_wait=3)
        if self.config.daily_trifles.trifles_config.store_sign:
            self.run_store_sign()
        if self.config.daily_trifles.trifles_config.buy_sushi_count > 0:
            self.run_buy_sushi()
        self.goto_page(page_main)

    def run_store_sign(self):
        logger.hr('商店签到', 2)
        if self.config.daily_trifles.today_is_done('store_sign'):
            logger.info('商店签到今日已完成，跳过')
            return
        self.config.daily_trifles.done_record.store_sign_dt = datetime.now()
        self.goto_page(page_store_gift_room)
        self.screenshot()
        self.appear_then_click(self.I_GIFT_RECOMMEND, interval=1)
        logger.info('进入商店签到')
        sleep(1)  # 等个动画
        self.screenshot()
        if not self.appear(self.I_GIFT_SIGN):
            logger.warning('未找到商店签到奖励')
            return

        if self.ui_get_reward(self.I_GIFT_SIGN, click_interval=2.5):
            logger.info('已领取商店签到奖励')

    def run_buy_sushi(self):
        logger.hr('商店购买体力', 2)
        if self.config.daily_trifles.today_is_done('sushi'):
            logger.info('商店购买体力今日已完成，跳过')
            return
        # 进入Special
        while 1:
            from tasks.RichMan.assets import RichManAssets
            self.screenshot()
            if self.appear(RichManAssets.I_SIDE_CHECK_SPECIAL) and self.appear(self.I_SPECIAL_SUSHI):
                break
            if self.appear_then_click(RichManAssets.I_MALL_SUNDRY, interval=1):
                continue

        def detect_buy_count(base_element) -> (int, int):
            # 返回count,price
            MAX_PRICE = 9999
            MAX_COUNT = 9999
            roi = copy.deepcopy(base_element.roi_front)
            roi[0] = roi[0] + roi[2]
            roi[1] = roi[1] + roi[3] - 45
            roi[2] = 75
            roi[3] = 45
            self.O_STORE_SUSHI_PRICE.roi = roi
            _price = self.O_STORE_SUSHI_PRICE.detect_text(self.device.image)
            # 保守策略，避免OCR错误购买
            try:
                _price = int(_price)
            except Exception as e:
                _price = MAX_PRICE

            if _price < 60:
                return 0, MAX_PRICE
            _count = (_price - 60) / 20
            return _count, _price

        roi = None
        # 购买体力
        while 1:
            self.screenshot()
            # count, price = detect_buy_count(roi)
            # if count >= self.config.model.daily_trifles.trifles_config.buy_sushi_count:
            #     break
            logger.info(f"计划购买体力 {self.config.daily_trifles.trifles_config.buy_sushi_count} 次")
            if self.appear(self.I_STORE_COST_TYPE_JADE):
                count, price = detect_buy_count(self.I_STORE_COST_TYPE_JADE)
                if count >= self.config.daily_trifles.trifles_config.buy_sushi_count:
                    break
                if self.ui_get_reward(self.I_STORE_COST_TYPE_JADE, click_interval=2.5):
                    logger.info(f"使用 {price} 勾玉购买体力")
                    continue

            if self.appear(self.I_SPECIAL_SUSHI):
                # 此处确定当前购买体力所需勾玉数量的位置,用于后续识别
                count, price = detect_buy_count(self.I_SPECIAL_SUSHI)
                if count >= self.config.daily_trifles.trifles_config.buy_sushi_count:
                    logger.info(f"已购买体力 {count} 次，结束购买")
                    break
                self.ui_click(self.I_SPECIAL_SUSHI, stop=self.I_STORE_COST_TYPE_JADE, interval=2)
                continue
        self.config.daily_trifles.done_record.sushi_dt = datetime.now()

    def _one_complete_enabled(self) -> bool:
        """一键完成按钮可点击时为亮橙色（均值约 166），事务全部完成后变暗（均值约 83）"""
        return float(self.I_ONE_COMPLETE.corp(self.device.image).mean()) > 125

    def _background_brightness(self):
        return float(self.device.image[0:70, 0:400].mean())

    def _background_is_clear(self, reference):
        # 弹窗遮罩下仍可能认出背景按钮，不能仅凭按钮存在判断已回到原页面。
        return reference > 0 and self._background_brightness() >= reference * 0.9

    def _handle_courtyard_soul_choice(self):
        if not self.appear(self.I_COURTYARD_SOUL_TITLE):
            return False
        buttons = (self.I_COURTYARD_SOUL_SELECT_1, self.I_COURTYARD_SOUL_SELECT_2,
                   self.I_COURTYARD_SOUL_SELECT_3)
        if not all(self.appear(button) for button in buttons):
            return True
        rules = (self.O_COURTYARD_SOUL_1, self.O_COURTYARD_SOUL_2, self.O_COURTYARD_SOUL_3)
        names = [''.join((rule.ocr(self.device.image) or '').split()).strip('·。．、，,：:；;')
                 for rule in rules]
        if not all(names):
            return True
        ranks = {name: index for index, name in enumerate(COURTYARD_SOUL_PRIORITY)}
        chosen = min(range(3), key=lambda index: ranks.get(names[index], len(ranks)))
        targets = (self.C_COURTYARD_SOUL_1, self.C_COURTYARD_SOUL_2, self.C_COURTYARD_SOUL_3)
        if self.click(targets[chosen], interval=1.5):
            self._courtyard_soul_pending = True
            reason = '按偏好选择' if names[chosen] in ranks else '均不在偏好名单中，选择最左侧'
            logger.info(f'六星御魂候选：{"、".join(names)}；{reason}：{names[chosen]}')
        return True

    def _handle_daily_sign_popup(self):
        if self.appear(self.I_DAILY_SIGN_MILESTONE_CONTINUE):
            if self.appear_then_click(self.I_DAILY_SIGN_MILESTONE_CONTINUE, action=self.C_DAILY_SIGN_CLOSE, interval=1.5):
                logger.info('每日一签：点击关闭累积签到里程碑奖励弹窗')
            return True
        if self.appear(self.I_DAILY_SIGN_RESULT):
            if self.appear(self.I_DAILY_SIGN_RESULT_CLOSE):
                if self.click(self.I_DAILY_SIGN_RESULT_CLOSE, interval=1.5):
                    logger.info('每日一签：点击关闭按钮')
            elif self.appear_then_click(self.I_DAILY_SIGN_RESULT, action=self.C_DAILY_SIGN_CLOSE, interval=1.5):
                logger.info('每日一签：点击空白处关闭签文结果')
            return True
        if self.appear(self.I_DAILY_SIGN_DRAW):
            if self.appear_then_click(self.I_DAILY_SIGN_DRAW, action=self.C_DAILY_SIGN_DRAW, interval=1.5):
                logger.info('每日一签：点击签筒抽签')
            return True
        return False

    def _handle_courtyard_wanhua_popup(self):
        if not self.appear(self.I_COURTYARD_WANHUA_TITLE):
            return False
        if not self.appear(self.I_COURTYARD_WANHUA_CHECKED):
            # 蓝勾暂时没识别到不等于未勾选，只有明确识别出空圆圈才点。
            if self.appear_then_click(self.I_COURTYARD_WANHUA_UNCHECKED, interval=2):
                logger.info('庭院事务：点击开启自动拆万华牌，等待确认勾选')
            return True
        if self.appear_then_click(self.I_COURTYARD_WANHUA_CLOSE, interval=1.5):
            logger.info('庭院事务：自动拆万华牌已开启，点击关闭奖励弹窗')
        # 标题出现时即拦截下层操作，等关闭按钮显示或弹窗消失。
        return True

    def _handle_courtyard_wanhua_open(self):
        if not self.appear(self.I_COURTYARD_WANHUA_OPEN_TITLE):
            return False
        if self.appear_then_click(self.I_COURTYARD_WANHUA_SKIP, interval=2):
            logger.info('庭院事务：点击「跳过」拆开万华牌，等待开牌结果')
        return True

    def _complete_courtyard_affairs(self):
        reference = self._background_brightness()
        timeout = Timer(30).start()
        clear_frames = 0
        courtyard_reward_seen = False
        self._courtyard_soul_pending = False
        while not timeout.reached():
            self.screenshot()
            if self._handle_courtyard_wanhua_open():
                clear_frames = 0
                continue
            if self._handle_courtyard_wanhua_popup():
                courtyard_reward_seen = True
                clear_frames = 0
                continue
            if self._handle_courtyard_soul_choice():
                clear_frames = 0
                continue
            if self._handle_daily_sign_popup():
                clear_frames = 0
                continue
            receipt = next((marker for marker in (self.I_COURTYARD_CLAIM_SUCCESS_CLEAR,
                                                  self.I_COURTYARD_CLAIM_SUCCESS)
                            if self.appear(marker)), None)
            if receipt is not None:
                courtyard_reward_seen = True
                clear_frames = 0
                if self.appear_then_click(receipt, action=self.C_COURTYARD_CLAIM_CLOSE, interval=1.5):
                    logger.info('庭院事务：关闭领取成功页面')
                continue
            if self.ui_reward_appear_click():
                clear_frames = 0
                continue
            if self.appear_then_click(self.I_UI_CONFIRM, interval=1) or \
                    self.appear_then_click(self.I_UI_CONFIRM_SAMLL, interval=1):
                self._courtyard_soul_pending = False
                clear_frames = 0
                logger.info('庭院事务：点击确认弹窗')
                continue
            if not self._background_is_clear(reference):
                clear_frames = 0
                continue
            if courtyard_reward_seen and self.get_current_page() == page_main:
                clear_frames += 1
                if clear_frames >= 2:
                    logger.info('庭院事务领奖成功，确认返回庭院')
                    return
                continue
            if not self.appear(self.I_ONE_COMPLETE):
                clear_frames = 0
                continue
            if not self._one_complete_enabled():
                clear_frames += 1
                if clear_frames >= 2:
                    logger.info('庭院事务已全部完成，奖励弹窗已关闭')
                    return
                continue
            clear_frames = 0
            self.appear_then_click(self.I_ONE_COMPLETE, interval=1)
        raise GamePageUnknownError('庭院事务尚未完成，可能停在御魂选择或领奖弹窗；本次不记录为已完成')

    def _finish_fox_daily_sign(self, reference):
        timeout = Timer(25).start()
        seen_popup = False
        clear_frames = 0
        while not timeout.reached():
            self.screenshot()
            if self._handle_daily_sign_popup():
                seen_popup = True
                clear_frames = 0
                continue
            if self.ui_reward_appear_click():
                seen_popup = True
                clear_frames = 0
                continue
            if self.appear(self.I_UI_BACK_RED):
                seen_popup = True
                clear_frames = 0
                self.appear_then_click(self.I_UI_BACK_RED, interval=1)
                continue
            if seen_popup and self._background_is_clear(reference):
                clear_frames += 1
                if clear_frames >= 2:
                    logger.info('每日一签已处理，确认返回庭院')
                    return
            else:
                clear_frames = 0
        raise GamePageUnknownError('每日一签尚未结束，停止后续任务；本次不记录庭院事务已完成')

    def run_courtyard_affairs(self):
        """庭院事务"""
        logger.hr('庭院事务', 2)
        self.goto_page(page_main)
        timeout_timer = Timer(3).start()
        fox_courtyard = False
        while not timeout_timer.reached():
            self.screenshot()
            fox_courtyard = self.appear(self.I_ENTER_COURTYARD_AFFAIRS_FOX, interval=1.2)
            if fox_courtyard or self.appear(self.I_ENTER_COURTYARD_AFFAIRS, interval=1.2):
                self.goto_page(page_courtyard_affairs)
                timeout_timer.reset()
                break
        if timeout_timer.reached():
            logger.info('未找到庭院事务入口，结束本项')
            return
        daily_timer = Timer(10).start()
        while not daily_timer.reached():
            self.screenshot()
            if self.appear(self.I_CHECK_IN_DAILY, interval=0.5):
                break
            if self.appear_then_click(self.I_ENTER_DAILY, interval=1):
                continue
        else:
            raise GamePageUnknownError('未能进入庭院事务日常列表')
        self._complete_courtyard_affairs()
        self.goto_page(page_main)
        if fox_courtyard:
            self.screenshot()
            reference = self._background_brightness()
            if self.appear_then_click(self.I_FOX_DAILY_SIGN, interval=1):
                self._finish_fox_daily_sign(reference)
        self.config.daily_trifles.done_record.courtyard_affairs_dt = datetime.now()

    def run_pickup_email(self):
        """领取邮件"""
        logger.hr('领取邮件', 2)
        self.goto_page(page_main)
        timeout_timer = Timer(3).start()
        while not timeout_timer.reached():
            self.screenshot()
            if self.appear_then_click(self.I_DT_HARVEST_MAIL_COPY2, interval=1.2) or \
                    self.appear_then_click(self.I_HARVEST_MAIL, interval=1.2) or \
                    self.appear_then_click(self.I_HARVEST_MAIL_COPY, interval=1.2):
                continue
            if self.appear_then_click(self.I_HARVEST_MAIL_CONFIRM, interval=1):
                continue
            if self.appear_then_click(self.I_HARVEST_MAIL_ALL, interval=2):
                timeout_timer.reset()
                continue
            if self.appear_then_click(self.I_READ_ALL_MAIL, interval=3):
                continue
        self.goto_page(page_main)
        self.config.daily_trifles.done_record.pickup_email_dt = datetime.now()

    def plan_next_dt(self):
        # 定时领体力（每天 12-14、20-22 时内各有 20 体力）
        now = datetime.now()
        # 如果时间在00:00-12:00之间则设定时间为当日 12 时
        if now.time() < time(12, 0):
            self.custom_next_run(task='DailyTrifles', custom_time=Time(12, 0), time_delta=0)
        # 如果时间在12:00-20:00之间则设定时间为当日 20 时
        elif time(12, 0) <= now.time() < time(20, 0):
            self.custom_next_run(task='DailyTrifles', custom_time=Time(20, 0), time_delta=0)
        # 如果时间在20:00-23:59之间则设定时间为次日 12 时
        else:
            self.custom_next_run(task='DailyTrifles', custom_time=Time(12, 0), time_delta=1)

    def check_store_all_done(self) -> bool:
        """判断商店任务是否都做完了, 做完了则不再进入商店"""
        if self.config.daily_trifles.trifles_config.store_sign and not self.config.daily_trifles.today_is_done('store_sign'):
            return False
        if self.config.daily_trifles.trifles_config.buy_sushi_count > 0 and not self.config.daily_trifles.today_is_done('sushi'):
            return False
        return True


if __name__ == '__main__':
    from module.config.config import Config
    from module.device.device import Device

    c = Config('oas2')
    d = Device(c)
    t = ScriptTask(c, d)

    t.run_guild_donate()
