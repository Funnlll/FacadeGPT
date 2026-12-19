import os
import sys
from pathlib import Path

CODE_ROOT = Path(__file__).parent.resolve()
for entry in ("deps", "backend"):
    candidate = CODE_ROOT / entry
    if candidate.exists():
        sys.path.insert(0, str(candidate))

import uvicorn

from main import app

if __name__ == "__main__":
    uvicorn.run(app, host="0.0.0.0", port=int(os.environ.get("PORT", "9000")), workers=1)
