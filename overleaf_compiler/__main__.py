from .compat import ensure_utf8

ensure_utf8()   # Windows では UTF-8 モードで動かし直す（Ubuntu では何もしない）

from .cli import main  # noqa: E402

main()
