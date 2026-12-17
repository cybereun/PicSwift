"""더블클릭 실행용 런처 (콘솔 창 없이 실행)."""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from picswift.app import main  # noqa: E402

sys.exit(main())
