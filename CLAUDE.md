# CLAUDE.md

This file provides guidance to Claude Code (claude.ai/code) when working with code in this repository.

**Status: v0.1.58. The loop is closed - a real game has been claimed.** On 20
Aug 2026, in the container, against a live Epic account: discovery found the
giveaway, the scheduler's run drove the checkout, Epic raised a captcha the
driven browser cannot pass, the person finished that one order in the un-driven
window, and Trove read the library and wrote the `claimed` row. Epic agrees the
game is owned. Everything the app is for has now run end to end at least once.

What that does *not* mean: it is one sample. The automatic finish is written
against that claim's log but has not been seen to fire, a second store has no
adapter, and nothing has run unattended for a week. See "What is verified and
what is not" below, and keep that section honest: it is the difference between
this file and a wish list.

Keep this file current. When you learn a store's quirk, a Playwright trap, or a
scheduling rule that is not obvious from the code, write it down here rather
than in a commit message.

## What this is

A self-hosted service that periodically signs in to the game stores the user
already has accounts with and claims the games that are temporarily free (the
weekly Epic giveaway, Prime Gaming's drops, GOG giveaways, occasional Steam
"free to keep" promotions, EA and Ubisoft freebies). It runs unattended on a
schedule, keeps a ledger of what it claimed, and has a web UI for adding
accounts, watching runs and handling the cases it could not finish alone.

Name: **Trove**. The folder is `Trove`, the app calls itself Trove, and the
mark is three stacked coins.

## The constraint the whole design turns on

**Store logins are hostile to automation, and the app must not fight that.**
Epic, Amazon and EA all use bot detection (hCaptcha / Arkose / device
fingerprinting) and will challenge a fresh login, a new IP, or a headless
browser. The app's answer is *not* to solve challenges. It is:

1. **Sessions, not logins.** Each account gets its own persistent browser
   profile (cookies, local storage, device fingerprint) and reuses it forever.
   A healthy account signs in once, by hand, and then never logs in again.
2. **A manual-attention queue.** When a run hits a captcha, a 2FA prompt, a
   "verify it's you" email or a changed login flow, it stops, screenshots the
   page, marks the account `needs attention` with the reason, and notifies. It
   never guesses, never retries in a loop, and never asks the user for a captcha
   solving service key.
3. **Human cadence.** Polite intervals (hours, not minutes), jitter, one store
   at a time per account. A claimer that hammers a store gets the user's account
   flagged, which is a far worse outcome than a missed free game.

Corollaries that must survive refactors: no captcha-solving integrations, no
credential sharing between accounts, no "solve 2FA for me" flows beyond an
optional user-supplied TOTP secret, and TOTP secrets are treated as secrets at
rest like everything else. Automating a store login can breach that store's
terms of service; the app is for the user's own accounts on their own machine,
and the README should say so plainly rather than pretending otherwise.

**API keys (0.1.36), and the line they may not cross.** Settings has an "API
keys" panel in the family's shape (Tally's, HomeLab Manager's): `trv_` + 32
random bytes, sent as `X-API-Key` or `Authorization: Bearer`, only the SHA-256
stored, the plaintext shown once in a dialog that holds it until the person
closes it, revoking is a timestamp so the last use stays visible. Scope is
`full` or `read_only` (every non-GET refused), fixed at creation. A key acts
through `auth.current_user`, which every router already depends on, so a new
endpoint gets key support - and scope enforcement - without remembering to.

**`auth.session_user` is the line.** Whatever its scope, a key gets a 403 with
a sentence from: issuing or listing keys (a key cannot mint keys or keep
itself alive), changing the password, revealing a stored game key, and `POST
/accounts/{id}/type` (typing stored sign-in details). Those are things a
person does while looking, which is the stored-credentials rule below carried
over to automation. A new endpoint that decrypts or reveals a secret takes
`session_user`, not `current_user`. The live view and screen WebSockets read
the session directly and stay cookie-only. `tools/api_key_sim.py` pins all of
it through the real app.

**The sign-in loop, and the cookie store (0.1.8).** A person signed in on the
container's screen, closed the window, and the session check reported them
signed out - and reopening the window showed them signed out too, forever.
The cause was the cookie store. Chrome on Linux encrypts the cookie database
with a key from the system keyring; a container has no keyring, so the key is
unstable between launches, and cookies written under one key are undecryptable
under the next. Playwright's *driven* browser already sidesteps this with
`--password-store=basic --use-mock-keychain` (deterministic, no keyring) - but
the *un-driven* sign-in window did not, so the session a person created by hand
was written with a keyring key the driven session-check (mock keychain) could
not read. Both browsers now carry those two flags via `browser.CONTAINER_ARGS`,
so the hand-made session survives the handoff to the run and survives a
restart. The smoke workflow proves a cookie persists across close-and-reopen
(`tools/cookie_persist.py`) and that the flags are on the un-driven window's
command line. Keep "Remember me" checked at sign-in too: without it Epic's auth
is a session cookie that no store can persist across a browser restart.

**A login that lasts until the browser closes (0.1.45).** That last sentence
was wrong as a rule: a session cookie *can* survive a restart, and three stores
need it to. Fanatical, Humble and IndieGala were all signed in by hand on
23 Nov 2026 and all read "signed out" at the check straight after. Their
profiles held **no login cookie at all** - only tracking and CSRF cookies -
and plain Chrome on copies agreed (Humble `{"status":"anonymous"}`, IndieGala
`userIsLogged = false`, Fanatical "Sign in"). Those stores sign a person in
with a *browser-session* cookie (IndieGala's login has no remember-me box at
all), and Chrome drops session cookies when it starts unless it is set to
"Continue where you left off". So the sign-in window had the session and the
run's Chrome threw it away on launch.

`QUIET_PREFS` now sets `session.restore_on_startup = 1`, and `quiet_profile`
(which runs before every launch, driven and un-driven) clears the saved tabs
in **both** `Default/Sessions` and `Default/Sessions_Encrypted` so the setting
keeps the cookies and restores no pages. Measured in the container on a
throwaway profile: as before, a session cookie is gone after the reopen; with
the setting it survives; with only `Sessions` cleared the restored tabs grew
by one per launch (three, four, five); with both cleared, three reopens kept
the cookie with one tab each. It is an ordinary Chrome setting and changes
nothing about any cookie. `tools/session_keep_sim.py` pins it. Accounts signed
in before 0.1.45 lost their session already and need one more sign-in.

**Ubisoft serves "signed out" first (0.1.45).** The same day's Ubisoft check
said signed out over a screenshot with the avatar in it. A fresh profile is
served `window.User.isLoggedIn: false`; the page then checks the Ubisoft
Connect session itself and reads `true` seconds later (14 s probe: `true`,
with the id). `ubisoft._read_user_settled` waits up to `SESSION_SETTLE_S` for
that, reading only.

**On stored store credentials (0.1.7).** An account *may* hold an encrypted
sign-in email, password and TOTP secret, and the rule about them is narrow
and must stay narrow: they are typed into the un-driven sign-in window on the
container's screen **when the person presses a button** (`POST
/api/accounts/{id}/type`, which refuses unless that account's own sign-in
window is open), the way a password manager types into a form. **No run, no
scheduler, no adapter may ever read them.** They exist so that, signing in
through a remote picture, the captcha is the only thing that needs a person
and a forty-character generated password is not typed key by key. A stored
password used to log in unattended would be the thing bot detection is
looking for, and it would undo the design; this is not that.

**Superseded in part by the automatic sign-in (0.1.46), at the owner's
request.** On 23 Nov 2026 the person whose accounts these are asked for
every account to work "without any of my input, even for login". So the
stored details now have exactly two readers: the type endpoint above, and
`runner.auto_signin` -> `autosignin.attempt`. The rules that keep the second
from being a password replayed on a schedule:

- It runs **only after a check has read the account as signed out**
  (`browser.SignedOut` from a run's health check, or `check_session`), which
  sets `Account.signed_out`; parked accounts are retried from the scheduler
  loop. At most one attempt per `autosignin.COOLDOWN_H` (12 h) per account.
- **It reads the form instead of typing blind.** Chrome is started with the
  warm session's launch (a DevTools port, no Playwright:
  `manager.bare_session`), and a page script tags the email, password, code,
  "Remember me" and submit elements before anything is typed - so GOG's two
  forms, Epic's email-first form and Steam's one-page form are all the same
  loop. Footer and newsletter email boxes are excluded; social sign-in
  buttons are never pressed; only a "remember me" checkbox is ever ticked.
- **It stops at anything a person must answer**: a visible captcha (an
  invisible reCAPTCHA badge is not one), a code it cannot produce (a stored
  TOTP secret it can), an error from the store. A refused password or an
  emailed code sets `auto_signin_paused`, which holds until a person signs in
  - a refused password tried twice is how an account gets locked, and each
  retry of an emailed-code login sends another email. It never answers a
  captcha; that rule is unchanged.
- The verdict is the adapter's own `health`, read afterwards by
  `check_session` in the driven browser. A successful sign-in pulls the next
  run to two minutes away.
- "Sign back in automatically" in Settings (`signin.automatic`, default on)
  turns it off. A person's own sign-in window closing never triggers it.

Two traps found building it, both measured with `tools/autosignin_sim.py`:
**a page Chrome considers hidden drops every DevTools mouse and key event**
(on a Windows desktop a covered window reads `visibilityState: hidden`; text
typed by `Input.insertText` still lands, so it looks like a key problem), so
the launch disables occlusion tracking on Windows only; and submitting is a
trusted click on the form's own button, with Enter only as the fallback.
IndieGala's login always carries a reCAPTCHA checkbox, so it will always stop
and ask.

**First live run, 23 Nov 2026, on the three accounts then signed out:**
IndieGala stopped at its reCAPTCHA checkbox (as expected). Humble's
identifier-first form went through and the password was accepted, then Humble
asked for an **emailed** security code, so it paused (an authenticator app on
Humble, with its secret stored in Trove, would let it finish). Fanatical's
`/account/login` showed the form for a moment between loading spinners; the
details went in and the form went away, but the store front still said "Sign
in" and `bsauth` stayed a 129-character anonymous token - so Fanatical did
not take it, silently, and why is not established. A submitted sign-in the
store does not take now pauses too (0.1.48), rather than repeating every 12 h.

**And Humble now signs in with no person (0.1.51), once its owner turned on
an authenticator app and stored the secret.** Three things had to be learned
from it, each from one live attempt: an empty code field seconds after the
code went in is the page still working, not a refusal (15 s, and only an
error message refuses); the form "going away" once can be the next step
loading, so it has to stay gone for two reads; and Humble's second step is
a chooser - "Send code to <email>" or "Use your Authenticator App (TOTP)" -
where the authenticator is pressed and the email code never is. The attempt
ends by loading the store's own page so the login host's handover can set
the store's session before Chrome closes.

**Fanatical's `/account/login` page is broken for every browser (0.1.52).**
Its sign-in component remounts about eight times a second - ~200 "Sign In -
Change template - login" tracking events in 25 s, identical on a fresh
profile, a copy of the account's, a copy with site storage cleared, and full
screen - so typed details are wiped before anything is sent, and the network
log of a full attempt shows **no login request at all**. That was the silent
failure. The header's "Sign in" button opens the same form as a pop-up that
mounts once. So Fanatical's `signin_url` is the store front, and adapters
may declare `signin_opener` (a regex for the store's own sign-in button),
which the automatic sign-in presses when it finds no form.

**With the pop-up working, Fanatical asks for a reCAPTCHA on every login
from here (measured 23 Nov 2026).** Its auth state lives in localStorage
`bsauth`; after both the automatic attempt and a person's own first try it
read `authenticated: false, challenge: {type: "reCaptcha", action: "LOGIN"}`
- the person had closed the window 30 s after the password, before
answering. Answered by hand, the session then held through a fresh driven
check. So Fanatical, like IndieGala, signs in by hand; when a sign-in "did
not work", read `bsauth` in the profile's `Local Storage/leveldb` before
anything else - it says whether a challenge was left open.

**And an Epic claim is one tap from the notification (0.1.53).** The
"finish the claim" message and its 48-hour reminder link to
`/accounts/<id>?finish=1` (`Notification.trove_query`), and the account page
opens the checkout window itself for that link - once, only while
`checkout_pending`, nothing holds the browser and a sign-in window can open,
and the parameter is dropped so a reload opens nothing.

**Closing a window must not lose the sign-in: SIGINT, never SIGTERM
(0.1.54).** IndieGala was signed in by hand, Done pressed 20 s later, and
the check read signed out with no login cookie in the profile at all. Measured
in the container on throwaway profiles (a local page setting one session and
one persistent cookie): **`terminate()` 5, 8 or 20 s after the page loaded
left neither cookie in the database** - only at 40 s, past Chrome's periodic
~30 s flush, did both survive - while **SIGINT or SIGHUP kept both every
time**, Chrome exiting in under a second. Ctrl+Shift+Q through xdotool did not
quit Chrome at all. So every Trove-initiated close (`close_local`, the
auto-finish watch, `_stop_process`) goes through `browser._ask_to_quit`
(SIGINT on POSIX, `terminate` on Windows) with a terminate fallback after
`QUIT_GRACE_S`. This very likely explains every "I signed in and pressed
Done, and it still says signed out" before it - the 0.1.24 note above that
"Chrome flushes its profile on SIGTERM" was wrong. Fanatical survived only
because its login lives in localStorage. `tools/close_keeps_cookies_sim.py`
pins it in container-smoke.

**IndieGala's first signed-in run recorded all eight freebies "already owned"
and claimed nothing (0.1.55).** The unverified `OWNED` list matched
`a[href*="/library"]`, and every freebie page's help text links to
`www.indiegala.com/library` twice. Read signed in on a copy of the profile,
before and after claiming: an unowned freebie's
`.developer-product-download-button-cont` holds `button
#loginBeforeAddToLibrary onclick="addToLibrary(...)"` "ADD TO LIBRARY"; an
owned one's holds only an icon link `a.developer-product-download-button-login
[href="https://www.indiegala.com/library"]` - **the same class as the
signed-out login button** (whose href is `#`), so `SIGNED_OUT` excludes a
library href (0.1.56) or an owned page would read signed out. `OWNED` is
scoped to the button container. The button's `addToLibrary` POSTs
`/developers/ajax/add-to-library/<uuid>/<slug>/freebies`, whose JSON
`status` is `ok` (added), `added` (already had it), `login` or an error; the
claim takes that reply as its verdict (`reply_verdict`). First real run after
the fix: all eight answered `ok` and were claimed. The eight false rows were deleted from the
live ledger so the next run claims them. **The general lesson: a loose
"owned" selector is not fail-safe** - `None` is, but a false `True` writes a
row that `_already_claimed` then honours forever. Ubisoft, Fanatical and
Humble's `OWNED` lists are the same kind of guess; read their first
`already_owned` rows with suspicion.

**An announced giveaway can be withdrawn (0.1.57).** Epic announced Alien:
Isolation for 19-26 Nov 2026 and then gave Mark of the Deep that week; the
announced row kept its window, so once the start passed Free now listed it
as unclaimed beside an account that had claimed everything there was. A
row is free now only once discovery has seen it free (`free_seen_at`); an
announcement shows only while its start is ahead and the store still lists
it (`ledger._not_ended`). Claim runs were never affected - they claim from
the live list only.

## Design

UI follows `../Design-Principles/STYLE-GUIDE.md` and uses its `tokens.css`;
**accent hue is 310** (orchid: `#AA85C5` dark, `#83609D` light). Hosted web app,
so `<html class="web">` for the one step up in size (§6.5). Never a raw hex in a
component.

310 was picked because it collides with no sibling. The hues actually in use,
read from the files rather than from the guide: Umber 68 (ochre), Tally 255
(`frontend/src/theme-tally.css`; its copied `tokens.css` still carries the
default 68, which is overridden and not what ships), HomeLab Manager **349.1**
(`frontend/static/tokens.css`, a crimson at chroma 0.221 — note the style
guide's §2.3 still *suggests* 160 sage-teal for it, which is stale), plus
Umber's shipped user accents Sage 124, Steel 258, Clay 20. 310 is a violet, far
enough from HomeLab's pink-red to read as a different app at a glance and 55°
off Tally's blue. It also stays clear of the semantic colours, which
matters here more than in the other apps: this app's screens are mostly *state*,
and `good` (sage) / `caution` (clay) / `critical` (muted red) are already spoken
for by claimed / needs attention / failed. The accent must never be used to mean
a status; it means selected, in hand, primary (§2.4).

Read the checklist in §16 of the style guide before the first screen ships, and
§17 before the README.

**One primary action per screen, and the rest behind a menu (0.1.33).** The
account page's header had grown to seven buttons - Finish the claim here, Sign
in here, Show the screen, Live view, Watch, Run and watch, Run now - and the
attention notice under it repeated three of them, so the same page offered
"Sign in here" and "Open a browser window" as if they were different things.
Seven buttons is not a rich interface; it is a page with no primary action,
which is what it was reported as ("it's not clear what I am supposed to do
here"). Now: one `btn-primary` chosen by what the account is actually doing,
in an order of urgency - a captcha waiting, a window already open, a checkout
to finish, a run to watch, a sign-in needed, otherwise Run now - and everything
else in `ui.ActionMenu`, where each entry keeps its label and gains the line
saying what it does that a crowded strip had no room for. Nothing was removed.
The notice explains; the header acts.

The same disease on the screen view's bar: seven controls in four shapes (a
filled button, three bare words, a lone arrow glyph, a paragraph), with nothing
saying that five of them were the same job. They are one bordered cluster under
the label "Type into the window" now, every item an icon and a word, ordered as
a login form is filled - the whole sequence, a rule, then the single keys - and
the finishing button is primary and pushed to the far end.

**`ScreenView` must not explain what it is showing.** Its bar carried a
paragraph saying the browser on the other side "has nothing attached to it: no
automation, no remote control, only you". True of the sign-in window; **false
of a watched run**, which is the same component showing a browser Playwright is
driving, and it said it in both. What a particular screen *is* belongs to the
dialog that opened it, so it is said once, in the subtitle, by the caller that
knows. The bar takes a render prop now (`footer(tools)`) so the page can lay
out the whole thing and still reach the clipboard, which only the component
holds.

**A Tailwind class that does not exist is silently nothing.** `rounded-control`,
`bg-raised` and `bg-sunk` were used in three places and are in no config: the
scale is *replaced* rather than extended (radii are `tight/ctl/tool/card/modal/
art`, and surfaces are `window/dock/chrome/popover/control`), so those three
compiled to nothing at all and the boxes had no fill and square corners. Nothing
warns. When a panel looks flat, check the class name against
`tailwind.config.js` before adjusting anything else.

Store marks in the interface are one component, `ui.StoreBadge`: simple-icons
path data (CC0), inlined - this app is self-hosted and fetches nothing from a
CDN - and monochrome through `currentColor`, never the brand colours, which
would collide with the semantic ones on pages that are mostly state. Prime
Gaming has no glyph in that set, so Amazon's mark stands in under the Prime
Gaming name. A store key with no mark falls back to the plain text badge, so
a new adapter renders without a frontend change.
Fanatical and IndieGala are not in simple-icons: Fanatical's mark is the
store's own pinned-tab SVG (one colour already, 16x16, even-odd), and
IndieGala's is its 32px favicon - a disc with "IG" cut out - redrawn as circles
and arcs. A mark may therefore carry its own `viewBox` and `evenOdd`.

**The README banner is the family's, not this app's** (§17.4): `docs/images/
banner.png` and `banner-paper.png`, the one fixed size every repository uses
(2400 x 500, `<picture>` at width 800), drawn by `Design-Principles/banner.py`
from `docs/brand/mark.svg` rendered to 512 px, not by `tools/brand_render.py`. Trove used
to ship a tight transparent lockup instead, which read as a stray image rather
than a banner. `tools/brand_render.py` composes both (and the icons and the OG
card) in real Chrome with the app's own Archivo. One trap: Chrome antialiases
text with subpixel coverage, so the wordmark came out with red and blue fringes
in it - colours from no palette, and wrong on any ground but the one they were
rendered against. The launch carries `--disable-lcd-text`; measured, the
worst per-pixel channel spread in the letters fell from 154 to 4.

## The stack

Follow Tally's shape, which is the house pattern for a hosted app in this
family: FastAPI + SQLAlchemy + SQLite on the backend, React + TypeScript +
Vite + Tailwind on the frontend, built into one Docker image where the API also
serves the built SPA. HomeLab Manager is the reference for the pieces Tally does
not have: the adapter registry, the background poller, Fernet-encrypted
credentials, single-user cookie auth with a bcrypt password.

Two additions neither sibling has, both now built:

- **Playwright (Python)**, one persistent context per account, profiles under
  `<DATA_DIR>/profiles/<id>-<slug>`. Headed by default; the container puts up an
  Xvfb display for it. **Driving real Google Chrome, not the bundled
  Chromium** - see "The browser has to be real Chrome" below, which is the most
  important paragraph in this file. `backend/app/browser.py` owns this, including the
  `asyncio.Lock` per account that stops a scheduled run and the live view
  opening the same profile at once. **Chromium corrupts a user-data directory
  two processes have open**, so every path to a profile goes through
  `manager.session()` and nothing else may launch a browser.
- **The interactive login path is a CDP screencast, not noVNC.**
  `backend/app/live.py` attaches a CDP session to the account's page,
  `Page.startScreencast` streams JPEG frames over a WebSocket, and
  `Input.dispatch*` sends clicks and keys back. The frontend half is
  `components/LiveBrowser.tsx`.

  It was chosen over noVNC because Playwright is already speaking CDP: no second
  process, no second port, no VNC password to get wrong, and the whole feature
  is two files. The costs are real and worth knowing: it is Chromium-only (the
  app already was), and it renders one tab rather than a desktop, so a store
  that opens a popup window would not be visible. Epic does not.

  Three traps, all commented where they happen:

  1. **Frames must be acknowledged.** Chromium sends exactly one more frame per
     `Page.screencastFrameAck`. Miss it and the live view shows a single still
     image forever. The ack happens *after* the frame is sent down the socket,
     which is also what makes the stream self-pacing.
  2. **Text goes through `Input.insertText`, never synthesised key events.**
     Reproducing a keydown faithfully means reproducing dead keys, AltGr, phone
     keyboards and paste. Only the keys with no text (Enter, Tab, Backspace,
     the arrows) are dispatched as keys. Verified with an umlaut and a tick.
  3. **The canvas needs somewhere to put the keyboard.** An off-screen textarea
     takes focus on click; `display: none` cannot hold focus and receives no
     keys.
  4. **The canvas element's box must equal the drawn bitmap.** A canvas is a
     replaced element, so `object-fit: contain` letterboxes the 1280x800 frame
     *inside* the element rather than resizing the element. The click mapping
     goes through `getBoundingClientRect()`, which is the element - bars
     included - so coordinates were offset by the bar and scaled by the wrong
     ratio.

     Measured on a 964x503 element drawing an 805x503 image: **0 px error at
     the horizontal centre, +/-84 px at the edges.** That is why it presented
     as "clicking works sometimes" rather than as an obvious fault, and why a
     challenge checkbox left of centre was unhittable while the middle of the
     page was fine. Use `max-h-full max-w-full` and let the intrinsic size do
     the scaling; the element box is then the drawn area and the mapping is
     exact. `scratchpad`-style measurement beats eyeballing it: the error is
     invisible until it is printed.
  5. **Acknowledging a frame immediately means rendering flat out.** Chromium
     sends one frame per `Page.screencastFrameAck`, so acking the instant a
     frame is sent asks for the next one at once, and a store page with a
     carousel renders as fast as the machine can. **Measured on the Epic store:
     113 frames a second and 7.7 MB/s, which is 62 Mbit/s.** On a LAN nobody
     notices; over the internet the frames queue in buffers and the picture
     falls further behind every second, which is what "huge delay" turns out to
     mean.

     The cap is the *acknowledgement*, not the send: hold it to
     `MIN_FRAME_INTERVAL_S` and the whole pipeline is bounded at its source,
     before a frame is ever encoded. Delaying the send instead would add
     latency to the picture on screen now, which is backwards. Re-measured
     after: 11 fps and 431 kB/s, eighteen times less traffic, and signing in
     feels the same. `live_max_fps`, `live_quality` and `live_max_width` are
     the knobs; raise them on a LAN.
  6. **Pointer moves must be coalesced.** A browser fires `pointermove` at 60
     to 120 Hz and each one became an `Input.dispatchMouseEvent` on the *same*
     CDP channel the frame acknowledgements use, so moving the mouse competed
     with the picture. Keep the newest and flush it on `requestAnimationFrame`;
     the intermediate positions describe a path nothing reads. A press or a
     release flushes the queued move first, so the button never lands at a
     stale position.
  7. **Frames go over the socket as binary.** Chromium hands them over base64,
     and forwarding that inside JSON kept the 33 % inflation plus a large
     string allocation per frame at both ends. Decode once on the server,
     `send_bytes`, and let the client use `createImageBitmap`, which decodes
     off the main thread. Control messages stay JSON and the client tells them
     apart by payload type.
  8. **Focus the keyboard sink with `preventScroll`.** Focusing an element
     scrolls it into view, and the off-screen textarea sat at `left: -9999px`,
     so a press could scroll its own container and move the canvas out from
     under the pointer between `pointerdown` and `pointerup`. It now lives at
     the container's origin at 1px with `pointer-events-none`, and is focused
     with `{ preventScroll: true }`.
  9. **A mouse move must not carry a button.** `MouseEvent.button` is `-1` on a
     move where nothing changed, and the first version looked that up in a table
     of button names with `left` as the default. Chromium derives `buttons` from
     `button` when the field is absent, so **every pointer movement arrived at
     the page as `mousemove buttons=1`** - the left button held down for the
     whole journey across the page - and the press then fired `selectstart`,
     because the renderer thought a text-selection drag was beginning. Measured
     by replaying both payload shapes against a page that logs its events.

     Send `buttons` explicitly from the DOM event, resolve a move with nothing
     held to `none`, and give a move `clickCount: 0`. A challenge that scores
     pointer behaviour is being shown a drag-then-click otherwise, which is the
     shape of a bot and not of a person.

## A challenge is not a broken session (0.1.33)

**Reported from a live install: Epic showed the driven browser Cloudflare's
"One more step - please complete a security check to continue", and the account
went round in a circle.** The run's health check saw the interstitial, filed the
account `needs_attention`, and the scheduler then skipped it forever. The person
did the only thing the page offered - sign in again, by hand, in the un-driven
window, successfully - and the check that followed opened the *driven* browser,
met the same interstitial and filed it again. Nothing they could do could clear
it, because the session was never what was refused.

Two mistakes, both fixed, and both worth stating as rules.

1. **Not every "security check" wants a person, so wait before saying one
   does.** `epic.health` read the page 1.5 s after it loaded and gave its
   verdict on that. Cloudflare's *managed* challenge usually runs itself,
   scores the browser and hands back to the store within a few seconds with
   nothing on it to click. `epic._wait_out_challenge` now watches for up to
   `CHALLENGE_SETTLE_S` (25 s) for either half of the store's own page to
   appear or the challenge markers to go away, and logs where it started and
   how long it took. It waits and looks; it never clicks, never types and
   never answers anything - a challenge that wants a person still gets one, it
   just has to prove it wants one by still being there at the end.

2. **A challenge that stays is `browser.StoreChallenged`, and it does not park
   the account.** This is exactly the 0.1.23 reasoning about a blocked
   checkout, arrived at from the other end. `needs_attention` means "every run
   will fail the same way until a person acts", which is true of a signed-out
   account and false of a challenged one: Cloudflare judges the browser and the
   address on the visit in front of it, so the next run may sail through - and
   *only another visit* can discover that. So `run_account` records the run as
   `attention` with the reason and the screenshot (`runner._note_status` writes
   those without touching `status`), leaves the account where it was, and lets
   the ordinary cadence carry on. One page load every few hours is polite by
   any measure. The notification goes out once per spell rather than once per
   run, because the second one says the same standing thing.

   `scheduler._unpark_challenged` is the one-time recovery for accounts an
   older build already parked, matched on the sentence those builds stored -
   the same shape as `_unpark_blocked_checkouts`, and for the same reason.
   `_check_health` also clears a stale reason off a healthy `ok` account now,
   which nothing did before: a challenge writes only the reason, so without
   that the page kept explaining a refusal that had since been sailed past.

**A store's own error is the same fact again (0.1.36): `browser.StoreUnavailable`**,
a `StoreChallenged` subclass, so it takes the same no-park path. Reported live:
GOG's sections API answered `500 Domain Not Found` for a while (GOG's outage;
200 again soon after), and the run's generic `except Exception` parked the
account and the page told the person to sign in. itch.io's `429 Too Many
Requests` page did it through `health`, which matched neither marker and said
"could not tell". Now `_do_run` turns a discovery 429 / 5xx / unreachable into
`StoreUnavailable` (any other 4xx still fails loudly - more likely a changed
endpoint), and each adapter's `health` checks the navigation's status **only
at the "could not tell" fallback**, after the challenge handling, because a
Cloudflare interstitial can itself arrive as a 503 and Epic must still wait it
out. A 403 is never a refusal here: that is how Cloudflare serves a challenge.
The 429 was very likely Trove's own: itch.io discovery fetched 20 sale pages
0.5 s apart and the browser then hit the same host. `POLITE_DELAY_S` is 3 s
now, and a 429 on a sale page stops the rest of that run's sale-page reads.
`_unpark_challenged` also frees accounts parked by the old wording
(`HTTPStatusError: Server error…` and friends).
**And the note comes off when the store answers (0.1.37).** A refusal writes
only the reason, and the usual clearer is the health check - which a run that
finds nothing free never reaches, so after 0.1.36 GOG's account ran fine and
still explained a 500 from October. `runner.discover` now clears any
`browser.is_refusal_note` reason on that store's accounts whenever the store
answers; claim runs and the housekeeping tick both go through it. Every
refusal sentence carries `REFUSAL_MARK`, which a challenge's sentence
deliberately does not: a store answering a plain request says nothing about
whether it will let the driven browser through.

`health` may therefore raise as well as return, and `adapters/base.py` says so.
GOG, itch.io and Prime raise it too - the classification is the same fact for
every store - but **only Epic waits**, because only Epic's challenge has been
seen here and inventing a wait loop for the other three would be writing
against a page nobody has looked at.

**Measured on the live install, 22-23 Nov 2026: Playwright being attached is
what keeps Cloudflare's check up, and the warm session is the answer (0.1.40).**
Every Epic run on 22 Nov logged the check still up at 25 s. Probes in the
container, on copies of the account's profile, from the same address:

- A *fresh* profile goes straight in under any driver.
- With the profile's own cookies, the managed check **passes by itself in 6-9 s
  when nothing Playwright is attached** - a Chrome with only a debugging port,
  even one sent `Page.navigate`, `Runtime.enable` and `Page.enable` over bare
  CDP - and **never** passes with Playwright attached (`launch_persistent_context`,
  `connect_over_cdp`, no viewport, no `--enable-automation`: all the same).
  Detaching Playwright after the check started does not rescue it.
- A measured oddity nobody has explained: `--remote-debugging-port=0` makes the
  check never pass while a fixed port number passes (five runs each way). So
  `_free_local_port` picks a real number and passes it.

So `BrowserManager.session(warm_url=...)` (Epic declares `warm_url`, the store
front) starts real Chrome as a plain subprocess with a fixed debugging port,
opens the store over bare CDP and waits up to `UNATTACHED_CHECK_S` for the
title to stop being a challenge (`_pass_check_unattached`, which only reads
`/json` - it clicks and answers nothing), and only then attaches Playwright
with `connect_over_cdp`. The check is passed by the browser being looked at,
not by anything Trove does. Without real Chrome it falls back to the old launch.

**0.1.38's cookie drop was wrong, and is gone.** It deleted `cf_clearance` /
`__cf_bm` and reloaded; the store front then rendered (run 790), but the
account read signed out and was parked - and the Epic session itself did not
survive it. Measured 23 Nov: a fresh sign-in, snapshotted while the window was
still open, is **authenticated after a plain Chrome restart** (`/id/api/account`
answers the account) and reads **signed in** through the 0.1.40 path; the same
sign-in left to 0.1.39's post-sign-in check came back with every Epic cookie
rewritten and `/id/api/account` answering "You are not authenticated". Do not
reintroduce a cookie drop. `tools/cloudflare_cookie_sim.py` pins that health
reports a stuck check once and touches no cookie.

When snapshotting a live profile for a probe: Chrome flushes cookies about every
30 s, so a copy taken seconds after a sign-in does not contain it.

**And the sign-in window opened on the wrong door (0.1.39).** The person
signed in, and the check still read "signed out": the profile held a fresh
`EPIC_SSO`/`EPIC_SSO_RM`, but no store cookie newer than August. `signin_url`
was Epic's generic `www.epicgames.com/id/login`, which signs a person in to
Epic and stops; the store then has to pick the session up silently, and Epic's
sign-in now answers that pickup with a "Welcome back, <name>" chooser that
wants a click (`/id/login/switch-account`). Measured with Playwright **and**
with bare CDP on copies of the profile: identical, so it is the profile's
state and not the driver. The window now opens the store's own "Sign in"
(`store.epicgames.com/login?state=%2Fen-US%2F`, read off the live button),
which goes through Epic's sign-in for the store - the chooser click made by
the person, in the window Epic trusts - and comes back to the store with its
session set.

**Before reaching for a different driver, run that probe.** A sibling project
(Free-Games-Claimer-Remaster) moved from Playwright to nodriver; the measurement
above says why that helps it - nodriver is bare CDP - and the warm session takes
the same benefit for the one step it matters for without changing drivers.

## The browser has to be real Chrome

**Playwright's bundled Chromium cannot get past Cloudflare's interactive
challenge, and no amount of input fidelity changes that.** This cost a session
to find and is the single most important thing in this file.

The symptom: a person clicks "Verify you are human" in the live view, the
widget says "Verifying...", and ten seconds later the checkbox comes back
unticked. Forever. The click is not the problem - it plainly registers.

The cause was visible in the browser console all along:

```
Failed to parse audio contentType: audio/mp4; codecs=mp4a.40.2
Failed to parse video contentType: video/mp4; codecs=avc1.42E01E
Failed to parse video contentType: video/mp4; codecs=hev1.1.6.L93.B0
```

Turnstile probes for the proprietary codecs. Measured side by side:

| | bundled Chromium | real Chrome |
|---|---|---|
| user-agent claims | `Chrome/131.0.6778.33` | `Chrome/151.0.0.0` |
| `userAgentData.brands` | Chromium, Not_A Brand | **Google Chrome**, Chromium |
| H.264 / HEVC / AAC | **no, to all of them** | probably |

A browser that says it is Chrome and cannot play what Chrome plays is not
Chrome, and that contradiction cannot be patched over from inside the page.
So `config.browser_channel` defaults to `auto`, `browser.resolve_channel()`
tries `chrome` first and falls back to the bundle with a loud warning, and the
Dockerfile runs `playwright install chrome`. With Chrome, the same machine and
the same address that had been challenged repeatedly went straight into the
store with no interstitial at all.

**Two traps that come with it.**

1. **`--user-data-dir` must be absolute.** Real Chrome *refuses* a relative
   one: it puts up a modal saying it cannot read and write its own data
   directory and then hangs, which Playwright reports only as a launch
   timeout. `DATA_DIR` defaults to `./data` on Windows, so this bites
   immediately. `settings.profiles_path` resolves, and `session()` resolves
   again before launching.
2. **Do not chase this with stealth patches.** The fix was to stop lying about
   which browser it is, which is the same principle as everything else here:
   remove the signal, never forge one.

**And real Chrome was still not enough.** With Chrome the codec probes pass and
the store loads with no interstitial, but where Cloudflare *does* decide to run
an interactive challenge, the live view still cannot answer it: the next thing
the widget complained about was `No available adapters.` (WebGPU), and behind
that there is always another signal, because `cdpDetected` is `true` and a
screencast cannot exist without the protocol attached. That is structural. Two
sessions were spent proving it one fingerprint at a time; do not spend a third.

## Signing in without any automation at all

The live view is a **fallback**, not the main way in. It cannot be the main way
in, because streaming a page requires the DevTools protocol, a page can tell the
protocol is attached, and a challenge that has decided a browser is automated
will not accept an answer from it however honestly a person clicks.

So `POST /api/accounts/{id}/sign-in-here` opens the account's profile in an
**ordinary browser window with nothing attached to it**. `browser.launch_detached`
starts Chrome as a plain subprocess and Trove then has no connection to it at
all. Verified by reading the process's own command line back from Windows:

```
chrome.exe "--user-data-dir=<absolute profile>" --no-first-run --no-default-browser-check <url>
```

No `--enable-automation`, no `--remote-debugging-port` or `-pipe`, no
`--headless`, and no `--disable-blink-features` because there is nothing to
hide. It is a person using Chrome on their own computer, which is exactly what
it is. When they close the window the process exits, the per-account lock is
released, and the profile holds the session every later run reuses.

Rules that keep it honest:

- It takes **the same lock** every other path takes (`manager.open_local`), so a
  scheduled run cannot open the profile while somebody is signing in to it. Two
  Chromiums sharing a user-data directory corrupt it.
- The window is **detached**, so restarting Trove does not kill a half-finished
  sign-in.
- `GET /api/accounts/{id}/can-sign-in-here` answers whether this is possible at
  all - headless mode, no Chrome, or no `DISPLAY` all mean no - so the interface
  can offer the live view instead rather than a button that cannot work.
- In a container there is no screen, so the live view really is the only option
  there, and it is worth saying plainly that a captcha may be unanswerable in
  that deployment. The honest workaround is to sign in on a desktop and copy the
  profile directory across.

## What Docker can and cannot do

Trove runs in a container, and since the screen view landed **the first
sign-in can happen there too** - on the container's own display, through a
browser with nothing attached to it. Whether the store then lets that browser
in depends on things Trove does not control, chiefly the address, so the
profile-copy path below is still the fallback.

Works in the container: discovery, the scheduler, the ledger, notifications,
the whole interface, and claim runs on an account whose session is already
good. That is the unattended half, which is most of the app's life.

**"Sign in here" in a container goes through the screen view.** The entrypoint
puts `x11vnc` on the Xvfb display (`VNC_ADDRESS=127.0.0.1:5900`, localhost,
no password), `routers/screen.py` bridges Trove's own authenticated WebSocket
`/api/screen` to that port byte-for-byte, and `components/ScreenView.tsx` is
noVNC's RFB client drawing it. `sign-in-here` then does exactly what it does
on a desktop - `launch_detached`, a plain Chrome subprocess with no CDP and no
automation flags - on `DISPLAY=:99`, and the person works it through the
screen. `can-sign-in-here` answers `via: "desktop" | "screen"` so the
interface knows whether to expect a window or to open the screen dialog.
`close-sign-in` terminates that Chrome politely, because the screen has no
window manager and there may be nothing to click. The smoke workflow opens
and closes one and reads its command line back: no `--remote-debugging`, no
`--enable-automation`, no `--headless`. The window opens `--start-fullscreen`
(F11, not kiosk) so the small picture is all page and the address bar and
the `--no-sandbox` infobar are out of the way.

**Watching a run** (0.1.9). A claim run is headed on the same Xvfb display the
screen view streams, so "Run and watch" (`POST /run?watch=true`) opens the
screen view and the person sees the run happen: the store loads, the session
is checked, the checkout is tried. A watched run **holds the browser open**
when it finishes or fails - `runner._hold_open_for_watch`, inside the
`manager.session` block so the window does not close - until Done
(`/stop-watching`, `runner.release_watch`) or a 300 s cap. That is what makes
the checkout fixable: it is the one part no test can reach, and now a person
can read the exact page Epic showed rather than a screenshot after the fact.
The stop is sticky (`_watch_stop`) so a Done pressed before the hold starts is
not lost. Outside watch mode none of this runs.

**Interactive captchas at checkout (hCaptcha / Talon).** Epic can raise an
image hCaptcha the instant "Add to library" is pressed, and its iframe covers
the button - which made the naive click loop for 45 s and die with a raw
`TimeoutError`. The rule is unchanged and absolute: **Trove never solves a
captcha.** What it does now: the checkout click is captcha-aware (`epic._click`), so a
blocked click is recognised as a challenge rather than hammered. **Every run -
watched or scheduled - gets a `runner._CaptchaWaiter`** (handed to
`adapter.claim` as the `ChallengeWaiter`), so a captcha pauses the run for up to
`CAPTCHA_WAIT_MAX_S` (5 min) with the browser held open on the container's
screen rather than failing outright, and the person solves the hCaptcha there;
the moment it clears the claim resumes on its own. They reach it by **jumping
into the run in progress** - the account page's "Watch" / "Solve the captcha"
button opens the screen view on the live run without starting another (observe
mode: closing it does not stop the run). `waiting_for_captcha` on the account
read drives that button and the banner, and a notification goes out when the
pause begins - **with a screenshot of the captcha attached** (`Notification.
image_path`, uploaded to Discord as a multipart file because Discord fetches
URLs from its own side and cannot see a local one; context, not a puzzle to
solve). If nobody comes, the wait times out to `NeedsAttention` as before.

**Superseded for Epic (0.1.19):** the paragraph above describes the general
captcha-pause the `_CaptchaWaiter` provides, and it is how the app *tried* to
answer Epic's checkout captcha - a solve on the driven screen. That solve is now
proven not to work (`confirm-order` returns `epic.error.captcha.challenge.failed`;
see below), so `epic._handle_challenge` no longer waits on the waiter: it raises
`CheckoutBlocked` and the person finishes in the un-driven window instead. The
waiter machinery stays in `runner.py` for any future store where a driven solve
might work, but Epic does not use it, so `waiting_for_captcha` and the "Solve
the captcha" jump-in button do not light up for Epic.

**Talon does NOT accept a human solve in the driven browser. Proven, and it
settles the open question (0.1.19).** A person solved Epic's checkout captcha in
a watched run - shown over **VNC (pixels off the X server), not a screencast**,
so during the solve Playwright is doing nothing over CDP and the page's
automation tells (`navigator.webdriver` false, no `Runtime.enable` console leak
on Chrome 151) are quiet. It made no difference. The order request that follows
the solve returns, measured from a real account:

```
POST https://payment-website-pci.ol.epicgames.com/v2/purchase/confirm-order
  -> HTTP 400   captcha-token-in-request=True
  {"errorCode":"epic.error.captcha.challenge.failed", ...}
```

The token **was** attached (the solve produced one); Epic rejected it. `400`,
not `403` - the browser is not blocked outright, its *captcha solve* is refused,
because Talon scored the environment as automated. `cdpDetected` is true and a
run cannot exist without CDP attached, so this is structural, exactly as the
live view's version of it was. A human solve in the driven browser is a dead
end for checkout; do not try to make it pass, and do not confuse the `400`
(solve refused) with a `403` (would be a hard block).

**And the captcha is not caused by Playwright, unlike Cloudflare's check
(measured 23 Nov 2026).** After the warm session got Epic past Cloudflare, one
checkout of "Mark of the Deep" was driven entirely over bare CDP on a copy of a
freshly signed-in profile - no Playwright anywhere, trusted
`Input.dispatchMouseEvent` clicks on "Add to library" and "I accept", nothing
else - and Talon still put up an **interactive image hCaptcha** ("Click the
flower the bee never lands on"). The plain un-driven window got one too in
August. So Epic asks a person for every checkout from this setup, whatever
the driver; it is a risk decision about the order, not a tell to remove. An
unattended Epic claim would mean solving that puzzle, which this app does not
do. "Finish the claim here" is the permanent shape of an Epic claim, not a
workaround; the work worth doing is making that one step cheap.

**Superseded the next day: Playwright IS what raises the checkout captcha
(measured 24 Nov 2026, 0.1.58).** The paragraph above rests on one bare-CDP
checkout of that week's giveaway. Repeated properly - in the live container,
on a copy of the account's profile, software GL and all, on permanently free
games (same Talon flow, `checkout_free_prod`, same hCaptcha site key
`86194cdd-…`) - the result is the opposite, and it replicates:

| Driver, same container, same profile | Result |
|---|---|
| Bare DevTools socket (`tools/epic_checkout_probe.py`), Firestone | order completed, no captcha |
| Bare, with `Network.enable` and auto-attach to every frame, Fishing Planet | `getcaptcha` answered silently, `confirm-order` -> `"status":"COMPLETED"` |
| Trove's run path (warm session, then Playwright attached), Metalstorm | interactive hCaptcha ("Click on the square"), twice |
| Bare again, Metalstorm, one minute later | completed, no captcha |
| `claim_unattached` (below), World of Warships | claimed |
| Playwright session (health, `is_owned`), closed, then `claim_unattached`, SMITE 2 | claimed |

Five of five bare, two of two attached, interleaved, so it is not the hour or
the address. The container is not what Epic objects to either: llvmpipe,
SwiftShader WebGPU, no media devices, no speech voices, and hCaptcha still
passed without showing anything. The community reading (free-games-claimer
#483: "captcha in Docker is the GPU") does not hold here.

So Epic's order is placed with nothing attached (`adapters/epic.claim_unattached`,
over `barecdp.py`). `BaseAdapter.unattached_checkout` makes the runner do
everything else in the usual session - health, ownership, an add-on's
prerequisite - collect the orders (`runner._Deferred`), **close that session**,
and place them in a `manager.bare_session` (`runner._place_unattached`): a new
Chrome process Playwright never touched, the same launch the automatic sign-in
uses. The bare checkout has the same phases as `_drive_checkout` (the order
button once, a consent whenever it appears, never the order button again),
enables no CDP domain, and takes its verdict from the store, not a banner. A
captcha that appears anyway is still `CheckoutBlocked` and still a person's:
nothing about "never answer one" changed. Without real Chrome the run falls
back to the attached `claim`. `tools/unattached_checkout_sim.py` pins it.

Things learned on the way, all measured the same day:

- **The store's own ownership answer** is `POST
  store.epicgames.com/proxy/api/purchase/offer-entitlements` with
  `{"offers":[{"offerId","sandboxId"}]}` and the header `x-csrf-token` set to
  the whole (URL-decoded) `egs-csrf` cookie: `OWNED`, `AVAILABLE` or
  `MISSING_PREREQUISITES` (an add-on whose game is missing, with the item ids).
  Without the header it is a 403 "CSRF token verification failed". The bare
  checkout uses it before pressing anything and as the verdict afterwards.
  `is_owned` (the Playwright page read) answered `None` for SMITE 2 where this
  answered plainly; moving `is_owned` and the DLC prerequisite onto it is the
  obvious next step and has not been done.
- **The checkout page offers "Add to library" for a game the account already
  owns** (Shop Titans, owned, still showed the button). The page is not an
  ownership check.
- **"Get" on a product page is no longer a checkout for a permanently free
  game.** It posts `…/proxy/api/purchase/quick-purchase` with `{"country",
  "lineOffers":[{"offerId","namespace"}],"salesChannel":"Windows-Store-EGSWebV2"}`
  and answers `{"quickPurchaseStatus":"SUCCESS","transactionId"}` - no Talon,
  no captcha frame, then a "FINAL STEP: is Epic Games Launcher installed?"
  dialog (which can carry an unticked "share your email with <publisher>"
  box; never tick it). Seen on two demos and three free-to-play games, on the
  desktop and in the container. **Whether the weekly giveaway's "Get" takes
  that route is not known** - a discounted-to-zero game may still open the
  checkout. Trove presses buttons; it does not call that endpoint itself for
  an offer whose own page would not.
- A finished bare checkout **empties the page** (no buttons, no text) rather
  than showing a thank-you - the "black screen" of the un-driven window, seen
  from inside.
- The probes claimed eight free items into the account along the way (two
  demos, Crosshair V2, Hone, Shop Titans, Firestone, Fishing Planet,
  Metalstorm, World of Warships, SMITE 2). Firestone was one of the 26 Nov
  giveaways and is free to play anyway.

**So the fallback CLAUDE.md reserved is now built: finish the checkout in the
un-driven window.** When Epic raises a captcha at checkout, `epic._handle_challenge`
no longer waits for a driven solve (`_CaptchaWaiter`, now unused by Epic) - it
raises `browser.CheckoutBlocked`, a `NeedsAttention` subclass carrying the
offer's id. The runner records `account.checkout_offer` and the account page
shows a primary **"Finish the claim here"** button.

**A blocked checkout does not park the account (0.1.23).** It used to be filed
`needs_attention`, which the scheduler skips forever - so one missed captcha
week silently parked the account for every future giveaway, since nothing that
could clear the flag ever ran. `needs_attention` is right for a broken session
(every run would fail the same way) and wrong for one stuck offer on a healthy
one. Now the account stays `ok` with the reason riding on `status_reason`,
later runs still check ownership (a copy finished by hand, or bought outright,
is recorded `already_owned` and clears the marker) but **never re-drive the
blocked checkout** - Epic refuses a captcha solve in this browser, measured, so
re-driving every few hours would be a stream of failed challenges, the one
pattern the app exists to avoid. The housekeeping tick (below) sweeps the
pending checkouts: a giveaway that ends unfinished gets a `failed` ledger row
with no run (nothing was attempted; the clock won) and the marker comes off,
and inside the last 48 hours one reminder goes out, stamped in
`checkout_reminded_at` so a restart cannot repeat it. Scheduler start unparks
accounts older builds left stuck this way. That button (`POST /api/accounts/{id}/finish-claim`) opens the
account's profile in the **same un-driven window as sign-in** (`manager.open_local`,
holder "a sign-in window", no CDP), only pointed at the offer's
`/purchase?offers=…` page via `adapter.checkout_url`. The person presses "Add
to library", answers the captcha and accepts *in the browser Epic's captcha
already trusts*, and closes the window. `runner.verify_checkout` then asks the
store whether it worked (one `is_owned` load, no assuming), writes a `claimed`
ledger row and clears `checkout_offer` if so, or leaves the button in place to
retry if not. On a desktop the window is in front of the person; in a container
it is on the Xvfb and they work it through the screen view - the exact machinery
sign-in already uses, copy aside. `checkout_pending` on the account read drives
the button.

**And it works. A real game was claimed this way, 20 Aug 2026 (0.1.19).** The
run stopped at the captcha as designed, "Finish the claim here" opened the
un-driven window on the checkout, the person pressed "Add to library" and
accepted, `verify_checkout` then read the library and wrote a `claimed` row -
and Epic's own account confirms it. **That is the last unproven step of the
whole app closed:** discovery -> schedule -> session -> checkout -> ledger has
now run end to end against a live store, in a container, from the first free
game to the row in the table. The design's central claim - sessions not logins,
a person for the one step that needs one, never a solved captcha - holds.

**The finish is a black screen, and that is Epic closing its own window.** The
one confusing part of that first claim: after "I accept" the screen went black
and stayed black. Measured from the log, Chrome was *still running* at that
point (`close-sign-in` returned 204, so there was a live process to terminate),
so what had gone was the window, not the browser - and an Xvfb with no window
manager and no window on it is simply black. The order had already succeeded.
So `open_local(auto_finish=True)` now watches the display for exactly that:
`keyboard.window_titles` asks the X server (a window property, nothing attached
to the browser) every two seconds, and once the browser has had **no** visible
window for `BLANK_POLLS_BEFORE_FINISH` polls running - having had one earlier,
so a slow start is never mistaken for a finish - Trove closes the window itself
and runs the same verification pressing Done would. It also logs each change in
what is on the screen, so if a future store leaves something else behind, the
next session reads what it was instead of guessing. Pressing Done still works
and is still the honest fallback.

**The checkout is a phase-aware loop (`epic._drive_checkout`).** Epic
interleaves the steps differently per title and a captcha can land between any
two, and a real trap surfaced against a live account: **the add-to-library
button lingers on the page behind the "Right of Withdrawal" dialog while the
order is processing.** A loop that clicks "whatever is next" clicked it a
*second* time, racing the first order, and Epic answered with "An error occurred
while trying to process your request." So the loop now has phases: in `start`
it clicks the add-to-library button *once* (`PLACE_ORDER`); a consent dialog
(`ACCEPT` - "I accept", dialog-scoped so it never hits the "Cancel" beside it)
is answered whenever it appears; and once the order is placed it **never touches
the add-to-library button again** - it only answers a dialog, surfaces an
`ERROR` toast as `NeedsAttention` (with a screenshot), or waits for
`CONFIRMED`/`OWNED`. `tools/checkout_sim.py` proves both branches: a no-captcha
checkout clicks the order button exactly once even while it lingers in a
"processing" state, and a checkout captcha raises `CheckoutBlocked` (naming the
offer) rather than hammering the button or reporting a false claim. The captcha
and the "I accept" step are seen against a real account; a confirmed end-to-end
claim is still to be reported - now via the un-driven window (above), since the
driven checkout cannot pass Epic's captcha.

**The checkout is the live-fix surface.** `adapters/epic.PLACE_ORDER` (and
AGREEMENT, CONFIRMED, OWNED) are a deliberately long list of selectors because
Epic renames the order button constantly; when a claim stops with "could not
find the button that places the order", watch a run, read the real label off
the screen, and add it there. The claim now logs each checkout step, so the
container log narrates it too.

**Chrome's own pop-ups are turned off, because they land on the click**
(0.1.24). The save-password bubble appears the instant a sign-in succeeds -
over whatever the store puts up next, which is usually the 2FA prompt - and the
"password found in a data breach" dialog is modal. On a display with **no
window manager** neither can be dragged aside. Two mechanisms, one per
platform, and neither is visible to the page: `docker/chrome-policy.json` is an
enterprise policy the image drops in `/etc/opt/chrome/policies/managed/`, which
covers **both** browsers and needs no flags (the `--no-sandbox` infobar was
already suppressed this way); and `browser.quiet_profile` writes the same
settings into the profile's own preferences, which is the only route on a
desktop, since a machine-wide policy is not this app's to install. It merges
rather than overwrites, writes atomically, and swallows every error - a profile
is a session that cost a person and a captcha, and losing one to a preferences
write would be far worse than a bubble.

**The handover after a sign-in window closes is a wait, not a sleep** (0.1.24).
It used to be `sleep(3)`, a guess at how long Chrome takes to finish. Chrome's
exit is not instant after the process is gone: the network service flushes the
cookie database on the way out, and the session the person just made is in that
flush. Open the profile too early and the check reads the cookies as they were
*before* the sign-in and reports a freshly signed-in account as signed out -
and signing in again then "works", because by then the first Chrome has
finished. `browser.wait_for_profile_release` waits for that, and **the first version of
it was wrong in a way worth recording**, because the wrong idea is the obvious
one: it waited for `SingletonLock` to disappear, on the reasoning that Chrome
removes it when it lets go. Chrome removes it when it shuts down *through its
own UI*. It does **not** when it is terminated - which is how Trove closes
every window it opens - so the file is always left behind and the wait always
ran to its timeout. Measured in the container by the smoke workflow: Chrome
exited 0, the lock was released, and the check that should have followed sat
for the full timeout instead.

So the test is Chrome's own: the lock is a symlink named `<hostname>-<pid>`,
and it is **stale when that pid is gone** (`_lock_owner_alive`, `os.kill(pid,
0)`). Anything unreadable - no symlink, no pid in the name, a platform with no
`SingletonLock` - counts as not held, which is the direction that cannot block
a sign-in forever. Two traps in eight lines: `Path.exists()` **follows** the
symlink, finds no target and answers False for a lock that is very much there
(it takes `os.path.lexists`), and `os.kill(pid, 0)` raises `PermissionError`
for a process owned by somebody else, which means alive, not absent.

In the ordinary case the caller has already waited for the process to exit, so
this returns after `PROFILE_SETTLE_S` alone - the flush window, which is the
part that was too short at three seconds. The loop is only for a Chrome
somebody else started.

**Typing into that window** is `keyboard.py`: `xdotool type --file -` through
the X server (XTEST) into the focused window, which on that screen is the
un-driven Chrome; the text goes on stdin, never argv. `POST
/api/accounts/{id}/type` with `email | password | code | enter | tab` types
the stored detail (the TOTP code is computed in `crypto.totp_code`, RFC 6238,
checked against the RFC's vectors) and the screen view has a button per
item. It works only while that account's sign-in window holds the profile and
only where there is a DISPLAY and xdotool, which is the container.

**"Sign in for me" is the adapter's sequence, not one flow for every store
(0.1.24).** The button types the stored details in, waits a beat and types
again - blind, because the window it types into has nothing attached to it,
which is the whole point of that window. So the *order* is a fact about the
store's own login form, and it was written against Epic's: email, Enter,
wait, password, Enter. Epic asks for the email first and only renders the
password field after Continue. **Steam does not** - username and password sit
on one page with a "Remember me" checkbox - so that Enter submitted the form
with an empty password. A failed login attempt, then a password typed into
whatever had focus, then a second failed attempt: three things this app exists
to avoid, on the one account it must not get locked.

The sequence now lives on the adapter (`base.SignInStep`,
`BaseAdapter.sign_in_sequence`) and rides out on `can-sign-in-here`, which
already knows the account's store. Two rules keep it honest:

- **Empty is the default, and empty hides the button.** A sequence is a claim
  about a page nobody can see while it runs; guessing one is how you get a
  lockout. The one-at-a-time Email / Password / Code buttons still work
  everywhere, because the person clicks the field first and Trove only types.
  **Amazon is the one store still empty**, and its adapter says so where the
  sequence would go, and says what to observe.

**A store has more than one form, and Trove cannot tell which is up.** GOG
shows a first-time visitor email + password, and a browser it remembers the
account's avatar, name and a *single* password field with "Change account"
underneath - both screenshotted, 25 Aug 2026. The second is the common case
here, because a profile is reused forever. Typing the first form's steps into
it puts the email address in the password box and submits: a failed login whose
password is an email address, which is the shape of credential stuffing rather
than of a person.

Detecting which is on screen would mean reading the page, and the window has
nothing attached to it - which is the whole reason the store's captcha accepts
it. So `sign_in_forms` is a *list* of shapes, each a button, and **the person
presses the one they can see**. That is the same division of labour as the rest
of the app: the automation stops where a person is already looking, and does
not guess.

**The four forms that have been looked at (25 Aug 2026, screenshots):**

| Store | Shape | Sequence |
|---|---|---|
| Epic | email-first; the password field does not exist until Continue | email, **enter**, wait 3 s, password, enter |
| Steam | username + password on one page, "Remember me" | email, **tab**, password, enter |
| itch.io | "Username or email" + password on one page, no remember-me | email, **tab**, password, enter |
| GOG (first time) | a *dialog*: Google/Steam/Discord/Xbox buttons, then email + password | email, **tab**, password, enter |
| GOG (remembered) | avatar, name, address, one password field, "Change account" | password, enter |

Epic is the odd one out, and it is the one the original hardcoded sequence was
written against - which is exactly how it came to type an Enter into three
other stores' half-filled forms.

**Two things the GOG entry records that the table cannot.** Its log-in is a
dialog with four sign-in buttons stacked above the fields, so nothing measured
says where focus lands when it opens - hence the note asking for a click on the
Email field first, which is also why Steam and itch.io carry that line (only
Epic's autofocus is measured). And GOG asks for a security code *after* the
password which is **emailed, not generated**: the stored TOTP secret cannot
produce it, so the sequence stops at the password and the Code button must
never be pointed at that field. The person reads their mail, types the code on
the screen and presses Continue.
- **`sign_in_note` carries what the sequence cannot do.** It cannot tick a
  checkbox, and an unticked "Remember me" is a session cookie that no profile
  survives a restart with - the 0.1.8 bug, arrived at from the other end. The
  note is shown in the dialog subtitle, not a tooltip, because it has to be
  read before the sign-in rather than discovered after it.

`SignInStep.__post_init__` rejects an action the type endpoint cannot type, so
a typo is an import error rather than a 422 in the middle of a half-filled
login form.

Why VNC here when the live view was deliberately *not* VNC: the live view's
objection to noVNC was a second process for a picture CDP already provided.
The screen view exists for the opposite reason - to show a browser that has
**no** CDP on it, which a screencast by definition cannot. They are not two
ways of doing one thing; the live view is a tab over the protocol, the screen
is pixels off the X server. `settings.has_visible_desktop` still answers "is
there a screen in front of the person" and is still false in a container;
`settings.has_screen_view` is the new, separate question.

**The browser in the container has a GPU now, a software one.** Under Xvfb
with no GPU, Chrome turns WebGL off and reports no WebGPU adapter, and `No
available adapters.` is the exact line a Cloudflare challenge logged in the
live view before refusing every answer. A browser whose user-agent says desktop
Chrome and whose WebGL does not exist is the same kind of contradiction as the
codec one. The image installs Mesa (`libgl1-mesa-dri` for llvmpipe,
`mesa-vulkan-drivers` for lavapipe), Xvfb runs with `+extension GLX`, and
`browser.CONTAINER_ARGS` adds `--ignore-gpu-blocklist --enable-unsafe-webgpu`
to both the driven browser and the un-driven window. This is restoring a
capability the browser is supposed to have, not forging a signal - the same
principle as driving real Chrome. Measured in the container by the smoke
workflow: WebGL renderer `ANGLE (Mesa, llvmpipe (LLVM 20.1.2 256 bits),
OpenGL 4.5)`, WebGPU adapter `google / swiftshader`, H.264 and AAC `probably`,
HEVC empty (Linux Chrome has no HEVC; that is normal and not a tell).

**`python -m app.diagnose` is how any of this gets checked.** It launches a
throwaway profile exactly the way a run does and prints what a page sees:
brands, codecs, WebGL, WebGPU, focus, screen, and whether the Runtime-domain
console leak fires. `GET /api/diagnostics/browser` is the same thing behind
the "Check the browser" button in Settings. Run it before trusting any claim
about the browser, and put its output in this file rather than an impression.
One measured fact from it already: **the classic CDP tell - an Error `stack`
getter firing on `console.debug` while Runtime is enabled - does not fire on
Chrome 151**, with `Runtime.enable` sent explicitly, for any console method.
That specific leak is gone from current Chrome; it does not follow that CDP
is undetectable, and the un-driven window stays the way in.

- **The live view works but may not be enough.** It can render a captcha and
  take clicks, and for a store that only wants a password that is fine. For an
  interactive Cloudflare challenge it is not, for the reasons in the two
  sections above.
- **The address matters more than anything Trove does.** A VPS or cloud
  address is challenged far more readily than a home one, and no browser
  change fixes that. If the container lives on a datacenter address, route its
  egress through a residential connection (a Tailscale exit node at home, a
  WireGuard tunnel) or run it at home. `BROWSER_PROXY` (`socks5://host:port`)
  is the in-app version of that: it is applied to the driven browser *and* to
  the un-driven sign-in window, so the session is made and reused from one
  address - a session created at home and replayed from a datacenter is
  itself a signal. An SSH `-D` tunnel back to a home machine is the cheapest
  way to get one.

**The fallback is still to sign in on a desktop and carry the profile over.**
A profile is an ordinary directory:

```
<DATA_DIR>/profiles/<id>-<slug>/
```

Copy that directory into the container's volume at the same path, then press
"Check again" on the account. `runner.check_session` asks the store rather than
assuming, so a profile that did not survive the trip says so instead of being
trusted. The id in the directory name must match the account's, which is why
the name is never re-derived from a renamed label.

Three container-specific things that are easy to get wrong, all now handled:

1. **`--no-sandbox` is added only in a container, and only if needed.** It
   used to be unconditional there, on the reasoning that Chrome's sandbox needs
   user namespaces the default seccomp profile withholds, so without the flag
   Chrome does not start - and `resolve_channel` reads that as "Chrome is not
   usable" and silently falls back to the bundled Chromium, exactly the browser
   that cannot pass a captcha. `CONTAINER_SANDBOX` defaults to `auto`:
   `resolve_channel` probes each channel with the sandbox first and
   `--no-sandbox` second, commits the flag to `LAUNCH_ARGS` and
   `CONTAINER_ARGS` only if the first would not start, and logs which.
   `open_local` resolves before opening the un-driven window so the first
   sign-in of a fresh install does not open a Chrome that dies on the sandbox.

   **A trap found on the way: Playwright adds `--no-sandbox` itself** unless
   `chromium_sandbox=True` is passed (its default is false). The first version
   of the probe "launched fine with the sandbox" every time because it never
   had one, the smoke run reported `sandbox: on`, and the un-driven window -
   which gets only the flags it is given - then died silently on the real
   sandbox. Every Playwright launch now passes `chromium_sandbox` explicitly
   to match what was decided, so the probe measures Chrome and not Playwright.
   The `--no-sandbox` infobar across the top of the screen view is the
   visible difference; the page cannot see the flag either way.
2. **The entrypoint must not need a package the image lacks.** It waited on
   `xdpyinfo`, which lives in `x11-utils` and is *not* installed by `xvfb`; a
   missing command returns non-zero forever, so the readiness loop timed out and
   the entrypoint exited 1. **The container never started.** It now waits on the
   X socket at `/tmp/.X11-unix/X<n>`, which needs nothing.
3. **The image installs real Chrome** (`playwright install --with-deps chrome`)
   for the codec reason above. Without it the container has only the bundle.

**The container has now been started, in CI.** There is still no Docker on the
development machine, so `.github/workflows/container-smoke.yml` is how the
image gets run: it builds it, starts it, checks Xvfb and x11vnc came up,
runs `python -m app.diagnose` inside it as `pwuser`, and opens and closes a
sign-in window through the API. It runs on every push to `main` and to
`container/**` branches, and its log is the measurement; read it before
changing anything in the Dockerfile or the entrypoint. What it cannot do is
sign in to a store, so a claim run in the container is still unproven.

## Architecture

Four concerns, kept thin, mirroring HomeLab's split. Where each one lives:

| Concern | Files |
|---|---|
| HTTP/CRUD | `routers/accounts.py`, `routers/ledger.py`, `routers/settings.py`, `routers/live.py`, `main.py` |
| Scheduler | `scheduler.py`, and `runner.py` for what one run does |
| Store adapters | `adapters/base.py` (the contract), one module per store (`epic`, `gog`, `steam`, `itchio`, `prime`, `indiegala`, `ubisoft`, `fanatical`, `humble`), `adapters/__init__.py` (`ADAPTER_MAP`) |
| Ledger | `models.py`, and the pages that are views of it |
| The browser | `browser.py` (profiles and the lock), `live.py` (the screencast) |

- **HTTP/CRUD** — accounts, claims, runs, settings, and the SPA.
- **Scheduler** — a per-account loop, not a global tick: each account has its own
  interval and its own last-run time, and one slow store must not delay another
  account. HomeLab's `poller.py` is the model, including the graceful-shutdown
  handling of in-flight child tasks. `next_run_at` is **persisted**, not
  computed from `last_run_at` plus an interval, so a restart cannot re-roll the
  jitter and bunch every account onto the same minute.

  Beside the per-account loops sits **one global housekeeping tick**
  (`scheduler._housekeep`, every `discovery_interval_hours`, default 3 h,
  jittered ±20 %), and the split is principled: everything in it is
  sessionless - discovery and the upcoming list are one HTTP request per
  store, the checkout sweep is database-only - so nothing in it can be slow
  with a store session or get anybody flagged. Its point is the drop:
  `discover` stamps `Offer.free_seen_at` the first time an offer appears in
  the *free* list (including one known until then only as next week's
  announcement), and on that one moment pulls the store's healthy accounts'
  `next_run_at` forward to minutes - only ever earlier, and never again for
  an offer that merely *remains* free, so an offer sitting behind a captcha
  cannot re-pull anybody's cadence. Backfilled on upgrade
  (`free_seen_at = first_seen_at`) so the first tick after an update cannot
  read the whole table as newly free. A broken feed degrades to the
  per-account cadence, never to a stopped app - the claim runs still discover
  for themselves.
- **Store adapters** (`adapters/`) — one per store behind a small contract, with a
  single `ADAPTER_MAP` registration point: `list_free_offers()`, `health(page)`,
  `is_owned(page, offer)`, `claim(page, offer)`. Every adapter declares what it
  needs the way HomeLab's adapters declare service requirements, and
  `/api/accounts/stores` reads that declaration so the add-account page explains
  itself with no second list to keep in step.

  Two rules for an adapter: it may not import the database, the scheduler or
  FastAPI, and `is_owned` returns **`None` when it could not tell**, which is a
  different answer from `False`. Claiming something already owned is harmless;
  recording "not owned" when the check failed teaches the ledger a lie.
- **Ledger** — every attempt is a row: account, store, offer, outcome
  (`claimed` / `already_owned` / `not_eligible` / `needs_attention` / `failed`),
  timestamp, and the screenshot path when it stopped. The UI is a view of this
  table; the app never claims a game it cannot show a row for. `Claim.title` is
  **copied** off the offer rather than joined, so the ledger keeps reading
  properly after an old offer row is pruned.

  **The table keeps every attempt; the page shows the latest one (0.1.33).**
  Those are two different jobs and they had been the same query. An add-on
  nobody can claim - a Steam DLC for a game the account does not own - writes
  an honest `not_eligible` row on every run, three times a day, and the ledger
  a person reads became a wall of identical lines with the week's actual claims
  buried in it. `/api/claims` now folds to one row per game per account, newest
  first, with `attempts` counting what it stands for; `every_attempt=true`
  returns the unfolded list. The fold is done **in SQL** (`max(id)` per group,
  grouped by offer id, or by title for a claim that never had an offer) rather
  than over a page of results, because a page of 200 rows can be twenty games
  and the client cannot fold away what it was never sent. Filters apply before
  the fold, so "Claimed" shows the latest *claimed* row of each game rather
  than hiding a game whose newest row is something else. `tools/ledger_fold_sim.py`
  pins all of that against a throwaway database.

The ledger is also the memory that stops a double claim: `runner._already_claimed`
skips any offer this account already has a `claimed` or `already_owned` row for,
so a manual run, a scheduled run and a restart cannot combine to claim one thing
three times.

Discovery and claiming are separate steps, and this is the boundary to defend.
`runner.discover()` asks the adapter what is free, which for Epic is one request
to a public endpoint: no browser, no session, no account. A run that finds
nothing to claim ends there having cost one HTTP request. `POST
/api/offers/refresh` is the same path, which is why the button in the interface
is safe to press and says so.

**One store cannot honour that boundary, and the exception is explicit rather
than smuggled.** Prime Gaming renders its offers only for a signed-in
session (measured; see the Prime notes), so the contract carries one minimal
extension: `BaseAdapter.discovery_needs_session` (default `False`) and
`discover_in_session(page)` (default `[]`). For such a store,
`list_free_offers()` returns `[]` honestly, and the claim run opens the
account's session - the same `manager.session` path and lock - health-checks
it **first** (a signed-out page renders no offers, and an empty page must read
as "signed out", never "nothing free this week"), then discovers inside it and
claims from that list in the same session. Persistence is one shared helper
(`runner._persist_offers`), so the adapter never sees the database whichever
way it found the offers, and `_pending_offers` applies the same
already-claimed skip to both paths. `/api/offers/refresh` still loops every
store and is still safe: for Prime it gets the empty list and touches nothing.
The cost worth knowing: a Prime run always opens a browser, because there is
no cheaper way to ask Amazon what is free. `tools/prime_sim.py` pins all of
this in CI against a throwaway database.

The public feed (`discovery.feed_enabled`) is a setting that exists and is off.
GamerPower is the obvious candidate and **its terms have not been checked**. If
it is added: a broken feed must degrade to "check the stores on schedule", not
to a stopped app.

**The offers calendar** (`GET /api/offers/calendar.ics`) is a hand-written
iCalendar file - two event shapes and a page of RFC 5545 are not worth a
dependency. An announced giveaway becomes an event over its window (a week
from the start when the store gave no end, which is Epic's cadence); a
currently-free offer with a deadline becomes an event at the deadline. It sits
behind the same session auth as every other endpoint and the offers page
fetches it with the cookie and hands it to the browser as a file, so it is a
snapshot to *import*, deliberately not a subscription URL: a calendar app
polling from outside sends no cookie, and an unauthenticated feed of the
account's offers is not worth the convenience. If a subscription is ever
wanted it needs its own token design (a long random per-install token in the
URL, revocable), which is future work and should not be improvised into this
endpoint.

### Per-store notes

- **Epic Games Store** — built. Discovery is the public `freeGamesPromotions`
  endpoint and is verified; claiming drives the browser to
  `store.epicgames.com/purchase?offers=1-<namespace>-<offerId>` rather than
  clicking "Get" on the product page, because the product page renders the same
  checkout in a cross-origin iframe and driving that breaks whenever Epic
  changes the container.

  **The same payload names next week's giveaway (0.1.23).** The elements carry
  `upcomingPromotionalOffers` beside the running ones, and the two-condition
  price filter cannot be reused on them: an upcoming giveaway usually still
  lists full price (its discount has not started), while the Mage Bundle
  listed 0 before its week - the price says nothing reliable about next week.
  What does is the upcoming window's own `discountSetting.discountPercentage
  == 0`, which is what `_parse_upcoming_element` filters on; an element with a
  *running* promotion is left to the free parser so one element never becomes
  two disagreeing rows. `runner.discover_upcoming` records them as ordinary
  `Offer` rows with `starts_at` in the future - which is the whole contract:
  the offers page's "Coming up" schedule filters on `starts_at > now`, claim
  runs are inert to them by construction (the pending list is built from the
  live `list_free_offers()` return only), and when the announcement turns
  free, the same row (`external_id` is the identity) is seen unstamped by
  `discover`, which is exactly what fires the pull-forward on the drop.
  Measured against the live endpoint: free and upcoming disjoint, and the
  upcoming set matched the store's own "coming soon" tiles.

  Three things learned by running it. The `-ipv4` promotions host is deliberate:
  the plain hostname resolves to an IPv6 address a default Docker network cannot
  reach, which presents as a hang rather than an error. **Epic serves
  Cloudflare's interstitial readily**, so the first thing a new account often
  meets is a challenge rather than a login page; that is the live view's job.

  And **Cloudflare's verdict follows the profile, not just the address.** A
  fresh profile from this machine was waved straight through to the store with
  no interaction at all, while an older profile on the same machine and the same
  address kept being challenged. A profile that has been refused once tends to
  keep being refused, and answering the challenge again does not clear it -
  which is what `POST /api/accounts/{id}/reset-profile` exists for. Reach for
  that before reaching for a stealth plugin.
  **Add-ons, and the slug trap (0.1.21).** Epic gives away DLC as well as games -
  the 20 Aug 2026 giveaway was the "Epic Mage Bundle" for Albion Online - and an
  add-on is only worth claiming if the account owns the game it extends. Two
  things measured off the live endpoint, both load-bearing:

  1. **An add-on's `catalogNs.mappings` points at the BASE GAME, not at the
     add-on.** Only `offerMappings` (pageType `offer`) points at the add-on
     itself. The Mage Bundle lists `catalogNs → albion-online-7eb24d`
     (`productHome`) and `offerMappings → albion-online-epic-mage-bundle-2ceb19`.
     `_product_url` preferred `catalogNs` first, so **every DLC got the base
     game's URL** - and `is_owned` then answered whether the account owned
     *Albion Online* while the ledger recorded it as the bundle. That is the
     "teaches the ledger a lie" case the adapter contract warns about, and it
     was live. `_product_url` now branches on `offerType == ADD_ON`.
  2. **That same mapping is how the base game is found**, which is what makes
     the prerequisite check possible without a second request: an add-on shares
     its namespace with its game, and `catalogNs[productHome]` is the game's
     page. It rides along in `offer.extra["base_url"]`.

  3. **An add-on and its game are the same product page, on different tabs**
     (reported from a real run, 0.1.22): the add-on is the "Add-ons" tab and the
     game is "Overview". Arriving from the add-on can leave the page on the
     add-on's tab, where **the game's own "Get" button is not** - so the check
     found no button, concluded it could not work out how to claim the game, and
     the free game was never claimed. `epic._show_overview` clicks through to
     Overview first, role-scoped (`[role="tab"]`) so it cannot hit a stray
     "Overview" link in the page body, and skipped when the tab is already
     `aria-selected`.

  `epic.inspect_base_game` then loads that page once and reads owned (the
  `OWNED` marker), free (the product CTA: "Get" free, "Buy Now"/a price paid,
  "In Library" owned), and the base game's offer id, so a free base game can be
  claimed first. The offer id has to come off the page because **Epic's catalog
  GraphQL answers 403 to any non-browser client** and its `store-content` API
  404s for these slugs (both measured), so the signed-in page is the only client
  that can see it.

  **The offer id is asked of Epic, not scraped out of it.** Three ways, in
  order: a purchase link in the markup; a single `offerId` the page carries
  (only when there is exactly one, so a page listing add-ons cannot hand back
  the wrong one); and failing both, **press the game's own "Get" and read the
  URL Epic navigates to**. The third is the reliable one, because a page that
  builds its purchase URL in script has no id in its HTML to find - and it is
  Epic building the link rather than Trove guessing at markup. Pressing "Get"
  opens a checkout and orders nothing, and it is only ever reached when the game
  is **free and unowned**: on a paid game that button says "Buy Now", and Trove
  does not buy anything, so the id is not resolved at all in that case.
  `runner._satisfy_base_game` takes it from there: owned → claim the add-on;
  free → claim the game first (its own ledger row, `offer_id` NULL, because it
  is a real claim but not a listed giveaway) then the add-on; paid or unknown →
  claim nothing and write down why, by name and price. `tools/dlc_sim.py` covers
  all six branches in CI. **The endpoint shape and the URL fix are verified
  against live data; the page-reading half - CTA wording, the offer-id regex -
  is not, and will first be exercised on the Mage Bundle.**

**Discovery was measured against all five stores, 25 Aug 2026, and two of the
four new adapters found nothing because they were wrong - not because nothing
was free.** Both failed the same way: a 200, a full payload, and a cheerful
empty list. This is the failure mode to expect from an adapter written from
reasoning rather than observation, and it is invisible without looking.

- **itch.io: the cell split assumed attribute order.** `_CELL_SPLIT` was
  `<div data-game_id="`, and the live grid renders `<div dir="auto"
  data-game_id="… " class="game_cell …">`. Nothing split, every cell was
  skipped, **11 free games** read as zero. `_links` in the same file was
  deliberately written attribute-order-independent; the split was not. Fixed
  to `<div[^>]*data-game_id="`, and the listing now logs an **error** when it
  gets markup and parses no cell out of it - the guard Steam already had and
  itch.io did not.
- **Steam's free-to-keep test was factually wrong.** The rule was
  `discount_percent == 100 and final == 0`, reasoned from a partly discounted
  game and flagged unverified in this file. A live 100 %-off promotion
  actually answers:

  ```
  {"initial": 1499, "final": 1499, "discount_percent": 100,
   "final_formatted": "Free"}
  ```

  **`final` is the undiscounted price, not zero.** So the rule rejected every
  free-to-keep game there was. It is now the discount alone, which still
  separates the case from a free weekend (playtime, not a discount, so
  `discount_percent` is not 100) and from free-to-play (no `price_overview` at
  all). `final_formatted` cross-checks where present but never vetoes: it is a
  localised string and the discount is the fact.
- **GOG's zero is correct.** Its sections endpoint answered with 20 sections
  and no `GIVEAWAY_SECTION`, which is what "no giveaway this week" looks like.
  The payload shape is confirmed; a live giveaway section still is not.
- **Prime's zero is by construction** (`discovery_needs_session`), and says
  nothing about whether it works.

**`_first_visible` did not do what it is called, in every adapter** (found on
itch.io, 25 Aug 2026, fixed in all five). It took `page.locator(sel).first` and
asked whether *that* was visible - but a locator's first match is not
necessarily a visible one. "Blank Relish" renders its sale widget **twice**:
a `visibility: hidden`, 0x0 copy for the narrow layout, then the real one.
`.first` found the hidden copy, answered "not visible", and the claim reported
**"The page no longer shows a 100% sale, so nothing was clicked"** about a sale
that was plainly running. Measured: `.sale_rate:has-text("100%")` with `.first`
is False on that page and True on two others; with `>> visible=true` it is True
on all three.

The fix is to ask Playwright for the first *visible* match, which is the
function's name and its docstring. **All five adapters carried the same line**
- it is described in the source as "epic's shape" - so Epic's proven checkout
had the same latent fault waiting for a page with a hidden duplicate. The two
sims' fake pages learned the suffix rather than being loosened; `checkout_sim`
still asserts selector priority and still prints `priority OK`.

**The button's wording is not the verdict** (reported from a real run, same
day). The claim bailed out with "itch.io offers only *download now* here, not a
claim" whenever the label did not say "claim". Three games on live 100 % sales
- "Cherophobia", "Very Realistic Game Dev Simulator", "Do You Have a Moment to
Talk About Our Lord and Savior?" - say **Download Now** and are all claimable
through the same purchase page. itch.io words that button from whether a free
download exists at all, which is a different question from whether the sale can
be claimed. The label is logged now and decides nothing; the verdict comes from
the flow, and "no claim control on the page that would have one" is still an
honest `not_eligible`.

**And look for the claim before taking the link that skips past it.** "No
thanks, just take me to the downloads" says exactly what it does. Where itch.io
puts the claim control on the purchase page, clicking that link first would
walk past the thing the run is there for and then report "no claim control"
from the download page - a claim quietly not made, which is worse than a
failure because it reads as an answer. The purchase page is asked first,
briefly; the $0 link is the fallback. Verified signed out as far as it can be:
`/purchase` -> "No thanks" -> a tokenised `/download/...` page, with no claim
control, which is what a signed-out visitor should see. **The claim control
itself is still unverified** - it needs an account, and that is the next
measurement.

**And the itch.io claim: "something is covering it" was the wrong diagnosis**
(reported from a real run on "Fear Assessment", 25 Aug 2026). Every click
failure in that adapter was reported as an overlay. Reproduced with
Playwright's `click(trial=True)` - which runs the full actionability check and
clicks nothing, so it is safe to point at a live store page - and what
Playwright actually said was:

```
2 x waiting for element to be visible, enabled and stable
  - element is not stable
```

**Nothing was covering it. The button would not stop moving.** That page keeps
reflowing while its art loads, and its buy button sits at y≈1512; a game that
claims fine has its button at y≈382 and settles. `scroll_into_view_if_needed`
timed out on the same page, which is the same fact from the other side.

Two fixes, and the first is Epic's lesson again: **drive to the URL, do not
fight the product page.** The button is a plain `<a href=".../purchase">`, so
the adapter now reads the href and navigates, which cannot be blocked by a
layout that will not settle. Measured on both games: `/purchase` answers 200
with the same pay-what-you-want form and the "No thanks, just take me to the
downloads" link at a stable y≈249, trial-clickable. The click stays as the
fallback for a button with no href.

The second: `_why_blocked()` turns the Playwright failure into the reason it
actually gave - not stable, intercepts pointer events, not visible, not
enabled, or "did not say why" - and all three click sites use it. **A
diagnosis that names the wrong cause is worse than one that admits it does not
know**: this one sent the reader hunting for an overlay that was never there.

**Steam's DLC promotion, and three things wrong at once** (reported from a real
run on the Flight Simulator soundtrack, 25 Aug 2026). All three are measured
off `appdetails` and the live store page.

1. **`type` does not say what an add-on is; `fullgame` does.** That promotion
   answers `type: "music"`, not `"dlc"`, so `kind` was recorded as `game`,
   **the runner's base-game prerequisite never ran**, and a claim was attempted
   for an add-on to a game the account does not own. The catch was there all
   along - `runner._satisfy_base_game`, triggered by `offer.kind == "dlc"` -
   and the offer simply never reached it. Anything carrying a
   `fullgame: {appid, name}` is an add-on to that game whatever Steam calls it.
2. **So Steam can now answer the prerequisite properly.** `fullgame` names the
   base game outright, which is easier than Epic's namespace mapping, so
   `SteamAdapter.inspect_base_game` reports it: `owned` from the base game's
   own store page (`OWNED`), and the price from `appdetails` for the sentence
   the ledger writes. `offer` stays `None` - this adapter claims what discovery
   found and does not go shopping for a base game. Unreadable stays `None`,
   never `False`.
3. **A page can carry a free package and a paid one.** The soundtrack listed a
   "Limited Free Promotional Package - Aug 2026" at 0 cents beside a $9.99 sub.
   Steam marks the free one `is_free_license`; `can_get_free_license` is *not*
   the field to use, because it reads `"0"` on both when signed out - it
   answers about the viewer, not the package. Discovery carries the free
   packageid and the claim scopes its button to
   `.game_area_purchase_game:has(input[name="subid"][value="<id>"])`.

**And the refusal message was wrong.** It said the selectors in
`ADD_TO_ACCOUNT` needed correcting. Measured on that page: there is **one**
purchase block, it *is* the free package, its price reads 0,00 kr, its button
reads **"Add to Account"** - and its href is `javascript:addToCart( 1789618 )`.
So a cart action is not proof the wrong button was matched: **Steam routes some
free packages through the basket.** The right answer is still to refuse, for a
reason worth writing down - **a basket is shared state.** It can already hold
things the person put there, and checking it out would buy them. That is not a
risk to take on somebody's behalf for a free game, so the message now says so
and asks them to claim that one themselves.

**But `addToCart` is not always the basket (Pony Island, 11 Oct 2026, 0.1.34).** The
free block's button was `javascript:addToCart( 1857153)` and the refusal above
fired - yet the form it names, `form[name=add_to_cart_1857153]`, posts to
`/freelicense/addfreelicense/`. Steam's own `addToCart` (store `main.js`, read)
checks exactly that: a form whose action contains `/freelicense/` is submitted
as it stands and the cart is never touched. So `_cart_call_is_free_license`
reads the form's action, and only a cart call whose form is a free-license
grant is clicked; no form, or a `/cart/` form, is still refused. The Flight
Simulator soundtrack was very likely the same shape and was refused wrongly.
`steam_sim.py` pins all four answers.

A watched run's outcome is not written until the hold ends, so the dialog used
to say "Running..." over a run that had already stopped - which read as stuck.
`runner._watch_note` carries what the run came to into the hold, and the
account read exposes it as `watch_note`.

**An offer with no end date ends when the store stops listing it.** Steam's
free-to-keep promotions mostly give no deadline, and "free now" was
`ends_at IS NULL OR ends_at > now` - so an undated offer could never end.
Crystal Crisis, last listed 14 Sep 2026, sat on Free now as "Not claimed yet"
into October at full price (appdetails: `discount_percent: 0`, 145 kr).
`ledger._not_ended` now also asks that an undated offer was seen within
`UNLISTED_AFTER` (two days, i.e. many missed discovery ticks, not one failed
fetch). It is a read-time rule rather than stamping `ends_at` at discovery,
deliberately: itch.io's listing is capped and Steam skips a row it cannot
confirm, so "absent from one answer" is not "over", and a row that reappears
needs nothing undone. `ledger_fold_sim.py` pins it.

`tools/steam_sim.py` covers all of it in CI - the free-package pick, the
add-on rule, and `inspect_base_game`'s four answers - with no browser and no
network. It earned its place immediately by catching a wrong field name
(`BaseGame.price`, which is `price_note`) that would have raised on the first
real DLC.

One thing seen in passing and not acted on: Steam's second hit was
`"type": "music"` (a soundtrack pack), which the adapter records as
`kind="game"`. It is a real free-to-keep library item so claiming it is right,
but the ledger will call it a game.

- **Prime Gaming** (what the user called Twitch Prime; Twitch Prime was renamed
  years ago) — built (`adapters/prime.py`), keep-forever **games only** in v1;
  in-game loot drops are filtered out at discovery and are future work. Needs
  an active Amazon Prime subscription. Many of its offers are *keys for other
  stores* (GOG, Legacy Games, Microsoft) rather than a library add: the claim
  reveals the code, the ledger stores it encrypted (`ClaimResult.key_code` /
  `key_store`), and Trove never redeems it anywhere. Linked-account claims
  (Epic/EA delivery) are attempted; a missing link stops with a sentence naming
  which store to link. Amazon's login is the most aggressive of the set - sign
  in by hand once, expect occasional re-verification even on a warm session.

  Two things measured, 24 Aug 2026, from this container with plain httpx and a
  Chrome user-agent, no cookies:

  1. **There is no public offers feed.** `GET gaming.amazon.com/home` → `302`
     to **`luna.amazon.com/claims/home?g=s`** → 200, a 10.6 kB SPA shell:
     `<div id="root"></div>`, a "We're having technical difficulties" fallback,
     `<noscript>You need to enable JavaScript`, zero occurrences of "Claim",
     no embedded JSON state. `POST /graphql` on both hosts, unauthenticated →
     HTTP 403. So discovery cannot be sessionless, which is what the
     `discovery_needs_session` contract extension exists for.
  2. **Prime Gaming now lives under `luna.amazon.com/claims`.** The redirect is
     the store's own; the adapter follows it and nothing in it assumes which
     host the SPA lands on. If a selector table is ever fixed against a real
     page, note which host the page was on.

  Everything session-bound in the adapter - the card scan, every selector, the
  claim loop, the key reveal - is **written, not verified**; see below.
- **itch.io** — built (`adapters/itchio.py`). itch.io runs frequent 100%-off
  sales: a normally-paid game claimed while the sale runs stays in the library
  for keeps, which is a different thing from itch's ordinary free games (those
  are just downloadable or browser-playable, with nothing to claim). Two
  things set this store apart from Epic and both shape the adapter.
  **Volume:** measured 24 Aug 2026, 16 of the 36 games on the first
  `/games/on-sale` page were at -100% at once; discovery is capped at
  `itchio.MAX_OFFERS` (20) per run and **logs** what it dropped - the rest
  return on later runs while their sales last. **Terms:** automated claiming
  may be against itch.io's terms of service; the blurb says so plainly (the
  same honesty the README owes Epic) and the add-account page carries it as a
  requirement the person accepts.

  Measured against the live site (24 Aug 2026), all of it sessionless:

  - `https://itch.io/games/on-sale?format=json` answers
    `{"content": "<grid html>", "num_items": 36, "page": N}` - the cell markup
    without the page chrome - and answers a plain `Trove/0.1` user agent, so
    no browser UA is worn. Each cell carries `data-game_id` (numeric, the
    `external_id`; slugs are not stable, a developer can rename the page
    mid-sale), a title link, a `price_tag … sale` link to the sale page at
    `/s/<sale_id>/<slug>`, `price_value` ("$0"), `sale_tag` ("-100%", lesser
    discounts, or "In bundle"), and the cover in `data-lazy_src`. The filter
    needs both halves: `sale_tag` exactly "-100%" AND a zero price.
  - **itch.io serializes a tag's attributes in a different order on different
    requests.** The same cell arrived once class-then-href and minutes later
    href-then-class, so an order-assuming regex parsed one response and
    returned nothing for the next - which presents as discovery working
    "sometimes". `itchio._links` parses whole `<a>` tags and reads the
    attributes separately; keep it that way.
  - The sale page carries its own end time as ISO 8601 in `promotion_dates`
    (`Ends <span class="date_format">2026-09-20T13:07:00Z`), which is where
    `ends_at` comes from - one extra GET per *kept* offer, spaced by
    `POLITE_DELAY_S`, so discovery costs at most 1 + `MAX_OFFERS` cheap
    requests. A single-game sale page also carries the buy button
    (`buy_game_btn`, `data-game` JSON with `min_price` in cents and
    `actual_price`, label "Download or claim"): positive `min_price`,
    `actual_price` 0 and "claim" in the label is the claimable-to-keep shape,
    stored as the `claimable` hint in `extra`. A **multi-game** sale page has
    no buy button at all (measured on `/s/197970/summer-sale`) - its games
    claim from their own pages - so the hint honestly stays `None` and
    `claim()` establishes it.
  - `/game/purchase/<game_id>` 302s to `<game_url>/purchase`, the
    pay-what-you-want form, whose free path is the link **"No thanks, just
    take me to the downloads"** (exact measured wording). The claim flow only
    ever clicks the buy button (which opens that form and orders nothing),
    that link, and a control labelled "claim" - it never fills an amount and
    never touches a pay control, which is what guarantees no money moves.

  The signed-in half - the header markers, the "You own this" banner, the
  claim control on the download page - is written from how the flow is known
  to work (ItchClaim proves claiming works over plain authenticated HTTP),
  not from measurement; see "What is verified and what is not".

- **GOG** — built (adapter `adapters/gog.py`), written while **no giveaway was
  live**, so the discovery plumbing is measured and the giveaway-specific
  halves are code-derived; the first live giveaway is the measurement. What
  was measured off the live service (24 Aug 2026):

  1. **Discovery is the sections API the front page is assembled from.**
     `GET https://sections.gog.com/v1/pages/2f?countryCode=US&locale=en-US&
     currencyCode=USD` answers 200 JSON to a plain client with Trove's own
     user agent - no session, no key. `2f` is the URL-encoded page path `/`.
     The body is `{"config": {...}, "sections": [{"sectionId", "sectionType",
     ...}]}`; a giveaway is `sectionType: "GIVEAWAY_SECTION"` (the store's own
     enum in its Angular bundle names it; today's page had none). A section's
     content is `GET .../pages/2f/sections/<sectionId>?<same params>` →
     `{"properties": ..., "colors": ...}` (measured on a live
     TAKEOVER_SECTION), and product DTOs in it carry the stable numeric
     `id` ("1889754300"), `title`, `slug` (underscored), `coverHorizontal` -
     the id is `external_id`, never the slug or title.
  2. **The banner's renderer was read in full** (its lazy chunk,
     `4427.s_*.js`): it reads exactly `properties.endDate` (fed to JS
     `Date.parse`) and `properties.product.{title,slug,coverHorizontal}`;
     renders container `id="giveaway"` with states
     `giveaway__content--{loading,claimed,ready}`; one button
     `.giveaway__button` labelled **"Add to library"**; success text
     "Success! <title> was added to your library."; error text "Something
     went wrong. Please try again."; product URL built as
     `/{lang}/game/{slug with - → _}`.
  3. **The claim wire calls, from the store's own code:** the button does
     `POST https://www.gog.com/giveaway/claim` (bearer token, empty JSON) and
     navigates to `/giveaway/thank-you` on success.
     `GET https://www.gog.com/giveaway/status` answers `{"isClaimed": bool}`
     for a signed-in session - measured unauthenticated: 401
     `{"message":"Unauthorized"}`. The adapter clicks the button (the honest
     path; the store attaches token and consent) and uses `status` only to
     *confirm* the outcome afterwards.
  4. **Claiming subscribes the account to GOG's marketing newsletter.** The
     consent is the button, verbatim from the banner's template: "By clicking
     the 'Add to library' button, I agree to receive marketing communications
     from GOG...". Trove says so in the blurb and requirements and must never
     touch the newsletter settings itself - that consent is the person's to
     manage on GOG.
  5. **The session check is `/user/data/games`, not the menu.** The menu is
     rendered client-side (unmeasurable without a browser), but
     `GET https://www.gog.com/user/data/games` signed out 302s to
     `https://www.gog.com/en##openlogin` (measured); signed in it returns the
     library as JSON with an `owned` list of product ids (community
     knowledge - lgogdownloader and friends read it - **shape unverified
     here**, parsed defensively: anything unexpected is "could not tell",
     never an empty library). That list is also `is_owned`, and a genuine
     miss there is a real `False` - the list is authoritative for a signed-in
     session.
  6. **Login is `login.gog.com`** (200, lands on `/login`, classic
     `login[username]` + password form) **with Google reCAPTCHA** (measured:
     recaptcha.net script on the page) - so first sign-in needs a person,
     same as Epic. `signin_url` is `https://www.gog.com/#openlogin`, the same
     URL GOG itself bounces a signed-out account to; `checkout_url` is the
     front page, because the banner *is* the checkout - there is no separate
     giveaway page (`/giveaway` alone is a 404, measured).
- **Steam** — has no weekly giveaway; what exists is "free to keep" promotions
  and free-to-play adds, claimed from the store page. Do not build Steam as if
  it were Epic. Steam Guard makes an unattended login unrealistic, which is
  another reason sessions matter more than credentials.

  **The login form, reported 25 Aug 2026:** username and password on **one
  page**, a "Remember me" checkbox, a Sign in button. Not email-first like
  Epic's, which is what broke the assisted sign-in - see "Sign in for me" under
  the sign-in window. Steam wants the *account name*, not an address, so the
  stored "email" is the account name for this store.

  **Built (`adapters/steam.py`), scoped to free-to-keep only:** a normally-paid
  game temporarily 100 % off that stays in the library. Not free-to-play, not
  free weekends (trials). The claim is one "Add to Account" click in a
  signed-in session — the same free-license grant ArchiSteamFarm's
  `addlicense` has done at scale for years. What was measured against the live
  store (24 Aug 2026), all from Steam's own endpoints (no Reddit/SteamDB —
  their terms are unchecked):

  1. **Discovery is `search/results/?maxprice=free&specials=1&infinite=1`**
     (JSON: `{success, results_html, total_count}`). `specials=1` = a discount
     is running, `maxprice=free` = the discounted price is free; together that
     is "discounted to nothing". Measured `total_count: 0` on the day — the
     normal state, these promos are rare. The `json=1` variant of the same
     search is a trap: it returns only `{name, logo}` per item (measured), no
     appid and no price, so it cannot identify anything.
  2. **The result rows** (measured against 25 live specials rows) carry
     `data-ds-appid`, `<span class="title">`, `data-discount` (pct) and
     `data-price-final` (cents); package/bundle rows carry
     `data-ds-packageid`/`data-ds-bundleid` instead and are skipped — no
     appdetails to confirm them against.
  3. **`api/appdetails?appids=N` is the positive identification.** Measured: a
     38 %-off paid game answers `is_free: False`, `price_overview:
     {discount_percent: 38, final: 495}`; a free-to-play game answers
     `is_free: True` with **no** `price_overview`. So free-to-keep is
     `discount_percent == 100 and final == 0` — and that is also what tells it
     from a free *weekend*, whose `price_overview` keeps the real price (the
     weekend is playtime, not a discount). Anything unconfirmable is skipped
     with a log line, never claimed.
  4. **`api/featuredcategories` has a `specials` bucket** whose items carry
     `discount_expiration` (unix) — the only end date any of these endpoints
     states; it fills `ends_at` best-effort. Its `discount_percent` field
     would also show a 100 but the bucket is only ten curated items, so it is
     not the discovery path.
  5. **The age gate is a form, not a challenge** (measured on
     `/agecheck/app/1091500/`): selects `#ageDay` ("1"…), `#ageMonth`
     ("January"…), `#ageYear` ("1900"…), then `#view_product_page_btn` "View
     Page". `steam._pass_age_gate` steps through it; skipping it would make
     every age-rated giveaway unclaimable.
  6. **The "Add to Account" control, measured signed-out:** a
     `div.btn_addtocart.btn_addtoaccount` holding a `span[role="button"]`
     whose `onclick` is a free-license action (`AddFreeBundle(id, name)` on
     the measured pages; `AddFreeLicense` is the single-package sibling),
     tooltip "This game is available for free to your account." Paid purchase
     is `addToCart`/`addBundleToCart` and is refused outright.
     `steam._assert_free_click` is the money guard: a click must prove itself
     free either structurally (a free-license action, which cannot charge) or
     by the block's own `-100%` / Free price — otherwise nothing is clicked
     and the run stops with a screenshot.

  Signed-out nav (measured): `#global_action_menu` holds the "Sign in" link to
  `/login/`; `#account_pulldown` (the signed-in discriminator) appears nowhere
  signed-out. The owned marker and the post-click confirmation wording could
  not be measured without a session/promo — see "Written and NOT verified".
- **EA app** and **Microsoft Store** — deliberately not built. EA's own free
  game programme ended years ago and its freebies arrive through Prime Gaming;
  Microsoft's "free" is free-to-play or Free Play Days (trials). Rockstar and
  Battle.net launcher giveaways are too rare, and Alienware Arena's key
  giveaways run on points and heavy bot checks.

### The third wave (0.1.42): IndieGala, Ubisoft, Fanatical, Humble Bundle

Each was measured signed-out on 23 Nov 2026 with plain httpx at >= 3 s
between requests. There is **no account for any of them here**, so every
signed-in half is written from the store's own JS bundle or markup, fails safe
(unknown ownership is `None`, an unrecognised page is `NeedsAttention` with a
screenshot, a missing control is `not_eligible` with a `reason_code`), and logs
what it found. The first signed-in run on each is its measurement: fix the
selector tables at the top of the module from that run's log. Two rules all
four share: **a newsletter or marketing opt-in is never ticked** (a giveaway
that needs one is `not_eligible`/`newsletter_optin` or `newsletter_required`),
and **an order is placed only at a total read as zero**. All four stores'
terms forbid automated access in some wording, and each blurb and
"Accepting the risk" requirement says so.

- **IndieGala** (`adapters/indiegala.py`). `freebies.indiegala.com` (the
  `www.indiegala.com/freebies` path is a 404) is a standing, server-rendered
  page of free DRM-free games added to the IndieGala library: 8 live on the day,
  a new one weekly, old ones stay (one from 2019), **no end dates** - so
  `UNLISTED_AFTER` decides when one is over. Cells are `div.products-col-inner`;
  the identity is the **UUID in the cover path**
  (`/imgs/devs/freebies/products/<UUID>/prodmain/…`), confirmed against the
  product page's `gala_page_id`, never the slug. Every page carries inline
  `const userIsLogged = false;` signed out, which `health` reads. Signed out,
  the product's Download section holds only
  `a.developer-product-download-button-login` "ADD TO LIBRARY" (a login
  redirect). Login is `www.indiegala.com/login`: email, password and a reCAPTCHA
  v2 checkbox, no `<form>`, no remember-me - so the sign-in form types email,
  Tab, password and **stops**: the person ticks the box. Capped at 10 per run.
  No simple-icons mark; the badge is text.
- **Ubisoft** (`adapters/ubisoft.py`). Discovery is the store's own **Algolia
  index** (`XELY3U4LOD`, `production__us_ubisoft__products__en_US__best_sellers`,
  public search-only key read off `window.SitePreferences` on
  `store.ubisoft.com/us/free-games` each run), filtered on
  **`Free_offer == "giveaway"`** - the exact test the store's own tile renderer
  uses. `price.USD == 0` is useless (free-to-play, demos, unpriced coming-soon
  titles), the free-games page itself showed only `freeplay` tiles, and the
  **regional index has no `Free_offer` facet**, so discovery always asks the US
  one. No giveaway on the day (`demo: 22, freeplay: 9`). **The big finding:**
  store product pages now 301 to `www.ubisoft.com/<locale>/games/<slug>`, whose
  giveaway CTA ("Get it now", `offerType: GIVEAWAY`) opens
  `connect.ubisoft.com/n/game-page/v1?…&free-product-id=…` - a launcher page for
  the **Ubisoft Connect PC app** (`uplay://`). So on that page the adapter clicks
  nothing and records `not_eligible`/`desktop_client`; Trove's value for Ubisoft
  is mostly finding the giveaway and telling the person. The older store page's
  browser claim (`#add-to-cart.giveaway`, "ADD TO MY GAMES",
  `Product-ActivateFreeOfferGame`) is kept, money-guarded, unseen live. The
  signed-out session marker is `window.User = {"isLoggedIn":false,…}`.
- **Fanatical** (`adapters/fanatical.py`). Free Steam-key giveaways only.
  Discovery: `GET /api/algolia/key` mints a per-visitor secured key (it embeds
  `included_regions:<caller's country>`, so results are region-scoped for free),
  then `POST w2m9492ddv-dsn.algolia.net/1/indexes/fan/query` with
  `filters=giveaway = 1` (numeric; `giveaway:true` matches nothing). Zero live on
  the day out of 16 585 records. **A zero price is not a giveaway**: 72 records
  at `price.USD = 0` were unreleased, free-to-play or a prize draw. "Free with
  purchase" is excluded twice (the slug against `/api/all-promotions/en`'s
  `freeProducts` tiers, all of which need a minimum spend, and the name).
  `/api/products-group/<slug>/en` answers 403 to Trove's UA; the claim reads it
  from inside the signed-in page. The claim (from the bundle): cart, the upsell
  page's "Skip and Proceed To Checkout" (`#api-button`, the only thing pressed
  there), the store's zero-total `giveaway-order`, then "Reveal Key" on the
  order page. **Money guard:** the cart must be empty (or hold only this offer)
  before adding and exactly this one item at zero after, or nothing is pressed;
  the person's items are never removed. The checkout's **pre-ticked** "Sign me
  up for gaming deals" box is unticked, and the run stops if it will not untick.
  Fanatical's terms (section 3) forbid VPNs or an IP in another country - which
  is what a foreign `BROWSER_PROXY` would be - and it may clear keys 180 days
  after purchase, which is why the ledger keeping them matters. No simple-icons
  mark.
- **Humble Bundle** (`adapters/humble.py`), one adapter with
  `discovery_needs_session` for two things behind one login: store giveaways
  and **Humble Choice for a subscriber**. The site is Next.js; data rides in RSC
  flight chunks (`self.__next_f.push`), not an API, and the old
  `/store/api/search` is a **Cloudflare 403** to any plain client. Store
  discovery reads the products on `/store`, `/on-sale` and `/` (438 on the day,
  none free; `centAmount` can be a float, so zero is `< 0.5`; prices are
  geolocated): current price 0 and (base price > 0 or `isSale`). A giveaway
  featured on none of those pages is missed. `list_free_offers()` really
  returns them sessionlessly; `discover_in_session` returns those (15-minute
  cache) plus this month's Choice games from `/membership`'s carousel
  (`productType: humble-choice`, `deliveryMethods`; `external_key` items such as
  IGN Plus skipped). Session test: `GET /api/auth/session-status` answers
  `{"status":"anonymous"}` signed out, and Humble's own code treats anything
  else as signed in. Login is Ory Kratos at `auth.humblebundle.com`,
  identifier-first. Store orders need the checkout total read zero **twice**
  right before the one click, and a recurring-charge mention stops it;
  pay-early / skip / pause controls are never pressed. Revealing a Humble key
  binds it to the account and cannot be undone - stated in the blurb. Keys map
  delivery to `key_store` (blizzard -> `battlenet`). The sim caught "Key will be
  redeemed on Battle.net" matching the "Redeemed on {provider}" done-state,
  which would have recorded Battle.net games as already owned.

**Keys to redeem (0.1.42).** Fanatical, Humble, Prime and some IndieGala
freebies hand out keys. Trove still never redeems one: the Keys page
(`pages/Keys.tsx`, `GET /api/redeem`) is a to-do list, each key revealed only by
a signed-in session (the `/claims/{id}/key` rule is unchanged), with a link
from `lib/redeem.ts` that arrives prefilled where the store allows it (Steam
`account/registerkey?key=`, GOG `/redeem/<code>`) and otherwise copies the key
and opens the redeem page or says which launcher menu to use. "Mark redeemed"
is the person's word (`Claim.key_redeemed_at`), not a check. Automatic Steam
redemption is possible (ArchiSteamFarm does it) but is a separate, deliberate
feature: Steam rate-limits failed activations.

One store, one account, one full loop is done. The rule was that **a second
adapter waits** until Epic's checkout claimed something real, because a second
store written against an unproven contract shape is a second store to rewrite.
That condition was met on 20 Aug 2026 (the real claim above), and the second
wave - GOG, Steam, Prime Gaming and itch.io - is now written against the
proven shape. Prime is the store that forced the one contract extension
(`discovery_needs_session`): if the contract was going to bend anywhere,
better to find out now than on the sixth store. Each new adapter's sessionless
discovery is measured live where the store allowed it; every signed-in half is
written, not verified, and the unverified list below says exactly which parts.
None of the four has claimed anything real yet - each store's first live
giveaway is its measurement.

## Commands

Verified by running them. The user develops on Windows 11 with PowerShell, so
the local-dev commands are PowerShell.

```powershell
# --- First time --------------------------------------------------------------
python -m venv backend/.venv
backend/.venv/Scripts/pip install -r backend/requirements.txt
backend/.venv/Scripts/python -m playwright install chromium
cd frontend; npm install; cd ..

# --- Local dev, two terminals ------------------------------------------------
# API on 8080, auto-reloading. DATA_DIR keeps the database, the profiles and the
# screenshots inside the repo rather than at the drive root, which is where a
# bare "/data" lands on Windows.
$env:DATA_DIR="./data"; backend/.venv/Scripts/python -m uvicorn app.main:app --app-dir backend --reload --port 8080

# Vite on 5173, proxying /api (and the live-view WebSocket) to 8080.
cd frontend; npm run dev

# --- The production layout, without Docker -----------------------------------
# The API serves the built SPA out of backend/app/static, so a build is a copy.
cd frontend; npm run build; cd ..
Remove-Item -Recurse -Force backend/app/static -ErrorAction SilentlyContinue
Copy-Item -Recurse frontend/dist backend/app/static

# --- Docker ------------------------------------------------------------------
# The published image, amd64 only. `:main` is the tip of the branch and is what
# to use while the first Linux deployment is still being debugged.
docker compose pull; docker compose up -d
docker compose logs -f trove

# Building it locally instead (put `build: .` back in docker-compose.yml):
docker compose up -d --build
```

```powershell
# --- The README screenshots --------------------------------------------------
# Generated, not taken. Builds the frontend, seeds a throwaway database, asks
# the four sessionless stores what is actually free right now, serves it with
# the real API and photographs the pages into docs/images/. Never touches
# DATA_DIR and never opens a store account: the seeded schedule is on, but
# every seeded account's next run is hours away.
backend/.venv/Scripts/python tools/shots.py
backend/.venv/Scripts/python tools/shots.py --no-build --offline   # quickest
```

**Run uvicorn from the repository root**, not from `backend/`. `.env` and
`.env.local` are resolved relative to the working directory, so starting it a
directory down silently ignores them and you get the "changeme" password and no
CORS origin.

`npm run lint` is `tsc --noEmit`. There is no test suite yet; what stands in for
one is the `tools/*_sim.py` family, each of which drives a piece of the app
with no browser and no network and prints PASS or FAILED. They all run in
`ci.yml` on every push:

```powershell
backend/.venv/Scripts/python tools/checkout_sim.py     # Epic's checkout loop
backend/.venv/Scripts/python tools/dlc_sim.py          # the DLC prerequisite
backend/.venv/Scripts/python tools/steam_sim.py        # Steam's free package
backend/.venv/Scripts/python tools/prime_sim.py        # session discovery
backend/.venv/Scripts/python tools/ledger_fold_sim.py  # the fold, and challenges
backend/.venv/Scripts/python tools/api_key_sim.py      # keys, scopes, the line
backend/.venv/Scripts/python tools/cloudflare_cookie_sim.py  # the warm session, no cookie drop
backend/.venv/Scripts/python tools/notify_link_sim.py  # messages link to the account
backend/.venv/Scripts/python tools/redeem_sim.py       # the keys page
backend/.venv/Scripts/python tools/indiegala_sim.py    # IndieGala freebies
backend/.venv/Scripts/python tools/ubisoft_sim.py      # Ubisoft giveaways
backend/.venv/Scripts/python tools/fanatical_sim.py    # Fanatical, zero-total cart
backend/.venv/Scripts/python tools/humble_sim.py       # Humble store + Choice
backend/.venv/Scripts/python tools/session_keep_sim.py # session cookies survive
backend/.venv/Scripts/python tools/unattached_checkout_sim.py  # Epic's order with nothing attached
backend/.venv/Scripts/python tools/autosignin_sim.py   # needs real Chrome; also runs in container-smoke
python tools/close_keeps_cookies_sim.py                # container-smoke only: a close keeps cookies
```

When there is a real test suite, put how to run a single test here.

`tools/epic_checkout_probe.py` is not a sim: it drives one real Epic checkout
over a bare DevTools socket on a profile you name and says whether a captcha
appeared (`--net` logs what Talon and hCaptcha answered; `--software-gl` forces
SwiftShader). Its `offer` and `checkout` commands really claim the free item.

## Releasing

A release is one annotated tag pushed to `main`. `.github/workflows/docker.yml`
builds the image, pushes it to both registries and creates the GitHub Release
from that tag; nothing else is typed anywhere.

```powershell
# The version lives in exactly one place, and the workflow fails the release
# if it disagrees with the tag.
#   backend/app/__init__.py:  __version__ = "0.1.32"

git tag -a v0.1.32 -m @'
- Free now no longer bounces past the end of the list.
- An offer card links to the store from its picture and its store badge.
- A long claim status no longer pushes the store link onto a second line.
'@
git push origin v0.1.32
```

**The house standard is STYLE-GUIDE 17.2, and it has two halves.**

1. **The title is the bare version number** - `0.1.32`. No `v`, no "Trove", no
   summary after a colon. **Do not write one**: the workflow builds the title
   from the tag name and ignores the annotation entirely, so a title line typed
   into the message is dropped (and warned about) rather than used.
2. **The annotation is the notes, and the notes are three to eight one-line
   bullets** of what a person would notice, newest concern first. No preamble
   sentence, no headings, no file lists - the reasoning belongs in this file.
   The image tags are appended by the workflow under a rule; never type them.

Why it is generated rather than remembered: the first thirty-one releases were
titled three different ways ("Trove v0.1.18", "v0.1.21", "0.1.31: say why an
offer is unclaimed"), because a convention that lives only in a document gets
followed until the release somebody is in a hurry for. The releases page is a
narrow left-hand column and truncates everything after the version, so the
typed half was not even readable there. A build with nothing user-facing in it
still gets bullets, one of which says so: "Diagnostic only: no behaviour
change." An empty annotation makes the workflow warn and the release body read
"Released from v0.1.32.", which is what several of the early ones say.

## What is verified and what is not

The honest ledger for this file. Keep it accurate; it is what stops the next
session trusting something nobody has run.

**Verified against the live service or the running app:**

- Epic's `freeGamesPromotions` endpoint, its shape, and the two-condition
  filter. Both conditions are needed and the reason is in `adapters/epic.py`:
  a currently-running promotion can still list a full price, and a zero
  discount price can belong to *next* week's giveaway.
- Slugs. Of eleven listed promotions, seven had a null `productSlug` and every
  one of them had a `catalogNs` mapping, so `_product_url` tries three fields.
- The live view: frames arrive, a click reaches the remote page, and Epic's
  Cloudflare "verify you are human" step renders and can be answered.
- `Input.insertText`, control-key dispatch and screencast acknowledgement,
  checked directly against a page with a real field.
- A full run: discovery, browser open, health check, `NeedsAttention` raised on
  Epic's challenge, run marked `attention`, account marked with a reason and a
  screenshot, no retry. This is the design working, not failing.
- Notifications: both payload shapes, the 404 / unreachable / no-URL branches,
  and that a saved webhook is never returned to the browser. The Discord side
  is a branded rich embed - the webhook wears Trove's avatar and name
  (`username`/`avatar_url`), a colour per severity, an author row with the mark,
  and for a claim the game as the linked title with its poster as the embed
  image and the store and account in the footer. The avatar and author/footer
  icons are `docs/brand/avatar.png` fetched over a raw GitHub URL (Discord
  fetches images from its own side, so a local path cannot work). Payload
  validated and a rendered mock reviewed; not yet sent to a live webhook.
- Both themes, and the drawer below 1024px.
- The mouse bridge, by replaying both payload shapes against a page that logs
  its own events: moves are hovers, the press produces one trusted click, and no
  drag or `selectstart` is started.
- That a *fresh* profile is let through Epic's interstitial where an older one
  on the same machine is not.
- **A claim. The whole loop, on a real Epic account, in the container**
  (20 Aug 2026): the scheduled-style run found the giveaway, drove the checkout,
  stopped at Epic's captcha, and the person finished the order in the un-driven
  window; Trove then read the library, wrote the `claimed` row, and Epic agrees
  the game is owned. Every earlier entry in this list was a piece of that; this
  is the first time the pieces have run as one thing.
- **That Epic refuses a checkout-captcha solve done in the driven browser**, by
  the `confirm-order` response captured from a real account: `HTTP 400
  epic.error.captcha.challenge.failed`, with the token present. This is what
  the whole un-driven "Finish the claim here" path exists to answer, and it is
  the first hard measurement that the driven browser cannot complete a checkout
  that raises a captcha - a person clicking honestly on the screen does not
  change it.
- **That the bundled Chromium is the reason a captcha could not be answered**,
  by reading the codec support of both browsers directly, and that with real
  Chrome the store loads with no interstitial at all. The console lines that
  gave it away came from the user, not from a test.
- That real Chrome refuses a relative `--user-data-dir`, from the dialog it
  puts up before Playwright times out.
- That the un-driven sign-in window carries **no** automation flags, by reading
  its command line back out of `Win32_Process` after launching it, and that it
  writes a usable profile.
- **The whole sign-in loop, on a real Epic account.** A person signed in through
  the un-driven window; Playwright-driven Chrome then opened the same profile
  and `adapter.health` reported the account signed in, so the run scheduled
  itself. That is the design's central claim - sessions, not logins - working
  end to end for the first time.
- That Epic's redirects make `page.goto` raise `net::ERR_ABORTED` on a page that
  in fact loaded. `adapters/epic._goto` tolerates it; without that, a healthy
  signed-in account read as a 500.
- **The container starts and the browser in it is whole**, by the smoke
  workflow: the entrypoint brings up Xvfb and x11vnc, the API answers, real
  Chrome 151 launches headed under Xvfb as `pwuser` with `--no-sandbox`,
  WebGL reports Mesa llvmpipe, a WebGPU adapter exists, H.264 and AAC play,
  `navigator.webdriver` is false, the brand list says Google Chrome, and an
  un-driven sign-in window opens on the container's screen with no automation
  flags on its command line and closes again through the API.
- The screen bridge, against a fake VNC server: the greeting comes through,
  bytes go both ways, and an unauthenticated socket is refused before any
  connection to the VNC port is made.
- **What the store shows the container's un-driven window, from a datacenter
  address.** The smoke workflow captures the container's display over its VNC
  port after "sign in here" (`docs/images/08-container-screen.png`, taken on
  a GitHub Actions runner): real Chrome on the Xvfb, the Epic store front page
  fully rendered, a "Sign in" button, and **no Cloudflare interstitial at
  all** - from an address that is about as datacenter as an address gets. One
  sample, not a promise; but it is the first time this app has had a picture
  of a store letting the container in rather than an argument about whether
  it would. The only blemish is Chrome's own "--no-sandbox" infobar across the
  top, which the page cannot see and a person can close - and which goes away
  wherever the sandbox probe finds Chrome can keep its sandbox. (On the
  runner it cannot; see the trap under "three container-specific things".)

  **And the driven browser too.** When that window closed, Trove opened the
  same profile with Playwright - CDP attached, the exact launch a scheduled
  run uses - to ask Epic whether it was signed in. The screenshot that check
  left behind (`0001-epic-…-signin-check.png` in the smoke artifact) is the
  Epic store front page, fully rendered, "Sign in" button and all: **no
  interstitial for the driven browser either**, from the same runner address.
  The check then correctly reported "signed out" and filed the account for
  attention, which is the design working. So the measured state of the
  container is: real Chrome, software GPU, both the un-driven window and the
  driven run reach the store from a datacenter address without a challenge.
  Whether that holds at the *login* and the *checkout* is what a signed-in
  account will tell; those pages are where Epic challenges hardest.
- **A cookie survives close-and-reopen with the run's launch args**
  (`tools/cookie_persist.py` in the container), and the un-driven window
  carries `--password-store=basic --use-mock-keychain` on its command line.
  This is the sign-in-loop fix; the workflow asserts both.
- **The sign-in window opens on Epic's real login page, full screen.** (Now
  reached through the store's own `store.epicgames.com/login` since 0.1.39;
  see the challenge section.) The capture showed `www.epicgames.com/id/login`, email-first (one field and a
  Continue button; the password field appears only after Continue), the email
  field autofocused, no address bar and no infobar. So the assisted sequence -
  email, Enter/Continue, wait, password, Enter - matches Epic's actual flow,
  and a blind five-key smoke sequence lands it all in the one email field,
  which is the expected shape of typing without being able to read the page.
- **Typing into the un-driven window, in the container.** The smoke workflow
  stores an email, a password and a TOTP secret on the account, opens the
  sign-in window, and posts `email, tab, password, code, enter` to
  `/api/accounts/{id}/type`; every one returned 204, and the VNC capture
  taken right after shows `smoke@example.com` sitting in Epic's search box -
  the field that happened to have focus - with the page full screen and no
  bars, the infobar gone by way of the `CommandLineFlagSecurityWarningsEnabled`
  policy. So xdotool reaches Chrome through the X server and the keystrokes
  land in the page like anybody's.
- **The screen view end to end**, with Trove run as if in a container
  (`IN_CONTAINER=true VNC_ADDRESS=127.0.0.1:5999 DISPLAY=:0`), a minimal RFB
  3.8 server on 5999 and real Chrome driving the built interface: "Sign in
  here" opened the un-driven window, the dialog opened on its own because
  `via` was `screen`, noVNC negotiated (version, security None, ServerInit,
  SetEncodings), the raw frame drew on the canvas, a click arrived as
  `PointerEvent mask=1` at the scaled coordinates, keys arrived as keysyms
  (`0x61`, Enter `0xff0d`), "Done, close the window" returned 204, the window
  process ended, and the session check ran after it. The fake server is
  `fake_vnc.py` in the session scratchpad; it is eighty lines and worth
  recreating if the screen view is touched.
- That the Error-stack-getter CDP tell does not fire on Chrome 151 even with
  `Runtime.enable` sent, for every console method.
- That `document.hasFocus()` is **true** for a headed Chrome under Xvfb with
  no window manager at all, measured by the probe in the container without
  any focus emulation. So the container case `live.enable_focus` was kept for
  is also not a case where it changes anything observed.
- **Steam's discovery endpoints and the adapter's parsers** (24 Aug 2026,
  live): the `infinite=1` search envelope and its row markup (25 real rows
  parsed: appid, title, discount, price), that `maxprice=free&specials=1`
  answered `total_count: 0` with no promo running (the normal state), that
  the `json=1` search variant carries no appid or price and is useless,
  `appdetails`' field shapes for a paid-discounted game (38 %/495) and a
  free-to-play one (`is_free` with no `price_overview`) — both correctly
  refused by `_confirm_free_to_keep`, run live — `featuredcategories`'
  `discount_expiration`, the age-gate form at `/agecheck/app/…` (`#ageDay`/
  `#ageMonth`/`#ageYear`, `#view_product_page_btn`), the signed-out nav
  (`#global_action_menu` "Sign in" link, no `#account_pulldown` anywhere
  signed-out), and the "Add to Account" anatomy on live pages
  (`btn_addtoaccount`, `span[role="button"]`, `onclick="AddFreeBundle(…)"`,
  vs `addToCart` for money). `list_free_offers` has been run against the live
  store and returned `[]` on a promo-less day without error.
- **That Prime Gaming has no public offers feed**, measured 24 Aug 2026 with
  plain httpx from this container: `gaming.amazon.com/home` 302s to
  `luna.amazon.com/claims/home?g=s` and serves a 10.6 kB SPA shell with no
  offer data in it, and `/graphql` answers 403 unauthenticated. This is the
  measurement `discovery_needs_session` rests on. (Details in the Prime
  per-store note.)
- **The session-discovery runner path**, by `tools/prime_sim.py` against a
  throwaway SQLite database and a fake adapter: the sessionless `discover()`
  is a no-op, the session opens anyway, health runs *before*
  `discover_in_session`, in-session offers land as `Offer` rows through the
  shared persistence, an already-claimed offer is skipped, an unhealthy
  session stops before discovery, and a sessionless store with nothing free
  still opens no browser. Also Prime's claim loop at the same level: one
  click then only reads, a revealed key comes back on the result with its
  store, and a link wall stops before any click, naming the missing link.
- **GOG's discovery plumbing, against the live service** (24 Aug 2026): the
  sections API (`sections.gog.com/v1/pages/2f`) answers a plain client with
  Trove's own user agent, its envelope and a section-content body were read
  live (`{"properties","colors"}`, product DTO with stable `id`, `slug`,
  `coverHorizontal`), `GIVEAWAY_SECTION` is a real section type in GOG's own
  bundle, and `adapters/gog.list_free_offers()` was **run live**: one request,
  200, zero offers - correct, because no giveaway was running. The parser was
  additionally exercised on the measured product DTO with the renderer's
  giveaway fields and produced a correct offer (stable id, product URL,
  UTC `ends_at`), and skips a body with no product id rather than inventing
  an identity. Also measured: `/giveaway/status` unauthenticated → 401
  `{"message":"Unauthorized"}`; `/user/data/games` signed out → 302 to
  `/en##openlogin`; `login.gog.com` → `/login` with `login[username]` and
  Google reCAPTCHA; `/giveaway` alone → 404.
- **itch.io discovery, against the live site** (24 Aug 2026): the on-sale
  JSON listing and its cell shape, the -100%-plus-zero-price filter, the
  volume that motivates the cap (16 of 36 first-page games at -100% at once),
  the sale-page end times and `data-game` buy-button shape, the
  attribute-order shuffle between responses (the trap in the per-store
  notes), that the listing answers a plain `Trove/0.1` user agent, and a
  full `list_free_offers()` run returning 11 offers with numeric ids,
  covers, UTC end times and claimability hints. The signed-in half is not
  verified - see below.
- The calendar export, against an in-memory database (the `tools/*_sim.py`
  pattern): both event shapes come out - an upcoming offer as its window with
  the seven-day fallback end, a currently-free offer as its deadline, an
  ended offer not at all - with RFC 5545 escaping, CRLF line ends, and the
  75-octet fold measured on a deliberately long summary. **Not yet imported
  into a real calendar app**; Google Calendar and Apple Calendar are the
  ones to try, and the strict parser of the two is Apple's.
- **The ledger's fold and the challenge's effect on an account**, by
  `tools/ledger_fold_sim.py` against a throwaway database: eleven attempts over
  three games fold to three rows with the right counts and the newest outcome
  on each, a limit counts games rather than attempts (so the fold is really in
  SQL), the outcome filter applies before the fold, `every_attempt=true` still
  returns all eleven, a `StoreChallenged` run is recorded `attention` with its
  reason and screenshot while the account's status is left untouched, and
  `scheduler._unpark_challenged` frees an account an older build parked while
  keeping the reason on it.
- That a claim row copies `image_url` off the offer when it is written
  (`runner._record`, same line as `title` and `kind`), read from the code
  path rather than assumed. Rows written before the column existed stay
  blank, and the ledger draws the art block either way so those rows keep
  their height.

- **That Playwright being attached is what raises Epic's checkout captcha, and
  that the bare-connection order completes in the container** (24 Nov 2026):
  the table under "Superseded the next day" above - five bare checkouts
  completed, two attached ones got a puzzle, interleaved on one profile copy -
  and the production sequence itself (Playwright session, close,
  `bare_session`, `claim_unattached`) claimed a free game with the verdict
  read from the store's entitlement API. The runner half is pinned by
  `tools/unattached_checkout_sim.py`.

**The checkout, as of Aug 2026 (from a real signed-in account):** the
`/purchase?offers=1-<ns>-<id>` URL reaches the checkout overlay in the driven
browser, and for a *free* game it reads "This is free. Add it to your library
to get started." with a single **"Add to library"** button - the age and EULA
consent folded into that click, no separate agreement step. So `PLACE_ORDER`
now leads with `Add to library`; `CONFIRMED` was broadened; and after the click
the claim falls back to checking the product page for ownership as ground
truth, because the confirmation wording is unknown and a missing banner is not
proof of failure. Seen but not on the free game: a "not compatible with your
device" notice with a "Continue" (the store's own "Get" flow shows it), stepped
past best-effort by `COMPAT_CONTINUE`. Verified from a watched run's screenshot;
the click-through in the *driven* browser then hit the captcha wall below.

**The driven click was tried, and Epic's captcha refused it (0.1.19).** "Add to
library" was clicked, Talon raised a captcha, a person solved it on the screen,
and `confirm-order` returned `400 epic.error.captcha.challenge.failed` with the
token attached. So the driven-browser checkout is settled: it reaches the order
and cannot complete it, and the remedy is the un-driven "Finish the claim here"
window. See the two paragraphs on it above.

**Written and NOT verified:**

- **The unattached checkout on a real weekly giveaway.** Every bare pass on
  24 Nov was a *permanently free* game. They share the giveaway's Talon flow
  and site key, but the one bare-CDP attempt on a giveaway itself (Mark of the
  Deep, 23 Nov, a different ad-hoc driver, hours after several attached
  attempts) did get a puzzle. So 26 Nov's giveaway (Bread and Fred) is the
  measurement: the run's log says "Epic checkout (unattached): …" at every
  step, and a captcha there is recorded exactly as before. If it does get one,
  compare with the same giveaway through `tools/epic_checkout_probe.py --net`
  on a desktop before concluding anything. Also unproven through `run_account`
  on the live install (it was exercised as a script against a profile copy),
  and the add-on / base-game ordering has only run in the sim.

- **Everything session-bound in `adapters/prime.py`.** There is no Prime
  account here and the signed-out page is an empty shell, so there was no DOM
  to read selectors off: the signed-in/signed-out markers, the challenge
  markers, the offer-card scan (`_SCAN_CARDS_JS` and the id/title extraction),
  the claim button labels, the "Claimed" state `is_owned` reads, the key
  reveal, and the link-wall detection are all written from the frontend's
  known `data-a-target` convention plus generous fallbacks - reasoning, not
  observation. Every step logs what it actually found (card counts, shapes,
  attributes, skip reasons), and everything unrecognised fails safe: no stable
  id skips the card with a log line, an unreadable page is `None` never
  `False`, an unrecognised post-click state is `NeedsAttention` with a
  screenshot. **The first run against a real Prime account is the
  measurement**; fix the tables at the top of `prime.py` against its log, the
  way Epic's `PLACE_ORDER` gets fixed from a watched run, and note here which
  host (gaming.amazon.com or luna.amazon.com) the real page was on.

- **The automatic finish (`auto_finish`), on a real claim.** The first
  end-to-end claim was finished by pressing Done. The display watch that should
  make that unnecessary - close the window when the browser has had no window
  for eight seconds - is written against exactly what that claim's log showed
  (a live Chrome process with its window gone). **It has now been seen to
  fire, in simulation (0.1.23):** `tools/auto_finish_sim.py` produces the
  exact end-state (`xdotool windowunmap` with the process alive, the state
  verified rather than assumed) and asserts the latch held while a window was
  visible, `on_closed` ran inside the poll budget and not before it, the
  browser was terminated and the profile lock actually reopened. Rehearsed
  green on a bare Xvfb with Chromium standing in for Chrome (`--class=chrome`
  forced; real Chrome's WM_CLASS `Google-chrome` matches `window_titles` on
  its own - and note the corollary: a plain-named Chromium un-driven window
  would never arm the watch, failing safe to "press Done", which cannot occur
  in the shipped container since the image installs real Chrome), and the
  smoke workflow runs the same sim against the real image on every push. What
  is still unproven is the thing itself: the watch firing on a real claim,
  where it is Epic taking the window away rather than xdotool. If it does
  not, its own log line says what was on the screen instead, which is the
  measurement to write the next version against. Pressing Done is unaffected
  either way.
  (a live Chrome process with its window gone) but has not itself been seen to
  fire. If it does not, its own log line says what was on the screen instead,
  which is the measurement to write the next version against. Pressing Done is
  unaffected either way.
- **The itch.io signed-in flow - now claimed for real (22 Nov 2026), so read
  this as history.** Run 789 on the live install claimed three games (The
  Noise Inside, Family Manners, MOLOKAUST) and recorded six already owned.
  Before that, discovery was measured (see the
  per-store notes) and everything behind a login was not, because there is no
  itch.io account here: the signed-in header markers `health` reads, the
  "You own this" ownership banner, the claim control on the download page,
  and therefore the whole `claim()` walk from "Download or claim" through
  "No thanks, just take me to the downloads" to a `claimed` row. All of it
  fails safe - unknown ownership answers `None`, an unrecognised page stops
  with a screenshot, a missing claim control is `not_eligible` with a
  sentence rather than a failure - and the selector tables at the top of
  `adapters/itchio.py` are the one place to fix what the first real account
  disproves. ItchClaim proves the underlying claim works over plain
  authenticated HTTP; Trove's driven-browser version of it is unproven, and
  the first signed-in run is the measurement.
- **A second claim of any kind.** One claim is one sample: it proves the path
  exists, not that it is reliable. The next weekly giveaway is the test.
- **The 0.1.23 unattended hardening, against a live week.** The pieces are
  tested at the unit level against throwaway databases (blocked checkouts do
  not park and are unparked on start, the sweep expires and reminds exactly
  once, the pull-forward moves only healthy accounts and only on a genuinely
  new drop, upcoming rows never enter a claim run) and the upcoming parser is
  measured against the live endpoint - but none of it has yet run through a
  real giveaway week: the drop firing the pull-forward, the reminder landing
  in Discord, an unfinished checkout actually expiring. The next Thursday is
  the measurement. One deliberate behavior worth knowing before it surprises
  somebody: a run whose checkout is blocked *skips* that offer on every later
  run rather than re-driving it, so the ledger shows no new rows for it -
  that is the app declining to hammer Epic with challenge attempts, not a
  run failing to see the offer.
- **The DLC page-reading half.** The add-on/base-game *data* is measured off
  the live endpoint (see the Epic notes), and the URL fix is proven against it.
  What is written from reasoning rather than observation is what
  `inspect_base_game` reads off the base game's **page**: that the CTA says
  "Get" / "Buy Now" / "In Library", and that the offer id appears in the page as
  a purchase link. Both fail safe - an unreadable page means "could not tell",
  which skips the add-on with that written in the ledger rather than claiming
  blind - and both log what they found, so the Mage Bundle run is the
  measurement. Fix them there rather than guessing again.

  One half of this has now had a first contact with reality and was wrong: the
  page was left on the **Add-ons tab**, so the game's button was not on it (see
  the Epic notes). That is fixed and the tab click is written from the report
  rather than from a screenshot, so it is itself unproven. The `cta=` and
  `claimable=` values in the `Epic: %r needs %r` log line are what say whether
  the rest of it reads correctly; that line is the thing to look at next.
- **Everything GOG-specific that needs a live giveaway or a signed-in GOG
  session.** No giveaway was running and no GOG account was signed in when the
  adapter was written, so the following are code-derived (from GOG's own
  bundle, which was read rather than guessed at) and not yet observed:
  the giveaway *section body* itself (the parser is written against the
  renderer's exact reads: `properties.endDate`,
  `properties.product.{title,slug,coverHorizontal}`, plus the measured
  sibling-section product DTO for `id`); the banner selectors
  (`#giveaway`, `.giveaway__button` "Add to library",
  `giveaway__content--claimed`, the success and error texts - all verbatim
  from the renderer's template, never seen rendered); the signed-in shape of
  `/user/data/games` (an `owned` list - community knowledge; the signed-out
  redirect is measured, the signed-in half is parsed defensively and an
  unexpected shape reads as "could not tell"); the signed-in
  `/giveaway/status` body (`{"isClaimed": bool}`, from the store's own
  handler code); and whether GOG ever challenges the driven browser at the
  claim (the guard raises `CheckoutBlocked` to the un-driven window if it
  does, the already-proven remedy). Each of these logs what it actually
  found, so the first live GOG giveaway on a signed-in account is the
  measurement - fix the selectors and shapes from that run's log rather than
  re-deriving them.
- **That waiting out Epic's interstitial works.** The 25-second wait
  (`epic._wait_out_challenge`) is reasoned from what a Cloudflare managed
  challenge does - run itself, score the browser, hand back - and not from
  watching one do it here. The live report it was written against is a
  screenshot of "One more step / Please complete a security check to continue"
  that was still up when the check gave its verdict 1.5 s in; nobody has since
  seen one clear itself, or seen one still there at 25 s. Both outcomes are
  logged with the page title and URL, which is the measurement to write the
  next version against. What *is* settled is that the account is no longer
  parked either way, so the loop that made this urgent cannot recur.
- **Whether headed actually beats headless** against Epic's detection. CLAUDE.md
  asked for this to be measured and it has not been. Headed is the default as
  the conservative guess. Measuring it is a good early task and needs a signed-in
  account to be meaningful.
- **A claim run, or a sign-in, inside the container.** The smoke workflow
  proves the container starts and the browser is whole; it cannot sign in to
  a store, so whether Epic lets the container's un-driven window through, and
  whether a scheduled run from a container address is challenged, are still
  open and depend heavily on the address. The first real deployment answers
  them; `python -m app.diagnose` and the account's screenshots are the
  evidence to keep.
- **That the screen view keeps up with a real x11vnc and a real Chrome on
  it.** It has been proven end to end against a fake RFB server (below) - the
  dialog opens, the frame draws, pointer and key events arrive - but not yet
  against the container's own display with a page moving on it. The first
  person to do so should note here whether the picture keeps up and whether
  keyboard layout survives: noVNC sends X keysyms from `keydown`, so an umlaut
  typed on a real keyboard is the test again. (Playwright's `keyboard.type` is
  *not* that test: it delivers non-ASCII via `insertText`, which has no
  keydown, so the fake server saw `a` and Enter and never the `Ä`.)
- **That the mouse fix makes a Turnstile checkbox pass.** It does not, on its
  own: the checkbox still looped after it, and the codec fingerprint was the
  real cause. The defect it fixed was real - every pointer move was arriving as
  a left-button drag - and the corrected events are proven, so it stays. It is
  simply not the thing that unblocked the challenge, and the two should not be
  confused in a commit message.
- **That the live view can ever pass an interactive challenge.** It could not
  on the bundled Chromium and there is no reason to think it can on Chrome; the
  un-driven window exists because of that. If a future session wants to claim
  otherwise it needs a screenshot of a ticked checkbox, not an argument.
- **The Steam adapter's free-to-keep branch and everything page-side that
  needs a session or a live promotion.** No free-to-keep promo was running on
  24 Aug 2026 (`total_count: 0`, and they are rare), so the following are
  written from the measured field *shapes* and community knowledge, not from
  observation, and every one fails safe (skip + log, or stop + screenshot,
  never a claim): that a 100 %-off game's `appdetails` really answers
  `discount_percent: 100, final: 0` (the identification `_confirm_free_to_keep`
  requires — if a real promo presents differently, discovery skips it and the
  log line names the appid to measure); that a free *weekend* keeps its real
  price in `price_overview` (the reasoning for how the two are told apart);
  the exact purchase block a 100 %-off game renders and therefore the
  `ADD_TO_ACCOUNT` selector that will match it; the post-click confirmation
  wording (`CONFIRMED` — ownership is the ground truth, Epic's pattern, so a
  wrong guess costs one extra page load); the owned marker
  (`game_area_already_owned` / "already in your Steam library", which only
  renders signed-in); and `#account_pulldown` as the signed-in marker (its
  signed-out *absence* is measured; its signed-in presence is not). The first
  live promotion against a signed-in account is the measurement for all of
  it, and `steam.py`'s log lines say what was actually found.
- **Focus emulation.** `Emulation.setFocusEmulationEnabled` is called for both
  the live view and runs, and on headed Chromium on Windows it changes nothing
  measurable: `document.hasFocus()` was already `true` with the window
  backgrounded and minimised. It is kept for the container case, which has not
  been measured. It is not the reason anything works.

## Things that will look like shortcuts and are not

- Storing store passwords and logging in on every run. It is the thing bot
  detection is looking for, and it is what turns a missed claim into a locked
  account. (The stored sign-in details are not this: they are typed at the
  person's request, or by the 0.1.46 automatic sign-in only after a check
  found the session gone, at most twice a day, reading the form, stopping at
  any captcha or refusal. Keep those limits.)
- Running the browser headless because it is easier in Docker. Measure it before
  relying on it.
- Retrying a failed claim in a loop. One attempt, then the attention queue.
- Treating "already owned" as a failure. It is the normal steady state, and the
  UI should say so quietly rather than in `critical`.
- Colouring a status with the accent, or filling a selected row with it. §2.4 is
  a closed list and this app has more status than most.
- Reading a reason back out of the sentence written for a person. `not_eligible`
  is one outcome with several causes that read identically on a card - "Not
  claimed yet" - and they are not the same news: an add-on whose game costs
  money will never be claimed by waiting, while one skipped because a check
  could not be read might be claimed on the next run. `Claim.reason_code`
  carries the cause as a word beside `detail`'s sentence, `ClaimResult` lets an
  adapter name its own, and `BLOCKED_LABEL` in the frontend turns it into the
  few words a card has room for, with the sentence on the tooltip. An unknown
  code falls back to "Not claimed yet" on purpose - a build that learns a
  reason before the interface does should say the vague true thing rather than
  print a code - and so does a row written before the column existed.
- Putting `min-w-0` on a flex child that holds a fixed-size thing. `StoreBadge`
  had it on its wrapper for both shapes, and with the **mark alone** beside a
  long line the wrapper collapsed towards zero while the `svg` kept its
  `shrink-0` and spilled out, painting the store mark over the sentence next to
  it. Reported on "Needs a hand" with a long failure reason; proved by putting
  the old class back on the live page and measuring - **wrapper 11px, mark
  overlapping the text by 1px**, and only on the row whose text was long enough
  to squeeze it. With the fix, 18px and a 6px gap on every row. The two shapes
  want opposite things: with a name it *must* stay shrinkable so the name can
  truncate, so the class is chosen per shape rather than shared.
- Leaving out the artwork block when there is no artwork. `components/ui.Art`
  always draws it and puts the **store's mark** in it when there is no picture,
  because `.art` is a filled panel and an empty one reads as a picture that
  failed to load. The ledger used to omit the block entirely, so rows without a
  poster slid left while the account page drew an empty one - the same claim,
  two shapes, neither deliberate. It also falls back to the mark when a stored
  poster URL stops resolving (`onError`), which a pruned store CDN will do: the
  browser's own broken-image glyph looks like a fault in Trove. Seen on a
  seeded row while checking the component, which is why it is written down
  here rather than guessed at later.
- Stating the version anywhere but `backend/app/__init__.py`. The sidebar used
  to carry `const VERSION = '0.1.0'` of its own, so upgrading the backend to
  0.1.4 left the interface reporting 0.1.0 and a correct upgrade looked like a
  failed one. It reads `/api/health` now, which is the build actually serving
  the page - so a stale cached bundle reports the *server's* version rather
  than its own. `frontend/package.json` no longer carries a version field at
  all. The release workflow checks the one remaining number against the git tag.
- Letting a naive datetime out of the API. SQLite returns every stored datetime
  without an offset, and `new Date()` reads an offset-less string as *local*
  time, so a run that just finished read as "2 hours ago" on a UTC+2 machine.
  `schemas.Read` stamps UTC on the way out; new read models inherit it.
- Returning a stored secret to the browser "because the form needs it". The
  webhook comes back as `__set__` and sending that back means "leave it alone".

The Docker Hub description is written from `README.md` by `.github/workflows/dockerhub-description.yml` on every push to `main` that touches the README or its pictures (`tools/dockerhub_readme.py`, master copy in Design-Principles, turns the HTML into Markdown and fails on HTML it cannot turn). There is no hand-kept copy; the short description is the GitHub repository's. The token must be a Read/Write/Delete personal access token.
