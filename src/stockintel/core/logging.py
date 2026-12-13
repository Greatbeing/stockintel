"""构建日志：同时写 stdout 与日志文件（路径由 config.output.log 决定）。"""

from datetime import datetime
from pathlib import Path


class BuildLogger:
    def __init__(self, path, title="stockintel build"):
        self.path = Path(path)
        self.title = title
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.fh = open(self.path, "a", encoding="utf-8")
        self.info("=" * 72)
        self.info("%s start" % title)

    def _write(self, level, message):
        stamp = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        line = "[%s] %-5s %s" % (stamp, level, message)
        print(line)
        self.fh.write(line + "\n")
        self.fh.flush()

    def info(self, message):
        self._write("INFO", message)

    def warn(self, message):
        self._write("WARN", message)

    def error(self, message):
        self._write("ERROR", message)

    def close(self, status):
        self.info("%s end: %s" % (self.title, status))
        self.fh.close()


class NullLogger:
    def info(self, message):
        pass

    warn = error = info
