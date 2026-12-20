"""SubMate 启动脚本（等价于 python -m submate.run）。"""
import sys

from submate.run import main

if __name__ == "__main__":
    sys.exit(main())
