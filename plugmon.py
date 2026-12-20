#!/usr/bin/env python3
"""plugmon - Telegram message when the washer finishes, by watching an
Etekcity smart plug's power draw through the VeSync cloud."""

import asyncio
import logging
import os
import signal
import sys
import time

import aiohttp
import requests
from pyvesync import VeSync
from pyvesync.utils.errors import VeSyncError, VeSyncLoginError

VER = '4.0.0'
USER_AGENT = f'plugmon.py/{VER}'
HEARTBEAT = '/tmp/plugmon.heartbeat'
HTTP_TIMEOUT = (5, 30)  # (connect, read) seconds for Telegram

logger = logging.getLogger('plugmon')


class PlugError(Exception):
    """VeSync answered, but not with something usable."""


# --- Configuration ---

def env(name: str, default: str = '') -> str:
    return os.getenv(name) or default


def env_flag(name: str) -> bool:
    return env(name, default='0') not in ('0', 'false', 'False', 'no')


def load_settings() -> dict:
    s = {
        'email': env('EMAIL'),
        'password': env('PASSWORD'),
        'uuid': env('UUID'),
        'chatid': env('CHATID'),
        'mytoken': env('MYTOKEN'),
        'tz': env('TZ', default='America/New_York'),
    }
    missing = [n.upper() for n in ('email', 'password', 'uuid', 'chatid', 'mytoken')
               if not s[n]]
    if missing:
        raise ValueError(f'{", ".join(missing)} must be set')
    try:
        s['offpower'] = float(env('OFFPOWER', default='1.2'))
        s['onpower'] = float(env('ONPOWER', default='3.0'))
        s['interval'] = int(env('INTERVAL', default='300'))
    except ValueError as e:
        raise ValueError(f'OFFPOWER and ONPOWER must be numbers, INTERVAL an integer ({e})')
    if s['interval'] < 1:
        raise ValueError('INTERVAL must be at least 1')
    if s['offpower'] > s['onpower']:
        raise ValueError('OFFPOWER must not be greater than ONPOWER')
    return s


# --- Telegram ---

def send_telegram(msg: str, chat_id: str, token: str) -> None:
    # Plain Bot API call. The token is part of the URL, so errors from this
    # are redacted before they are logged.
    r = requests.post(f'https://api.telegram.org/bot{token}/sendMessage',
                      data={'chat_id': chat_id, 'text': msg},
                      headers={'User-Agent': USER_AGENT}, timeout=HTTP_TIMEOUT)
    r.raise_for_status()


async def notify(msg: str, s: dict) -> None:
    try:
        await asyncio.to_thread(send_telegram, msg, s['chatid'], s['mytoken'])
        logger.info('Telegram message sent.')
    except requests.RequestException as e:
        logger.warning(f'Telegram message failed: {str(e).replace(s["mytoken"], "***")}')


# --- The plug ---

class Plug:
    """Logs in to VeSync once and finds the plug; pyvesync logs in again by
    itself when the session token expires."""

    def __init__(self, s: dict, manager: VeSync):
        self.s = s
        self.manager = manager
        self.dev = None
        self.found = False  # found the plug at least once

    async def connect(self):
        if not self.manager.enabled:
            if not await self.manager.login():
                raise PlugError('VeSync login failed')
        await self.manager.get_devices()
        for dev in self.manager.devices.outlets:
            if self.s['uuid'] in (dev.uuid, dev.cid):
                log = logger.debug if self.found else logger.info
                log(f'Found {dev.device_name!r} ({dev.device_type}).')
                self.dev = dev
                self.found = True
                return dev
        raise PlugError(f'no outlet with UUID {self.s["uuid"]} on this VeSync account; '
                        'run finduuid.py to list them')

    async def ensure_on(self) -> None:
        dev = self.dev or await self.connect()
        await dev.update()
        if not dev.is_on:
            logger.info('Plug was off; switching it on.')
            if not await dev.turn_on():
                raise PlugError('plug did not turn on')
            logger.info('Plug turned on.')

    async def watts(self) -> float:
        dev = self.dev or await self.connect()
        # pyvesync logs a failed update and keeps the old reading, so clear
        # it first: a stale reading must not look like the washer stopping.
        dev.state.power = None
        await dev.update()
        if dev.state.power is None:
            raise PlugError('VeSync did not report the power draw')
        return float(dev.state.power)


# --- Health ---

def touch_heartbeat() -> None:
    try:
        with open(HEARTBEAT, 'w') as f:
            f.write(str(time.time()))
    except OSError:
        pass


def healthcheck() -> int:
    """Exit status for Docker's HEALTHCHECK: 0 if the plug was read recently."""
    try:
        interval = int(os.getenv('INTERVAL') or 300)
        age = time.time() - os.path.getmtime(HEARTBEAT)
    except (OSError, ValueError):
        return 1
    return 0 if age < 2 * interval + 300 else 1


# --- Main loop ---

class Washer:
    def __init__(self, s: dict):
        self.s = s
        self.running = False

    async def update(self, watts: float) -> None:
        if not self.running:
            if watts > self.s['onpower']:
                logger.info(f'Washer changed from stopped to running: {watts}')
                self.running = True
            else:
                logger.debug(f'Washer remains stopped: {watts}')
        elif watts < self.s['offpower']:
            logger.info(f'Washer changed from running to stopped: {watts}')
            self.running = False
            now = time.strftime('%B %d, %Y at %H:%M')
            await notify(f'Washer finished on {now}. Go switch out the laundry!', self.s)
        else:
            logger.debug(f'Washer remains running: {watts}')


async def run(s: dict, stop: asyncio.Event) -> None:
    washer = Washer(s)
    switched_on = False

    async with VeSync(s['email'], s['password'], time_zone=s['tz']) as manager:
        plug = Plug(s, manager)
        while not stop.is_set():
            try:
                if not switched_on:
                    logger.info('Ensuring the plug is switched on.')
                    await plug.ensure_on()
                    switched_on = True
                await washer.update(await plug.watts())
                touch_heartbeat()
            except VeSyncLoginError as e:
                logger.warning(f'VeSync login failed ({e}). Check EMAIL / PASSWORD.')
            except (VeSyncError, PlugError, aiohttp.ClientError, OSError,
                    asyncio.TimeoutError) as e:
                logger.warning(f'Could not read the plug: {e}')
                plug.dev = None  # find it again next time
            except Exception:  # a bug; log it and keep running
                logger.exception('Unexpected error')
                plug.dev = None

            try:
                await asyncio.wait_for(stop.wait(), timeout=s['interval'])
            except asyncio.TimeoutError:
                pass


async def amain(s: dict) -> None:
    stop = asyncio.Event()
    loop = asyncio.get_running_loop()
    # docker stop sends SIGTERM; finish cleanly instead of waiting to be killed.
    for sig in (signal.SIGTERM, signal.SIGINT):
        loop.add_signal_handler(sig, stop.set)
    await run(s, stop)


def main() -> int:
    if len(sys.argv) > 1 and sys.argv[1] == '--healthcheck':
        return healthcheck()

    debug = env_flag('DEBUG')
    logging.basicConfig(level=logging.DEBUG if debug else logging.INFO,
                        format='[%(levelname)s] %(asctime)s %(message)s',
                        datefmt='[%d %b %Y %H:%M:%S %Z]')
    # urllib3 logs request URLs at DEBUG (Telegram's includes the bot token),
    # and pyvesync is chatty; keep them quiet so DEBUG=1 stays safe.
    for name in ('urllib3', 'charset_normalizer', 'pyvesync', 'aiohttp', 'asyncio'):
        logging.getLogger(name).setLevel(logging.WARNING)

    logger.info(f'Startup: {USER_AGENT}')
    try:
        s = load_settings()
    except ValueError as e:
        logger.error(f'Configuration error: {e}. Exiting.')
        return 1

    asyncio.run(amain(s))
    logger.info('Stopped.')
    return 0


if __name__ == '__main__':
    sys.exit(main())
