# Signing in, captchas and watching a claim

Trove keeps a browser profile per account rather than a password, so a healthy account signs in once by hand and never
again. This page covers how that sign-in works, what happens when a checkout asks for a captcha, and what to do when
something goes wrong.

## Signing in, once

![The live view: Epic's Cloudflare "verify you are human" step, rendered inside Trove and answerable with the mouse.](images/02-live-view.png)

**Sign in here** opens the account's profile in an ordinary Chrome window on the machine Trove is running on, with no
automation attached to it whatsoever. You sign in as you normally would, close the window, and Trove reuses that
session from then on. This is the way in, because a captcha will not accept an answer from a browser it can tell is
being driven.

In the container the same button opens that window on the container's own virtual screen and shows you the screen in
the page, which comes to the same thing: a plain Chrome with nothing attached to it, and you at the controls. You sign
in, then press **Done, close the window**.

![The container's own screen: real Chrome on the Epic store, opened by "Sign in here" inside Docker and captured over VNC by the smoke test, with no captcha in sight.](images/08-container-screen.png)

The live view above is the other fallback: the account's browser, streamed into the page over its own debugging
protocol. It is fine for looking and for simple sign-ins, but a store that puts up an interactive captcha may refuse
it however honestly you click, because a page can tell that protocol is attached.

Trove never signs in with a store password on its own. You *can* store the account's email, password and authenticator
secret (encrypted) so that when you sign in on the container's screen, Trove types them into the form at the press of
a button, the way a password manager would. Or press **Sign in for me** and it follows that store's own form, which is
a different sequence on each of them, leaving the captcha (and a 2FA code, if you use one) to you. Nothing that runs on
a schedule can read the details.

Check **Remember me** when you sign in: without it Epic's session is dropped when the browser closes, and no amount of
session-keeping can hold it.

### When a sign-in keeps looping

- Press **Start a fresh profile** first. A profile that has been refused once tends to keep being refused.
- If that is not it, the address probably is. A datacenter address gets challenged far more than a home one;
  `BROWSER_PROXY` can give the browser a home one (see [configuration](configuration.md)).
- Failing that, sign in on a desktop and copy `data/profiles/<id>-<slug>/` into the container's volume, then press
  **Check again** on the account.

Settings has a **Check the browser** button that reports what a store page sees: which Chrome, which codecs, whether
WebGL and WebGPU exist. Run it first on a new install; every captcha that has beaten this app was explained by one of
those lines.

## When the checkout asks for a captcha

Epic can put a captcha in front of the order itself, and **a captcha solved in the driven browser is refused**.
Measured from a real account: the order came back `HTTP 400 epic.error.captcha.challenge.failed` with the answer
attached. The browser is not blocked, its *solve* is, because the page can tell it is being driven.

So Trove stops rather than hammering it, and the account page offers **Finish the claim here**. That opens the same
un-driven window signing in uses, pointed straight at that offer's checkout. You press Add to library, answer the
captcha, accept, and close the window; Trove then asks the store whether it worked, and writes a `claimed` row only if
it did. Until then it never re-drives that checkout, and if the giveaway ends unfinished it says so in the ledger.

## "Check your network connection" at Epic's checkout

That is almost always IPv6: the container reaches Epic's `*.ol.epicgames.com` payment hosts over a route that does not
work, and the order hangs. Uncomment the `sysctls` block in [`docker-compose.yml`](../docker-compose.yml)
(`net.ipv6.conf.all.disable_ipv6=1`) and bring it up again. Trove names the failing request in the account's message,
so you can see which host it was.

## Watching a claim

Once you are signed in, **Run and watch** runs the claim on the container's screen and shows it to you live: the store
loads, your session is checked, the checkout is attempted. If it stops (Epic changes its checkout often) the browser is
held open on the page it stopped at, so you can read what the store actually showed rather than guessing from a
screenshot.

## It needs real Google Chrome

Playwright's bundled Chromium ships without H.264, HEVC and AAC while telling every site it is Chrome, and
Cloudflare's captcha probes for exactly those codecs. On the bundle the checkbox spins and resets forever, however
honestly you click it. The Docker image installs Chrome itself; on a desktop install, have Chrome installed or run
`playwright install chrome`. Trove picks it up on its own and logs which browser it drove.

## Store terms

Trove automates logins to stores you already have accounts with, on your own machine, for your own accounts. That can
breach a store's terms of service. It is your call to make, and the app is built to be quiet about it: polite
intervals, one attempt, no captcha solving, and no credential it could replay.
