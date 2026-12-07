<p align="center">
  <picture>
    <source media="(prefers-color-scheme: light)" srcset="docs/images/banner-paper.png">
    <img src="docs/images/banner.png" alt="Trove" width="800">
  </picture>
</p>

<p align="center">A self-hosted claimer for the games that are <b>temporarily free</b> on stores you already have accounts with.</p>

![The Trove overview: four stat tiles, the accounts waiting for a hand, what is free right now, and recent activity](docs/images/01-overview.png)

## Download

**Trove 0.1.58** · [Release notes](https://github.com/Spillebulle/Trove/releases/latest)

| Registry | Image | Recommended tag |
|---|---|---|
| GitHub Container Registry | `ghcr.io/spillebulle/trove` | `0.1.58` |
| Docker Hub | `spillebulle/trove` | `0.1.58` |

Images are `linux/amd64`, because they carry real Google Chrome. `:latest` moves with every release, so pin a version if
you would rather choose when to upgrade.

## Install

```yaml
# docker-compose.yml, then: docker compose up -d
services:
  trove:
    image: ghcr.io/spillebulle/trove:0.1.58
    restart: unless-stopped
    ports: ["8080:8080"]
    volumes: ["./data:/data"]
    environment:
      - ADMIN_PASSWORD=pick-something
      - TZ=Europe/Oslo
    shm_size: 1gb
```

Open `http://localhost:8080` and sign in as `admin`; back up `./data` and you have backed up your signed-in sessions.
Settings are in [`docs/configuration.md`](docs/configuration.md), and building from source in
[`docs/building.md`](docs/building.md).

## Nine stores

Epic Games Store, Steam, GOG, itch.io, Prime Gaming, IndieGala, Ubisoft, Fanatical and Humble Bundle, each claiming only
what is free to keep: never free-to-play, never a trial, never an order above zero. What it takes from each is in
[`docs/stores.md`](docs/stores.md).

## Signing in, once

<img src="docs/images/02-live-view.png" alt="The live view: Epic's Cloudflare verify-you-are-human step, rendered inside Trove and answerable with the mouse" align="right" width="300">

Trove keeps a browser profile per account rather than a password. You sign in once in a plain Chrome window with nothing
attached to it, shown in the page when Trove runs in a container, and every later run reuses that session
([signing in and captchas](docs/signing-in.md)).

<br clear="right">

## What is free

<img src="docs/images/03-free-now.png" alt="The free-now page: a card per giveaway with the store's own artwork, how long is left, and whether it has been claimed" align="right" width="300">

A card per giveaway with how long is left, and next week's announcements under it. **Download calendar** saves every
deadline as an `.ics`, and when an announced giveaway goes live Trove brings that store's next run forward.

<br clear="right">

## When something needs you

<img src="docs/images/04-needs-a-hand.png" alt="An account stopped for a hand, with the reason and a screenshot of the page as it was when the run stopped" align="right" width="300">

A run that meets a captcha, a sign-in or a changed page stops, screenshots what it saw and marks the account. Trove never
solves a captcha; when Epic asks for one at checkout, **Finish the claim here** opens the order for you to complete.

<br clear="right">

## Notifications

<img src="docs/images/05-notifications.png" alt="The notification settings: Discord or a plain webhook, with a toggle per kind of message" align="right" width="300">

Discord gets an embed with a colour per severity; anything else gets flat JSON that ntfy, Gotify or your own script can
read. The webhook is encrypted at rest and never sent back to the browser.

<br clear="right">

## The ledger

<img src="docs/images/06-ledger.png" alt="The ledger table: one line per game with its poster and its latest outcome, filtered by everything, claimed, needed a hand or failed" align="right" width="300">

One line per game with its latest attempt, and every attempt kept behind it; Trove never claims a game it cannot show
you a row for. Keys a store hands out are encrypted and revealed one at a time.

<br clear="right">

## Credits

| What | By | Licence |
|---|---|---|
| [Archivo](https://github.com/Omnibus-Type/Archivo), the typeface | Omnibus-Type | SIL Open Font License 1.1 |
| [Lucide](https://lucide.dev), the icons | Lucide Contributors | ISC |
| [Simple Icons](https://simpleicons.org), the store marks | Simple Icons Contributors | CC0 1.0 |
| [noVNC](https://github.com/novnc/noVNC), the screen view | The noVNC Authors | MPL 2.0 |

Store names and marks belong to their owners. Automating a store sign-in can breach its terms; Trove is for your own
accounts on your own machine ([store terms](docs/signing-in.md#store-terms)).

## Licence

GNU General Public License v3.0. See [LICENSE](LICENSE).
