import os
import sys
import threading

from django.apps import AppConfig


def _extract_runserver_port() -> int:
    for arg in sys.argv[2:]:
        if arg.startswith('-'):
            continue
        if ':' in arg:
            _, _, port_part = arg.rpartition(':')
            if port_part.isdigit():
                return int(port_part)
        elif arg.isdigit():
            return int(arg)
    return 8000


class SpotsConfig(AppConfig):
    name = 'spots'

    def ready(self):
        if (
            len(sys.argv) >= 2
            and sys.argv[1] == 'runserver'
            and (os.environ.get('RUN_MAIN') == 'true' or '--noreload' in sys.argv)
        ):
            from .services import warm_up_public_tunnel

            port = _extract_runserver_port()
            threading.Thread(
                target=warm_up_public_tunnel,
                args=(port,),
                daemon=True,
            ).start()
