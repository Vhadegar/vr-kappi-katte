"""VR Kappi Katte entry point. Runtime persistence is SQL Server only."""
from kk.api import app

if __name__ == '__main__':
    from kk.cli import main
    main()
