"""Leading Python metadata semantics shared by the index and vendor manifest.

Extracted unchanged from tropo-rebuild-index.split_py_docstring_frontmatter.
Keep its textual semantics: adopting the AST-based ship-floor parser would
also change which existing records the index recognizes.
"""
import re
from typing import Optional


def split_py_docstring_frontmatter(text: str) -> Optional[str]:
    """Extract YAML frontmatter from a Python file's leading docstring.

    Handles both tight format (docstring starts immediately after shebang) and
    the v1.55-style loose format (newline between opening quotes and first ---):

      tight:  \"\"\"---\\nuid: abc\\n---\"\"\"
      loose:  \"\"\"\\n---\\nuid: abc\\n---\\n\"\"\"

    Returns the raw YAML string (between the --- markers) or None if not found.
    """
    # Skip shebang + any leading comment lines
    lines = text.split('\n')
    i = 0
    while i < len(lines) and (lines[i].startswith('#') or not lines[i].strip()):
        i += 1
    rest = '\n'.join(lines[i:])
    # Match leading triple-quoted docstring (either """ or ''')
    m = re.match(r'^("""|\'\'\')(.*?)\1', rest, re.DOTALL)
    if not m:
        return None
    docstring_body = m.group(2)
    # Extract --- ... --- block within the docstring
    fm_match = re.search(r'---\n(.*?)\n---', docstring_body, re.DOTALL)
    if not fm_match:
        return None
    return fm_match.group(1)
