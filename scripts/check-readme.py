"""Run the standalone Python examples in the maintained project README."""
from pathlib import Path
import re
import subprocess
import sys

root = Path(__file__).resolve().parents[1]
source = (root / "README.md").read_text(encoding="utf-8")
examples = re.findall(r"```python\n([\s\S]*?)```", source)
if not examples:
    raise SystemExit("No executable README examples found")
for number, example in enumerate(examples, 1):
    subprocess.run([sys.executable, "-c", example], cwd=root, check=True)
    print(f"README example {number} passed")
