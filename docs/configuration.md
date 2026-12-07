# Configuration

Every setting is an environment variable, read when the container starts. All of them are optional: Trove generates
what it needs, including the two encryption keys, into `DATA_DIR` on the first start. The full list, commented, is in
[`.env.example`](../.env.example); these are the ones you are most likely to change.

| Variable | Default | What it is |
|---|---|---|
| `ADMIN_PASSWORD` | `changeme` | The password for Trove itself. Set it before the first start. |
| `DATA_DIR` | `/data` | Database, browser profiles, screenshots, generated keys. |
| `DEFAULT_INTERVAL_HOURS` | `8` | How often an account is checked, unless it sets its own. |
| `DISCOVERY_INTERVAL_HOURS` | `3` | How often Trove asks the stores what is free. Costs one request per store and touches no account. |
| `TROVE_HEADLESS` | `false` | Headed is the default because headless is a signal bot detection reads. |
| `BROWSER_CHANNEL` | `auto` | Drives real Google Chrome when it is there. Leave it alone: see [signing in](signing-in.md#it-needs-real-google-chrome). |
| `VNC_ADDRESS` | `127.0.0.1:5900` in the image | Where the container's screen is served from. Trove bridges it through its own login; nothing else can reach it. Set empty to turn the screen view off. |
| `BROWSER_PROXY` | empty | `socks5://host:port` for the browser's traffic only. A store challenges a cloud address far more than a home one; an SSH `-D` tunnel home fixes that without moving Trove. |

## The image

Images are `linux/amd64` only, because the image installs real Google Chrome and Google ships no Chrome for Linux on
arm64. They are published from `v*` tags only; there is no build from the tip of main. The image carries a real
Chrome, so it is around 2 GB and wants `shm_size: 1gb`: below about 512 MB Chrome crashes part-way through a store
page. Back up `./data` and you have backed up your signed-in sessions.
