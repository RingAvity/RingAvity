"""One flock-protected lightweight scheduler, no local docking or training."""
from contextlib import contextmanager
import logging
import os
from pathlib import Path
import signal
import time
import threading

from . import settings
from .db import init_db
from .queue import load_provider, scheduler_tick

LOG = logging.getLogger('ringavity.scheduler')


@contextmanager
def exclusive_scheduler(path: Path):
    path.parent.mkdir(parents=True, exist_ok=True)
    handle = path.open('a+b')
    try:
        if os.name == 'nt':
            import msvcrt
            if path.stat().st_size == 0:
                handle.write(b'0'); handle.flush()
            handle.seek(0)
            msvcrt.locking(handle.fileno(), msvcrt.LK_NBLCK, 1)
        else:
            import fcntl
            fcntl.flock(handle.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
        yield
    finally:
        handle.close()


def main():
    logging.basicConfig(level=logging.INFO, format='%(asctime)s %(levelname)s %(name)s %(message)s')
    # Official downloads use short-lived signed URLs; do not log their query strings.
    logging.getLogger('httpx').setLevel(logging.WARNING)
    init_db()
    provider = load_provider()
    from . import boltz_prediction, md_nac
    boltz_prediction.ensure_schema()
    md_nac.ensure_schema()
    stopped = False

    def stop(signum, frame):
        nonlocal stopped
        stopped = True

    signal.signal(signal.SIGTERM, stop)
    signal.signal(signal.SIGINT, stop)
    def poll_predictions():
        while not stopped:
            if boltz_prediction.configured():
                try:boltz_prediction.tick()
                except Exception as error:LOG.error('structure_prediction_step_failed type=%s',type(error).__name__)
            for _ in range(50):
                if stopped:return
                time.sleep(.1)
    with exclusive_scheduler(settings.DATA_ROOT / 'scheduler.lock'):
        threading.Thread(target=poll_predictions,name='boltz-status',daemon=True).start()
        LOG.info('scheduler_started provider_ready=%s', provider.ready)
        while not stopped:
            try:
                scheduler_tick(provider)
            except Exception as error:
                # Log only class, not error messages that could expose URLs.
                LOG.error('scheduler_step_failed type=%s', type(error).__name__)
            try:
                md_nac.tick_md_nac()
            except Exception as error:
                LOG.error('md_nac_step_failed type=%s', type(error).__name__)
            # Short interruptible interval; no local busy loop.
            for _ in range(20):
                if stopped:
                    break
                time.sleep(0.1)


if __name__ == '__main__':
    main()
