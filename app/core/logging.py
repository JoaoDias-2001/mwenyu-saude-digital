import logging
import sys


def configure_logging(debug: bool = False) -> None:
    """Configura logging estruturado sem exposição de dados clínicos."""
    level = logging.DEBUG if debug else logging.INFO
    logging.basicConfig(
        level=level,
        format="%(asctime)s | %(levelname)-8s | %(name)s | %(message)s",
        datefmt="%Y-%m-%d %H:%M:%S",
        stream=sys.stdout,
        force=True,
    )
    
logging.getLogger("python_multipart").setLevel(logging.WARNING)