"""Native Windows launcher: dependencies live in .deps (installed with `uv pip install --target .deps`)."""
import asyncio
import os
import site
import warnings

warnings.filterwarnings("ignore")

HERE = os.path.dirname(os.path.abspath(__file__))
os.chdir(HERE)

from dotenv import load_dotenv

load_dotenv(os.path.join(HERE, ".env"), override=True)
# addsitedir (not sys.path.insert) so that pywin32's .pth file is processed
site.addsitedir(os.path.join(HERE, ".deps"))

import main  # noqa: E402

asyncio.run(main.main())
