"""
CodeForge Interactive Web UI Package.
Provides a FastAPI dashboard server and interactive single-page web UI
for browsing CodeForge artifacts and running benchmark pipeline actions.
"""

from codeforge.ui.app import create_app

__all__ = ["create_app"]
