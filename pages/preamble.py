import asyncio, json, math, re, time, unicodedata
from datetime import datetime, timezone
from types import SimpleNamespace
from contextlib import nullcontext
from pyodide.http import pyfetch
from pyodide.ffi import create_proxy
from js import WebSocket, AbortSignal

cache={}
lock=nullcontext()
class ThreadPoolExecutor:
    # I/O is handled by asyncio. Matching is local, so no thread pool is needed.
    def __init__(self,*args): pass
    def __enter__(self): return self
    def __exit__(self,*args): pass
    def map(self,fn,items): return map(fn,items)

async def get(url):
    response=await pyfetch(url,signal=AbortSignal.timeout(10500),cache='no-store')
    if not response.ok: raise OSError(response.status)
    return await response.json()
