"""Tk-only helpers. Network calls live exclusively in controller jobs."""
import tkinter as tk
from tkinter import ttk

from .errors import TransportError


def display_text(value):
    return str(value).encode('utf-8', 'backslashreplace').decode('utf-8')


def guard(entry):
    return {'expected_id': entry['id'], 'expected_version': entry['version']} if entry and entry['id'] else {}


def pages(conn, op, args, cancel):
    entries, cursor = [], 0
    while True:
        if cancel.is_set(): raise TransportError('Cancelled')
        page = conn.request(op, dict(args, cursor=cursor, limit=200))
        entries.extend(page['entries'])
        if page['next_cursor'] is None: return entries
        cursor = page['next_cursor']
        if len(entries) > 10000: raise ValueError('Too many results; narrow the location or query')


class Panel(ttk.Frame):
    def __init__(self, parent, controller):
        super().__init__(parent, padding=10)
        self.controller = controller
        self.status = tk.StringVar(value='')

    def ready(self, authenticated=True):
        if self.controller.is_busy():
            self.status.set('Please wait for the current operation.'); return False
        if authenticated and self.controller.session is None:
            self.status.set('Log in to continue.'); return False
        return True

    def error(self, error):
        self.status.set(display_text(error))

    def submit(self, job, success, progress=None, authenticated=True):
        if not self.ready(authenticated): return None
        self.status.set('Working…')
        def completed(result):
            self.status.set('Done')
            success(result)
        return self.controller.submit(job, completed, self.error, progress)
