"""
Simple structured logger setup.
"""
import logging
from logging.handlers import RotatingFileHandler

from tourism_ssdss.utils.paths import OUTPUTS_DIR


def configure_cli_logging() -> None:
    """Use the existing runner console format without changing file logging."""
    logging.basicConfig(
        level=logging.INFO,
        format='%(asctime)s - %(name)s - %(levelname)s - %(message)s',
    )

def get_logger(name: str) -> logging.Logger:
    """Returns a logger configured to log to console and a rotating file."""
    logger = logging.getLogger(name)

    if not logger.handlers:
        logger.setLevel(logging.INFO)
        formatter = logging.Formatter(
            '%(asctime)s - %(name)s - %(levelname)s - %(message)s'
        )

        # Console Handler
        ch = logging.StreamHandler()
        ch.setFormatter(formatter)
        logger.addHandler(ch)

        # File Handler
        logs_dir = OUTPUTS_DIR / "logs"
        logs_dir.mkdir(parents=True, exist_ok=True)
        fh = RotatingFileHandler(
            logs_dir / "pipeline.log", maxBytes=10*1024*1024, backupCount=5
        )
        fh.setFormatter(formatter)
        logger.addHandler(fh)

    return logger
