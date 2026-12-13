"""Compatibility import for the shared task journal. Data stays in this service's workspace."""
import importlib.util
import sys

_spec = importlib.util.spec_from_file_location('nikita_task_memory','/usr/local/lib/pi-tools/task_memory.py')
_impl = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(_impl)
sys.modules[__name__] = _impl
