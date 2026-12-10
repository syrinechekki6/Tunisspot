#!/usr/bin/env python
"""Django's command-line utility for administrative tasks."""
import os
import sys


def main():
    """Run administrative tasks."""
    os.environ.setdefault('DJANGO_SETTINGS_MODULE', 'tunisspot.settings')
    if len(sys.argv) >= 2 and sys.argv[1] == 'runserver':
        args_after = sys.argv[2:]
        positional = [arg for arg in args_after if not arg.startswith('-')]
        if not positional:
            sys.argv.append('0.0.0.0:8000')
        elif len(positional) == 1 and positional[0].isdigit():
            idx = sys.argv.index(positional[0], 2)
            sys.argv[idx] = f'0.0.0.0:{positional[0]}'
    try:
        from django.core.management import execute_from_command_line
    except ImportError as exc:
        raise ImportError(
            "Couldn't import Django. Are you sure it's installed and "
            "available on your PYTHONPATH environment variable? Did you "
            "forget to activate a virtual environment?"
        ) from exc
    execute_from_command_line(sys.argv)


if __name__ == '__main__':
    main()
