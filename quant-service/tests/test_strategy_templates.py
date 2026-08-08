import json
import re
import unittest
from pathlib import Path

from app.analysis import StrategySpec, validate_strategy


class StrategyTemplateTest(unittest.TestCase):
    """确保随数据库迁移安装的策略草稿始终符合量化引擎白名单。"""

    def test_abstract_strategy_drafts_are_valid_and_not_published(self):
        migration = Path(__file__).parents[2] / "backend/src/main/resources/db/migration/V17__abstract_strategy_drafts.sql"
        sql = migration.read_text(encoding="utf-8")
        configs = re.findall(r"cast\('(\{.*?\})' as json\)", sql, flags=re.DOTALL)

        self.assertEqual(3, len(configs))
        for raw in configs:
            strategy = StrategySpec.model_validate(json.loads(raw))
            self.assertEqual([], validate_strategy(strategy), strategy.key)
        self.assertEqual(3, sql.count("'DRAFT'"))


if __name__ == "__main__":
    unittest.main()
