#!/usr/bin/env python3
"""List the outlets on a VeSync account, to find the UUID plugmon needs."""

import asyncio
import os
import sys

from pyvesync import VeSync
from pyvesync.utils.errors import VeSyncError


async def main() -> int:
    email, password = os.getenv('EMAIL'), os.getenv('PASSWORD')
    if not email or not password:
        print('Set EMAIL and PASSWORD to your VeSync login.')
        return 1
    async with VeSync(email, password,
                      time_zone=os.getenv('TZ') or 'America/New_York') as manager:
        try:
            if not await manager.login():
                print('VeSync login failed. Check EMAIL / PASSWORD.')
                return 1
            await manager.get_devices()
        except VeSyncError as e:
            print(f'VeSync error: {e}')
            return 1
        outlets = manager.devices.outlets
        if not outlets:
            print('No outlets found on this VeSync account.')
            return 1
        for dev in outlets:
            print(f'Name:  {dev.device_name}')
            print(f'Model: {dev.device_type}')
            # Use the UUID as plugmon's UUID setting; plugs that don't report
            # one can use the CID instead.
            print(f'UUID:  {dev.uuid or "(none - use the CID)"}')
            print(f'CID:   {dev.cid}')
            print('--------------------------------------')
    return 0


if __name__ == '__main__':
    sys.exit(asyncio.run(main()))
