"""Optional pytest plugin for computers where creating a symbolic link is very slow: skips the convenience link "...current" of tmp_path."""
import _pytest.pathlib
import _pytest.tmpdir

for _module in (_pytest.pathlib, _pytest.tmpdir):
    if hasattr(_module, '_force_symlink'):
        _module._force_symlink = lambda *args, **kwargs: None
