"""Bounded, private diagnostics; never log credentials or stream URLs."""
import logging
from logging.handlers import RotatingFileHandler
from . import config

logger = logging.getLogger('tmusic')
logger.addHandler(logging.NullHandler())

def configure(settings):
    for handler in list(logger.handlers):
        handler.close()
        logger.removeHandler(handler)
    logger.addHandler(logging.NullHandler())
    if settings['log_level'] == 'off':
        return
    config.STATE.mkdir(parents=True, exist_ok=True, mode=0o700)
    path = config.STATE / 'diagnostics.log'
    path.touch(mode=0o600)
    path.chmod(0o600)
    handler = RotatingFileHandler(path, maxBytes=262144, backupCount=settings['log_files']-1)
    logger.addHandler(handler)
    logger.setLevel(logging.DEBUG if settings['log_level'] == 'debug' else logging.ERROR)

def record(event, exc=None, debug=False):
    logger.log(logging.DEBUG if debug else logging.ERROR, '%s%s', event,
               f' [{type(exc).__name__}]' if exc else '')
