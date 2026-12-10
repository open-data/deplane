from importlib.metadata import version

__version__ = '0.0.1'
if isinstance(__package__, str):
    __version__ = version(__package__)
