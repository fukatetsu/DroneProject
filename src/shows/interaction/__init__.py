"""interaction配下のShowを自動検出して読み込む。"""

import importlib
import pkgutil

# 新しいShowをこのディレクトリへ追加するだけで、main.pyから利用可能になる。
for _, module_name, _ in pkgutil.iter_modules(__path__):
    importlib.import_module(f"{__name__}.{module_name}")
