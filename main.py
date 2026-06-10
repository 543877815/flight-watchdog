"""机票价格监控服务 — CLI 入口。

三层架构：frontend → backend → data。

用法:
    python main.py --run          # 立即执行一次全量抓取+推送
    python main.py --run --no-push # 执行但不推送
    python main.py --report        # 仅用已有数据生成报告并推送
    python main.py --schedule      # 启动 APScheduler 定时任务
    python main.py --test-push     # 测试微信推送通道
    python main.py --route <航线>  # 查询指定航线最新数据（下单参考）
"""

import sys
from pathlib import Path

# 确保 stdout 使用 UTF-8（Windows GBK 终端兼容）
if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
if hasattr(sys.stderr, "reconfigure"):
    sys.stderr.reconfigure(encoding="utf-8", errors="replace")

# 确保项目根目录在 sys.path 中
PROJECT_ROOT = Path(__file__).resolve().parent
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from frontend.cli import main

if __name__ == "__main__":
    main()
