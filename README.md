# plugmon

Lightweight python-based monitoring of an Etekcity Smart Plug via the VeSync API that fires off a Telegram message when power use drops below a certain level. As of v3.0 removes the dependency on IFTTT!

## Pull the image

`docker pull ghcr.io/jcostom/plugmon`

## Find your target UUID value

Each plug device has a unique identifier (the UUID). This is how we identify which device to pull power metrics from as we monitor the device. I've included a script in the container to assist you in locating the UUID you want to monitor. To find the UUID, invoke the container as (and don't worry, the container will self-delete and clean up after itself when you do this!)..

```bash
docker run \
    --rm \
    --user=1000:1000 \
    -e EMAIL='Your VeSync Email' \
    -e PASSWORD='Your VeSync Password' \
    -e TZ='America/New_York' \
    --entrypoint /app/finduuid.py \
    ghcr.io/jcostom/plugmon
```

## Run the container

Sort out your optional parameters (the ENV vars), and you're off to the races... You'll need to find your Telegram Chat ID and Bot Token on your own. Those are outside the scope of this document. If you're this far, you should be able to work that out though!

```bash
docker run -d \
    --name=washermon \
    --restart=unless-stopped \
    --user=1000:1000 \
    -e EMAIL='Your VeSync Email' \
    -e PASSWORD='Your VeSync Password' \
    -e TZ='America/New_York' \
    -e UUID='UUID of Your Plug Device' \
    -e CHATID=TELEGRAM-CHAT-ID-VALUE \
    -e MYTOKEN=TELEGRAM-BOT-TOKEN-VALUE \
    -e OFFPOWER=1.2 \
    -e ONPOWER=3.0 \
    ghcr.io/jcostom/plugmon
```

The --user parameter consists of the UID:GID pair you'd like to run the container as.

The OFFPOWER and ONPOWER values are the high and low watermarks in Watts to activate the indicated state. In other words, in the above example, when you drop below 1.2W being pulled, the device is considered to be off. Conversely, when you go above 3.0W, the device is considered to be on.

As of version 2.0, there's no more fooling around with DEVID or DEVNAME variables, which are too easy to change and break your monitoring app. As of 2.0, we rely on the device UUID. See above for how to locate the UUID you want.

As of version 3.2, I've moved away from print() for log messages and now use the Python logging module. If you want more logs to troubleshoot stuff, set the DEBUG variable to 1. It defaults to 0.

## Available Parameters

| Variable | Default Value | Required to Launch? |
|---|---|---|
| EMAIL | [EMPTY] | YES! |
| PASSWORD | [EMPTY] | YES! |
| TZ | America/New_York | NO |
| UUID | [EMPTY] | YES! |
| OFFPOWER | 1.2 | NO |
| ONPOWER | 3.0 | NO |
| CHATID | [EMPTY] | YES! |
| MYTOKEN | [EMPTY] | YES! |
| INTERVAL (in seconds) | 300 | NO |
| DEBUG | 0 | NO |

## Version 4.0

As of 4.0, plugmon talks to VeSync through [pyvesync](https://github.com/webdjoe/pyvesync) 3.x instead of its own API calls. That brings VeSync's current login, account regions outside the US, and the different Etekcity outlet models. The settings are the same as before.

- If the session expires, plugmon logs in again by itself.
- If VeSync or the plug can't be reached, or the login is rejected, plugmon logs a warning and tries again on the next read instead of exiting.
- If a Telegram message can't be sent, that's logged; the bot token never appears in the logs.
- CHATID can be a `@channelname` as well as a number.
- Every reading is logged only with DEBUG=1; state changes are always logged.
- The image has a Docker HEALTHCHECK: the container shows as `unhealthy` if it hasn't read the plug successfully for 2 x INTERVAL plus 5 minutes.

If finduuid.py shows a plug with no UUID, use its CID as the UUID setting instead.
