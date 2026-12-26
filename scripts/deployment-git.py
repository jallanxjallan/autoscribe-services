#!/opt/autoscribe/.venv/bin/python
"""The deployment Git command adapter. All deployment Git calls pass through this file."""
import os
import sys

if __name__ == '__main__':
    os.execv('/usr/bin/git', ['/usr/bin/git', *sys.argv[1:]])
