"""核对引擎：各模块把「通过项」和「待核对项」登记到同一个 Audit。"""


class Audit:
    def __init__(self):
        self.checks = []
        self.issues = []

    def ok(self, text):
        self.checks.append(text)

    def issue(self, text):
        self.issues.append(text)

    def require_date(self, label, actual, expected):
        """数据时点一致性：不一致不报错，写入待核对（QT 的教训：不许静默混用日期）。"""
        if actual is None:
            self.issue("%s：缺少数据日期，无法核对时点。" % label)
        elif str(actual) != str(expected):
            self.issue("%s：数据日期 %s 与报告日期 %s 不一致。" % (label, actual, expected))
        else:
            self.ok("%s：数据日期 %s 与报告日期一致。" % (label, actual))
