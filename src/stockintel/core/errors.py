"""统一异常。BuildError 语义沿用 v1：输入或配置不满足条件，必须停止。"""


class StockintelError(RuntimeError):
    """stockintel 所有可预期错误的基类。"""


class BuildError(StockintelError):
    """输入或配置不满足组装条件，必须停止。"""


class DataUnavailable(StockintelError):
    """可选数据模块取数失败：该节降级为「数据不足」，不拖垮主流程。"""
