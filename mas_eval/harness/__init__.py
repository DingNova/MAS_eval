"""黑盒接入层：面向无法获取内部 trace 的 MAS 产品。"""
from .api import ApiDriver
from .manual import load_run_record
from .record import ObservedStep, RunRecord

__all__ = ["RunRecord", "ObservedStep", "load_run_record", "ApiDriver"]
