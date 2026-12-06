import json
import logging


logger = logging.getLogger("uvicorn.error")


def log_event(event, **fields):
    logger.info("%s", json.dumps({"event": event, **fields}, ensure_ascii=False))
