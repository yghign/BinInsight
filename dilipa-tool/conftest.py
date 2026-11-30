"""pytest 根配置：把 dilipa-tool 根目录加入 sys.path，使 `import dilipa` 可用。"""
import sys
from pathlib import Path

_ROOT = Path(__file__).resolve().parent
if str(_ROOT) not in sys.path:
    sys.path.insert(0, str(_ROOT))
