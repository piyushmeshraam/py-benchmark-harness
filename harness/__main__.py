"""Allow ``python -m harness ...`` alongside the ``benchmark`` console script."""

from .main import cli

if __name__ == "__main__":
    cli()
