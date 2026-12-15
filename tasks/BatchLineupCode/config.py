from pydantic import Field

import re

from tasks.Component.config_base import ConfigBase, MultiLine
from tasks.Component.config_scheduler import Scheduler


class LineupCodeConfig(ConfigBase):
    text: MultiLine = Field(default='', title='阵容码文本',
                            description='按顺序导入文本中的|TA|阵容码')

    @property
    def codes(self) -> list[str]:
        return re.findall(r'\|TA\|[0-9a-fA-F]+(?![0-9a-fA-F])', self.text)


class BatchLineupCode(ConfigBase):
    scheduler: Scheduler = Field(default_factory=Scheduler)
    lineup_code_config: LineupCodeConfig = Field(default_factory=LineupCodeConfig)
