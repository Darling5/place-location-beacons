"""Stage related files beside their destinations. Publish the executable data last."""

from contextlib import contextmanager, ExitStack
import os
from pathlib import Path
from tempfile import TemporaryDirectory


@contextmanager
def staging(outputs, inputs=()):
    targets = [Path(p).resolve() for p in outputs if p]
    if len(set(targets)) != len(targets) or set(targets) & {Path(p).resolve() for p in inputs}:
        raise ValueError("输出路径必须互不相同，且不能覆盖输入")
    with ExitStack() as stack:
        staged = {}
        for target in targets:
            if target.exists() and not target.is_file():
                raise ValueError(f"输出路径不是文件 {target}")
            target.parent.mkdir(parents=True, exist_ok=True)
            folder = stack.enter_context(TemporaryDirectory(dir=target.parent))
            staged[target] = Path(folder) / ("new" + target.suffix)
        yield [staged[Path(p).resolve()] if p else None for p in outputs]
        if not all(p.is_file() and p.stat().st_size for p in staged.values()):
            raise ValueError("输出文件不完整")
        backups = {}
        try:
            for target, new in staged.items():
                backup = None
                if target.exists():
                    backup = new.with_name("old")
                    os.replace(target, backup)
                backups[target] = backup
                os.replace(new, target)
        except BaseException:
            for target, backup in reversed(list(backups.items())):
                if backup:
                    os.replace(backup, target)
                else:
                    target.unlink(missing_ok=True)
            raise
