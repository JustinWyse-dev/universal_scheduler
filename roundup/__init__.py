"""NAC Roundup: one place for every NAC schedule."""
from .code_reload import code_stamp as _code_stamp

# The files this copy of the code was loaded from; app.py reloads everything when they change on disk.
LOADED_STAMP = _code_stamp()
