"""ASGI-Einstieg – `python -m mediathekloader.asgi` oder uvicorn-Ziel."""
from .api import create_app

app = create_app()