"""运行目录判定：源码 checkout 用仓库根，pip 安装后用当前工作目录。

CLI 的默认日志、数据、输出目录以及数据层缓存都依赖这个判定，避免 wheel 安装后
默认路径落到 site-packages / venv 内部。
"""

from pathlib import Path


def _is_source_root(path: Path) -> bool:
    return (
        (path / "pyproject.toml").is_file()
        and (path / "src" / "stockintel" / "__init__.py").is_file()
    )


def workspace_root() -> Path:
    """返回当前运行的工作根目录。

    - 从源码 checkout（含 editable 安装）运行时，使用仓库根；
    - 安装 wheel 后在任意目录运行时，使用当前工作目录。
    """
    here = Path(__file__).resolve()
    if len(here.parents) > 3 and _is_source_root(here.parents[3]):
        return here.parents[3]
    return Path.cwd()
