
import re

with open("mp4_dump.html", "r", encoding="utf-8") as f:
    text = f.read()

# Pattern 1: src: "..."
match = re.search(r'src:\s*"([^"]+\.mp4)"', text)
if match:
    print(f"Match 1: {match.group(1)}")

# Pattern 2: more flexible
match2 = re.search(r'player\.src\s*\(\s*\{\s*type:\s*"video/mp4",\s*src:\s*"([^"]+)"', text, re.DOTALL)
if match2:
    print(f"Match 2: {match2.group(1)}")
