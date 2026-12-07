"""Epic Games Store.

The weekly giveaway is the main event of this whole app, so this is the first
adapter and the one the others are written against.

**Discovery is free and needs no account.** Epic publishes its own promotions
as public JSON at `freeGamesPromotions`, which is what the store's own front
page reads. No key, no session, no browser. That is the boundary CLAUDE.md
asks for: the app can know what is free without spending a session finding out,
and the browser only wakes up when there is something to claim.

The filter is two conditions and it needs both. `promotions.promotionalOffers`
being non-empty means a promotion is *running now* rather than announced for
next week, and `price.totalPrice.discountPrice == 0` means the promotion makes
it free rather than merely cheaper. Checked against the live endpoint: at the
time of writing, "Epic Mage Bundle" has a discount price of 0 with no current
offer (it is next week's), and every upcoming giveaway still shows its full
price. Either condition alone claims the wrong thing.

**Claiming needs a real browser.** Epic's checkout is behind bot detection even
at a price of zero, and the implementations in the wild all drive a browser
rather than the GraphQL API for exactly that reason. The flow is: open the
purchase URL for the offer, place the order, agree to whatever Epic wants
agreed to, and read the result off the page.

A caveat this file must carry until it is not true. The JSON endpoint above is
verified against the live service. The **selectors in the claim flow are
not** - they were written from how the flow is known to work and have not been
run against a signed-in account, because there is no account to run them
against here. They are therefore all in one table at the top, each with what it
is looking for, so the first person with an account can fix them in one place
rather than hunting through the flow. Anything unrecognised stops the run and
files the account for attention with a screenshot, which is the correct
behaviour whether the page changed or the selector was always wrong.
"""
from __future__ import annotations

import asyncio
import logging
import re
from datetime import datetime, timezone

import httpx
from playwright.async_api import Page, Response, TimeoutError as PlaywrightTimeout

from ..browser import (
    StoreUnavailable,
    refusal_reason,
    CheckoutBlocked,
    NeedsAttention,
    StoreChallenged,
    is_challenge_title,
    screenshot,
    screenshot_name,
)
from .base import (
    BaseAdapter,
    BaseGame,
    ChallengeWaiter,
    ClaimResult,
    FreeOffer,
    Requirement,
    SignInForm,
    SignInStep,
)

logger = logging.getLogger(__name__)

# The store's own promotions endpoint. The `-ipv4` host is the one that answers
# reliably from a container with no IPv6 route; the plain hostname resolves to
# an IPv6 address that a default Docker network cannot reach, which presents as
# a hang rather than an error.
PROMOTIONS_URL = (
    "https://store-site-backend-static-ipv4.ak.epicgames.com/freeGamesPromotions"
)

STORE_ROOT = "https://store.epicgames.com"
# The country decides which promotions are listed and what the prices are, and
# a giveaway is not always the same in every region. This is the one place it
# is stated.
LOCALE = "en-US"
COUNTRY = "US"


def _purchase_url(namespace: str, offer_id: str) -> str:
    """The checkout page for one offer.

    Going straight here rather than to the product page and clicking "Get" is
    deliberate: the product page renders the same checkout inside an iframe,
    and driving a cross-origin iframe adds a frame lookup that breaks whenever
    Epic changes the container. This is the same URL that button navigates to.
    """
    return (
        f"{STORE_ROOT}/purchase"
        f"?highlightColor=0078f2&offers=1-{namespace}-{offer_id}"
        f"&orderId&purchaseToken&showNavigation=true"
    )


# ── The selectors ───────────────────────────────────────────────────────────
#
# Every string Epic could change, in one table. Each is a Playwright selector
# and each is tried in order until one is visible, because Epic runs several
# variants of the checkout at once and a single selector has never survived a
# year.
#
# UNVERIFIED against a signed-in account. See the module docstring.

# The account is signed out. Any of these on the page means the session is gone
# and no amount of clicking will fix it: the user has to sign in by hand.
SIGNED_OUT = [
    'a[href*="/login"]:has-text("Sign In")',
    'button:has-text("Sign In")',
    '#login-with-epic',
]

# The account is signed in. Epic's header shows an account button once there is
# a session.
SIGNED_IN = [
    '[data-testid="user-avatar"]',
    'button[aria-label*="Account"]',
    'a[href*="/account/personal"]',
]

# A challenge only a person can answer. Finding one of these is not a failure
# and not something to retry: it is the attention queue, immediately.
CHALLENGE = [
    'iframe[src*="hcaptcha"]',
    'iframe[src*="arkoselabs"]',
    'iframe[title*="captcha" i]',
    'iframe[title*="challenge" i]',
    '#h_captcha_challenge_login_prod',
    'text=/verify (your|it.s) you/i',
    'text=/security check/i',
]

# How long a challenge is given to answer itself before it is called one.
#
# Not every "security check" wants a person. Cloudflare's managed challenge -
# the "One more step / Please complete a security check to continue" page Epic
# serves - usually runs in the background, scores the browser and hands back to
# the store within a few seconds, with nothing on it to click. The check used
# to read the page 1.5 s after it loaded and file the account for attention on
# the strength of that, which is how a page that would have cleared itself
# became "Epic is showing a challenge that needs a person" - and then a loop of
# sign in, check, challenge, sign in again.
#
# So: see one, wait for it. Waiting costs a run a few seconds it was going to
# spend anyway; not waiting costs a giveaway.
CHALLENGE_SETTLE_S = 25.0

# What the account is told when the challenge is still there at the end of
# that. It names both remedies the app already has, because "needs a person"
# on its own sends somebody to sign in again - which is the one thing that
# does not help, since the session is usually not what was refused.
CHALLENGED_REASON = (
    "Epic put a security check in front of Trove's own browser and it was "
    "still there after {seconds:.0f} seconds. This is Cloudflare judging the "
    "browser and the address, not your account, so the session behind it may "
    "be fine - Trove has left it alone and will try again on the next run. If "
    "it keeps happening, open the account with “Sign in here” (that "
    "window is a plain Chrome the checks do accept) or start a fresh browser "
    "profile."
)

# The button that places a zero-price order. Epic runs several checkouts at
# once and renames this button often, so this list is long on purpose and is
# the first thing to extend when a claim stops with "could not find the button
# that places the order". Watch a run (Run and watch) to read the real label
# off the screen, then add it here.
PLACE_ORDER = [
    # The current one, verified from a real checkout (Aug 2026): a free game's
    # purchase overlay says "This is free. Add it to your library to get
    # started." with a single "Add to library" button, and the age/EULA consent
    # is folded into that click rather than a separate step. This is the button
    # that actually claims, so it leads.
    'button:has-text("Add to library")',
    'button:has-text("Add To Library")',
    'button:has-text("Add to Library")',
    # Older and paid-flow variants, kept because Epic runs several checkouts at
    # once and renames this button often. Extend this list, do not replace it.
    'button:has-text("Place Order")',
    'button:has-text("Get Now")',
    'button:has-text("Confirm")',
    'button[data-testid="purchase-cta-button"]',
    '[data-testid="purchase-cta-button"]',
    'button.payment-btn',
]

# A device-compatibility notice ("This product is not compatible with your
# current device") that Epic can put up before the checkout button. It is a
# warning, not a challenge, and the store's own "Get" flow shows a "Continue"
# to move past it. Dismissed best-effort; absent for most games and for the
# free game verified in Aug 2026, which went straight to "Add to library".
COMPAT_CONTINUE = [
    'div[role="dialog"] button:has-text("Continue")',
    'button:has-text("Continue")',
]

# Epic asks for agreement to a refund policy or an end user licence before the
# order goes through. It is one click and it is not a challenge.
# The consent buttons Epic puts up mid-checkout: the "Right of Withdrawal"
# dialog ("I accept"), an EULA ("I Agree"), a refund notice ("Accept"). Verified
# Aug 2026: a free claim shows the Right of Withdrawal dialog after "Add to
# library" (and after the captcha, when there is one), and the order only goes
# through once it is accepted. Dialog-scoped variants lead so the click lands on
# "I accept" and never on the "Cancel" beside it. "Accept" is a substring, so it
# also catches "I accept".
ACCEPT = [
    'div[role="dialog"] button:has-text("I accept")',
    'div[role="dialog"] button:has-text("I Accept")',
    'div[role="dialog"] button:has-text("Accept")',
    'div[role="dialog"] button:has-text("I Agree")',
    'button:has-text("I accept")',
    'button:has-text("I Agree")',
    'button:has-text("Accept")',
]

# The order went through.
CONFIRMED = [
    'text=/thank you for (your order|buying)/i',
    'text=/thanks for your (order|purchase)/i',
    'text=/order (complete|confirmed|successful)/i',
    'text=/success/i',
    'text=/(in|added to) your library/i',
    'text=/you now own/i',
    '[data-testid="purchase-confirmation"]',
]

# The account already has it. Epic says so on the product page and refuses the
# purchase page outright.
OWNED = [
    'text=/in library/i',
    'text=/you (already )?own this/i',
    'text=/owned/i',
]

# The offer cannot be claimed by this account: wrong region, age rating,
# already-redeemed. Not a failure of the app.
NOT_ELIGIBLE = [
    'text=/not available in your region/i',
    'text=/cannot be purchased in your (region|country)/i',
    'text=/this product is not available/i',
]

# The product page's call to action, which is how a person tells at a glance
# whether they can have a game: "Get" for a free or free-to-play title, "Buy
# Now" (or a price) for a paid one, "In Library" once it is owned. Read rather
# than clicked - this is the DLC prerequisite check, not a purchase.
PRODUCT_CTA = [
    '[data-testid="purchase-cta-button"]',
    'button[data-testid="purchase-cta-button"]',
    'aside button:has-text("Get")',
    'aside button:has-text("Buy Now")',
    'button:has-text("Buy Now")',
    'button:has-text("Get")',
]

# A product page's tab bar. An add-on and the game it belongs to are the *same
# product page* on Epic - the add-on is the "Add-ons" tab, the game is
# "Overview" - so arriving from an add-on can leave the page showing the add-on
# tab, where the game's own "Get" button is not. Clicking through to Overview is
# what a person does, and it is the difference between finding the game's button
# and reporting that there wasn't one. Role-scoped selectors lead so this can
# only ever hit a real tab and not a stray "Overview" link in the page body.
OVERVIEW_TAB = [
    '[role="tab"]:has-text("Overview")',
    'a[role="tab"]:has-text("Overview")',
    'button[role="tab"]:has-text("Overview")',
    'nav a:has-text("Overview")',
]

# A price on the product page, for saying *how* paid a base game is when a DLC
# is skipped over it. Any currency: the account's country decides the symbol.
PRODUCT_PRICE = [
    '[data-testid="purchase-discount-price"]',
    '[data-component="PriceLayout"]',
    'span:has-text("$")',
    'span:has-text("€")',
    'span:has-text("£")',
]

# An error Epic raises while processing the order - the "An error occurred while
# trying to process your request. Please check your network connection and try
# again." toast. Seen after the order button was clicked a second time while the
# first order was still in flight; the checkout loop now avoids that, and if the
# error appears anyway it is shown rather than clicked into again.
ERROR = [
    'text=/error occurred while trying to process your request/i',
    'text=/please check your network connection/i',
]


# ── The checkout with nothing attached ───────────────────────────────────────
#
# Measured in the container, 24 Nov 2026, on a copy of the live account's
# profile, the same free game minutes apart: driven through the run's
# Playwright session the order raised an interactive hCaptcha (twice); driven
# over a bare DevTools socket the same Talon flow (`checkout_free_prod`, the
# same site key) answered `getcaptcha` silently and `confirm-order` came back
# `COMPLETED` (three of three). So the order is placed over `barecdp`, in a
# Chrome Playwright never touched. See `claim_unattached`.

# What the checkout tab shows, read in one go. It only reads.
_BARE_STATE_JS = r"""(() => {
  const vis = el => { const r = el.getBoundingClientRect(); const s = getComputedStyle(el);
    return r.width > 2 && r.height > 2 && s.visibility !== 'hidden' && s.display !== 'none'; };
  const mid = el => { const r = el.getBoundingClientRect(); return [r.x + r.width / 2, r.y + r.height / 2]; };
  const buttons = [...document.querySelectorAll('button')].filter(vis)
    .map(b => ({text: (b.innerText || '').replace(/\s+/g, ' ').trim().slice(0, 40), disabled: !!b.disabled,
                at: mid(b), dialog: !!b.closest('[role=dialog]')}))
    .filter(b => b.text);
  // A challenge somebody has to answer is a frame with a puzzle in it. The
  // check that passes by itself also loads hCaptcha frames, but they stay
  // tiny or hidden - so size is what tells the two apart.
  const captcha = [...document.querySelectorAll('iframe')].some(f => {
    const r = f.getBoundingClientRect();
    return /hcaptcha|arkoselabs|captcha|challenge/i.test((f.src || '') + ' ' + (f.title || ''))
      && vis(f) && r.width > 200 && r.height > 200; });
  const text = (document.body ? document.body.innerText : '').replace(/\s+/g, ' ');
  return {url: location.href, title: document.title, buttons, captcha, text: text.slice(0, 600)};
})()"""

# The store's own answer to "does this account have this offer": the request
# its product pages make, with the CSRF cookie it sets for that purpose.
# Measured 24 Nov 2026: `OWNED`, `AVAILABLE` or `MISSING_PREREQUISITES`.
_BARE_ENTITLEMENT_JS = r"""(async (offerId, sandboxId) => {
  try {
    const cookie = document.cookie.split('; ').find(c => c.startsWith('egs-csrf='));
    if (!cookie) return null;
    const response = await fetch('/proxy/api/purchase/offer-entitlements', {
      method: 'POST', credentials: 'include',
      headers: {'content-type': 'application/json', 'x-csrf-token': decodeURIComponent(cookie.slice(9))},
      body: JSON.stringify({offers: [{offerId, sandboxId}]})});
    if (!response.ok) return null;
    const result = ((await response.json()).results || [])[0];
    return result ? result.status : null;
  } catch (e) { return null; }
})"""

# The button that places the order, and the consent that can follow it, by the
# words on them - the same wording as PLACE_ORDER and ACCEPT above.
_BARE_ORDER = ("add to library", "place order", "get now")
_BARE_CONSENT = ("i accept", "i agree", "accept")
_BARE_ERROR = re.compile(
    r"error occurred while trying to process your request|please check your network connection", re.I
)
_BARE_NOT_ELIGIBLE = re.compile(
    r"not available in your region|cannot be purchased in your (region|country)|this product is not available", re.I
)

# How long the whole checkout is given, and how long the library is given to
# show the game once the order has gone in.
UNATTACHED_CHECKOUT_S = 90.0
BARE_READ_EVERY_S = 1.5
BARE_BEFORE_CLICK_S = 0.9
UNATTACHED_CONFIRM_S = 30.0

CAPTCHA_UNATTACHED_REASON = (
    "Epic put up a captcha to finish this order. Trove does not answer "
    "captchas, so this one claim has to be finished by hand in the sign-in "
    "window, the same browser you signed in with. Press “Finish the "
    "claim here”."
)


# Epic's own backend hosts, the ones the checkout talks to rather than the
# CDN/Cloudflare front. A failure here - not on the store page - is what shows
# as "an error occurred, check your network connection", and the `.ol.` hosts
# are the ones this app has already seen resolve to an IPv6 address a container
# cannot reach (discovery uses an `-ipv4` host for the same reason).
_EPIC_BACKEND = (
    ".ol.epicgames.com",
    "payment-website-pci",
    "account-public-service",
    "eulatracking",
    "/purchase/",
    "store.epicgames.com/graphql",
)


def _is_epic_backend(url: str) -> bool:
    return any(fragment in url for fragment in _EPIC_BACKEND)


def _net_note(net_errors) -> str:
    """A sentence naming the failed backend requests, for an attention reason."""
    if not net_errors:
        return ""
    # The last few are the ones that matter; the order request is last.
    tail = "; ".join(net_errors[-3:])
    return f" The failing request(s): {tail}."


async def _goto(page: Page, url: str) -> Response | None:
    """Navigate, tolerating a navigation the page replaced under us.

    Epic redirects during load - a locale redirect, a sign-in bounce, and
    Cloudflare's interstitial handing back to the store - and Playwright reports
    a navigation that the renderer superseded as `net::ERR_ABORTED`, even though
    the browser is now sitting on a perfectly good page. Treating that as a
    failure made a healthy signed-in account read as a broken one: measured, a
    session check on a real profile raised ERR_ABORTED and returned a 500 while
    the store had in fact loaded.

    So an abort is not an error here. It is a cue to wait for whatever replaced
    it and let the caller judge the page it actually got. A timeout still
    raises, because that genuinely means nothing arrived.
    """
    try:
        return await page.goto(url, wait_until="domcontentloaded")
    except PlaywrightTimeout:
        raise
    except Exception as exc:
        if "ERR_ABORTED" not in str(exc):
            raise
        logger.debug("Navigation to %s was superseded; reading where we landed.", url)
    try:
        await page.wait_for_load_state("domcontentloaded", timeout=15000)
    except Exception:
        pass


async def _first_visible(page: Page, selectors: list[str], timeout_ms: int = 1500):
    """The first visible element matching any of these selectors, or None.

    **All the selectors are waited on together, in one `timeout_ms`.** The old
    version waited the full timeout for *each* selector in turn, so asking "is
    there a captcha?" against seven selectors when there is none cost seven
    timeouts - about eight seconds - and the checkout loop paid that several
    times over. Playwright's `or_` unions the locators so a single `wait_for`
    watches all of them at once, and `filter(visible=True)` keeps a hidden
    element that happens to sort first in the DOM from masking a visible match.
    """
    # Poll all the selectors in priority order until one is visible or the
    # timeout passes. The order matters and must be honoured: the dialog-scoped
    # "I accept" has to win over a stray "Accept" elsewhere on the page, and the
    # real add-to-library button over a look-alike. `is_visible()` is an instant
    # check with no per-selector wait, so a whole round costs milliseconds; the
    # timeout is spent sleeping between rounds, not multiplied by the number of
    # selectors. So this is both correct (priority kept) and fast (an absent
    # group costs one timeout, not one per selector) - the earlier `or_` version
    # was fast but lost the order, which is what made it click the wrong thing.
    loop = asyncio.get_event_loop()
    deadline = loop.time() + timeout_ms / 1000
    while True:
        for selector in selectors:
            try:
                # `visible=true` and not `.first`: a locator's first match is
                # not necessarily a visible one. itch.io renders the sale
                # widget twice - a `visibility: hidden` 0x0 copy for the
                # narrow layout, then the real one - and taking `.first`
                # found the hidden copy, answered "not visible" and reported a
                # live 100% sale as ended. Ask Playwright for the first
                # *visible* match, which is what this function is called.
                locator = page.locator(f"{selector} >> visible=true").first
                if await locator.is_visible():
                    return locator
            except Exception as exc:  # a malformed selector is a bug, not a state
                logger.debug("Selector %r did not resolve: %s", selector, exc)
        if loop.time() >= deadline:
            return None
        await asyncio.sleep(0.1)


async def _wait_out_challenge(page: Page, seconds: float = CHALLENGE_SETTLE_S) -> bool:
    """Give a challenge that answers itself the time to do it.

    Returns True if the page came clear. This waits and looks; it never
    clicks, never types and never answers anything - a challenge that wants a
    person still gets one, it just has to prove it wants one by still being
    there at the end.

    What it is watching for is either half of the store's own page appearing
    (the account button, or the "Sign In" link) or the challenge markers going
    away, because Cloudflare hands back by navigating and the interstitial's
    markers go with it. It logs where it started and how long it took, so the
    next session reads a measurement rather than an impression.
    """
    loop = asyncio.get_event_loop()
    deadline = loop.time() + seconds
    started = loop.time()
    logger.info(
        "Epic: a security check is on the page at %s; giving it %.0fs to "
        "clear on its own.",
        page.url,
        seconds,
    )
    while loop.time() < deadline:
        await asyncio.sleep(1.0)
        # The store itself is back: nothing else needs asking.
        if await _first_visible(page, SIGNED_IN + SIGNED_OUT, timeout_ms=200):
            logger.info(
                "Epic: the security check cleared itself after %.0fs.",
                loop.time() - started,
            )
            return True
        # Or the markers have simply gone. A page mid-navigation throws inside
        # `_first_visible`, which swallows it per selector, so this can read
        # "clear" for an instant during the hand-back; the caller looks for the
        # store's own shapes next, and a page that is neither reads as
        # "could not tell" rather than as a challenge.
        if not await _first_visible(page, CHALLENGE, timeout_ms=200):
            logger.info(
                "Epic: the security check went away after %.0fs.",
                loop.time() - started,
            )
            return True
    return False


class EpicAdapter(BaseAdapter):
    store = "epic"
    display_name = "Epic Games Store"
    login_url = f"{STORE_ROOT}/{LOCALE}/"
    # Opened before Playwright attaches, so Cloudflare's check on the store can
    # pass with nothing attached - measured to be the difference between a
    # check that clears in seconds and one that never does. See
    # `browser._pass_check_unattached`.
    warm_url = login_url
    # The store's own "Sign in", not Epic's generic login page. Measured on the
    # live install, 22 Nov 2026: the button navigates to this URL, which hands
    # over to Epic's sign-in *for the store* and comes back to the store with
    # the store's session set. The generic `www.epicgames.com/id/login` used to
    # be here: it signs the person in to Epic and stops, so the store never got
    # a session of its own - a fresh EPIC_SSO in the profile, no store cookie
    # newer than August, and every check reading "signed out". It worked in
    # August only because the store could then pick the Epic session up
    # silently; now Epic's sign-in wants a "Welcome back, <name>" click first
    # (seen with Playwright and with bare CDP alike - it is the profile's
    # state, not the driver), which a silent pickup cannot give. Through the
    # store's own door the person makes that click themselves, in the window
    # Epic trusts. It is still the same email-first form underneath.
    signin_url = f"{STORE_ROOT}/login?state=%2F{LOCALE}%2F"
    # Measured, from the capture in the smoke workflow: Epic's login page is
    # email-first. One field and a Continue button; the password field does
    # not exist until Continue has been pressed, which is why the wait after
    # the Enter is seconds rather than milliseconds. The email field is
    # autofocused, so the sequence can start typing without clicking.
    sign_in_forms = [
        SignInForm(
            key="full",
            label="Email and password",
            description=(
                "One email field and a Continue button. Epic autofocuses it, "
                "so there is nothing to click first."
            ),
            steps=[
                SignInStep("email", "Typing your email…"),
                SignInStep("enter", "Continuing…", wait_ms=3000),
                SignInStep("password", "Typing your password…"),
                SignInStep("enter", "Signing in…", wait_ms=2500),
            ],
        ),
    ]
    sign_in_note = (
        "Tick “Remember me” before you press this. Without it Epic signs you "
        "in with a session cookie, which no profile can keep across a restart."
    )
    tagline = "The weekly free game"
    blurb = (
        "Claims the weekly giveaway. Sign in once through the live view and "
        "Trove reuses that session; it never stores your password."
    )

    REQUIREMENTS = [
        Requirement(
            name="A signed-in session",
            description=(
                "Sign in by hand once, with \"Sign in here\". Epic challenges "
                "a fresh login, so this is the step Trove cannot do for you."
            ),
        ),
        Requirement(
            name="Two-factor codes",
            description=(
                "If your account has two-factor sign-in, keep your "
                "authenticator to hand for that first sign-in."
            ),
            required=False,
        ),
    ]

    # ── Discovery ────────────────────────────────────────────────────────

    async def _fetch_elements(self) -> list[dict]:
        """The promotions payload's elements: one request, both lists in it.

        `freeGamesPromotions` carries this week's giveaway and next week's
        announcement in the same response, so the free and the upcoming
        parsers read the same shape and differ only in which promotion window
        they believe.
        """
        params = {"locale": LOCALE, "country": COUNTRY, "allowCountries": COUNTRY}
        async with httpx.AsyncClient(timeout=20.0) as client:
            response = await client.get(
                PROMOTIONS_URL,
                params=params,
                # Epic answers a bare client, but a request with no user agent
                # is the kind of thing that gets a CDN rule written about it.
                headers={"User-Agent": "Trove/0.1 (self-hosted free game claimer)"},
            )
            response.raise_for_status()
            payload = response.json()

        try:
            return payload["data"]["Catalog"]["searchStore"]["elements"]
        except (KeyError, TypeError):
            logger.error("Epic's promotions payload was not the shape expected.")
            return []

    async def list_free_offers(self) -> list[FreeOffer]:
        offers: list[FreeOffer] = []
        for element in await self._fetch_elements():
            offer = _parse_element(element)
            if offer is not None:
                offers.append(offer)
        return offers

    async def list_upcoming_offers(self) -> list[FreeOffer]:
        offers: list[FreeOffer] = []
        for element in await self._fetch_elements():
            offer = _parse_upcoming_element(element)
            if offer is not None:
                offers.append(offer)
        return offers

    # ── Session ──────────────────────────────────────────────────────────

    async def health(self, page: Page) -> tuple[bool, str]:
        response: Response | None = None
        try:
            response = await _goto(page, self.login_url)
        except PlaywrightTimeout:
            return False, "The Epic store did not load in time."

        if await _first_visible(page, CHALLENGE) and not await _wait_out_challenge(page):
            try:
                title = await page.title()
            except Exception:  # the page can be mid-navigation
                title = "?"
            logger.info(
                "Epic: the security check was still up after %.0fs "
                "(title %r, url %s).",
                CHALLENGE_SETTLE_S,
                title,
                page.url,
            )
            # Not `return False`: a challenge is a different answer from
            # "signed out", and the runner has to be able to tell, because
            # only one of the two is worth parking the account over.
            raise StoreChallenged(
                CHALLENGED_REASON.format(seconds=CHALLENGE_SETTLE_S)
            )
        if await _first_visible(page, SIGNED_IN, timeout_ms=4000):
            return True, "Signed in."
        if await _first_visible(page, SIGNED_OUT):
            return False, "This account is signed out. Sign in again with \"Sign in here\"."
        # Neither shape. Say so rather than guessing: an unrecognised page is
        # the thing that most often means Epic changed something, and reporting
        # it as "signed out" would send the user to sign in to no effect.
        refused = refusal_reason("Epic", response.status if response else None)
        if refused:
            # A 429 or 5xx page carries neither marker, and "could not tell"
            # would park the account over the store's own error.
            raise StoreUnavailable(refused)
        return False, "Could not tell whether this account is signed in."

    async def inspect_base_game(self, page: Page, offer: FreeOffer) -> BaseGame | None:
        """The game this add-on belongs to: is it owned, and can it be had free?

        A free DLC is only worth claiming if the account owns the game it
        extends, and Epic gives away add-ons for games it does not give away -
        the free "Epic Mage Bundle" is for Albion Online. So before spending a
        checkout on one, ask about the game.

        The relationship comes free with discovery: an add-on shares its
        namespace with its base game, and `catalogNs.mappings[productHome]` is
        the base game's page (measured Aug 2026). This loads that page once and
        reads three things off it, the way a person would:

        * **Owned** - the "In Library" marker, the same one `is_owned` uses.
        * **Free** - the call to action. "Get" means free or free-to-play; "Buy
          Now" or a price means paid. That is the store's own summary of the
          question, rather than a price parsed out of the markup.
        * **How to claim it** - the offer id, which the page carries in the
          purchase links it builds. Without it the game can be reported but not
          bought, which is still worth saying.

        Everything it could not establish stays `None`. A page that has changed
        shape produces "could not tell", and the runner then skips the DLC with
        that as the reason rather than claiming into the dark.
        """
        base_url = offer.extra.get("base_url")
        if not base_url:
            return None
        try:
            await _goto(page, base_url)
        except PlaywrightTimeout:
            logger.info("Epic: the base game's page (%s) did not load.", base_url)
            return BaseGame(title="the base game", url=base_url)

        await self._show_overview(page)

        title = None
        try:
            title = (await page.title() or "").split("|")[0].strip() or None
        except Exception:
            pass

        owned: bool | None = None
        if await _first_visible(page, OWNED, timeout_ms=3000):
            owned = True

        cta = await _first_visible(page, PRODUCT_CTA, timeout_ms=4000)
        cta_text = ""
        if cta is not None:
            try:
                cta_text = " ".join((await cta.inner_text() or "").split())
            except Exception:
                cta_text = ""
        lowered = cta_text.lower()

        free: bool | None = None
        if "in library" in lowered or "owned" in lowered:
            owned = True
        elif "get" in lowered:
            free = True
        elif "buy" in lowered or any(sym in cta_text for sym in "$€£¥"):
            free = False

        price_note = None
        if free is False:
            price = await _first_visible(page, PRODUCT_PRICE, timeout_ms=1500)
            if price is not None:
                try:
                    price_note = " ".join((await price.inner_text() or "").split())[:24]
                except Exception:
                    pass
            price_note = price_note or (cta_text[:24] or None)

        # Only work out how to claim it when it is free and not already owned.
        # `_base_offer_id` can end by pressing the page's own button to make
        # Epic name the offer, and that button on a *paid* game is "Buy Now" -
        # which must never be pressed. Trove does not buy anything.
        base_offer = None
        offer_id = (
            await self._base_offer_id(page, offer)
            if owned is not True and free is True
            else None
        )
        if offer_id:
            base_offer = FreeOffer(
                external_id=f"{offer.extra.get('namespace')}:{offer_id}",
                title=title or "the base game",
                url=base_url,
                kind="game",
                extra={
                    "namespace": offer.extra.get("namespace"),
                    "offer_id": offer_id,
                    "account_id": offer.extra.get("account_id"),
                },
            )

        logger.info(
            "Epic: %r needs %r - owned=%s free=%s cta=%r claimable=%s.",
            offer.title, title or base_url, owned, free, cta_text, bool(base_offer),
        )
        return BaseGame(
            title=title or "the base game",
            url=base_url,
            owned=owned,
            free=free,
            price_note=price_note,
            offer=base_offer,
        )

    async def _show_overview(self, page: Page) -> None:
        """Put the product page on its Overview tab, where the game's button is.

        An add-on and the game it extends share a product page: the add-on is
        the "Add-ons" tab and the game is "Overview". Arriving from an add-on
        can leave the page on the add-on's tab, and the game's own "Get" button
        is not on that tab - so the check would report "no button" for a game
        that has one, and the free game would never be claimed. Best-effort by
        design: a page already on Overview has nothing to click, and a page
        whose tabs have been renamed is no worse off than before.
        """
        tab = await _first_visible(page, OVERVIEW_TAB, timeout_ms=1200)
        if tab is None:
            return
        try:
            if (await tab.get_attribute("aria-selected")) == "true":
                return  # already the tab we want
        except Exception:
            pass
        logger.info("Epic: switching the product page to its Overview tab.")
        try:
            await tab.click(timeout=4000)
            await page.wait_for_timeout(1200)
        except Exception as exc:
            logger.debug("Could not switch to the Overview tab: %s", exc)

    async def _base_offer_id(self, page: Page, offer: FreeOffer) -> str | None:
        """The base game's offer id: asked of Epic rather than scraped from it.

        Epic's public catalog API refuses a plain HTTP client (measured: the
        store's GraphQL answers 403 to anything that is not a browser), so the
        only client that can see this is the signed-in page already open.

        Three ways, cheapest and most certain first:

        1. **A purchase link in the page**, which is unambiguous about what the
           id is for.
        2. **A single `offerId` the page carries for its own use** - only
           trusted when there is exactly one, so a page that lists add-ons
           alongside the game cannot hand back the wrong one.
        3. **Ask the store.** Press the game's own "Get" and read the URL Epic
           navigates to. This is the reliable one, because it is Epic building
           the link rather than Trove guessing at its markup - the first two
           depend on the id being *in* the HTML, and a page that builds its
           purchase URL in script has no such thing to find. Pressing "Get"
           opens the checkout; it does not order anything, and this is only
           reached when the game is free and about to be claimed anyway.
        """
        namespace = offer.extra.get("namespace")
        if not namespace:
            return None
        try:
            content = await page.content()
        except Exception as exc:
            logger.debug("Could not read the base game's page: %s", exc)
            content = ""

        found = re.search(rf"1-{re.escape(namespace)}-([0-9a-f]{{32}})", content)
        if found:
            return found.group(1)

        ids = set(re.findall(r'"offerId"\s*:\s*"([0-9a-f]{32})"', content))
        ids.discard(offer.extra.get("offer_id") or "")
        if len(ids) == 1:
            return ids.pop()

        return await self._offer_id_by_pressing_get(page, namespace)

    async def _offer_id_by_pressing_get(self, page: Page, namespace: str) -> str | None:
        """Press the product page's "Get" and read the offer id out of the URL."""
        cta = await _first_visible(page, PRODUCT_CTA, timeout_ms=2500)
        if cta is None:
            logger.info("Epic: no button on the base game's page to ask with.")
            return None
        before = page.url
        try:
            await cta.click(timeout=6000)
        except Exception as exc:
            logger.info("Epic: the base game's button could not be pressed: %s", exc)
            return None
        # Epic navigates to its own checkout; give it a moment and read where
        # it went. A checkout that opens in place still puts the offer in the
        # URL, which is the thing being asked for.
        for _ in range(12):
            await page.wait_for_timeout(500)
            found = re.search(rf"1-{re.escape(namespace)}-([0-9a-f]{{32}})", page.url)
            if found:
                logger.info("Epic: the store named the base game's offer itself.")
                return found.group(1)
            if "/purchase" in page.url and page.url != before:
                break
        # It may have rendered the checkout without changing the address; the
        # markup then carries the link even though it did not before.
        try:
            found = re.search(
                rf"1-{re.escape(namespace)}-([0-9a-f]{{32}})", await page.content()
            )
        except Exception:
            found = None
        if found:
            return found.group(1)
        logger.info("Epic: pressing the base game's button did not name an offer.")
        return None

    def checkout_url(self, offer: FreeOffer) -> str | None:
        """The purchase page for one offer, for the un-driven window to finish.

        The same URL a run drives to, opened this time in a browser with no CDP
        on it - the one Epic's Talon captcha will actually accept a solve from.
        """
        namespace = offer.extra.get("namespace")
        offer_id = offer.extra.get("offer_id")
        if not namespace or not offer_id:
            return None
        return _purchase_url(namespace, offer_id)

    async def is_owned(self, page: Page, offer: FreeOffer) -> bool | None:
        if not offer.url:
            return None
        try:
            await _goto(page, offer.url)
        except PlaywrightTimeout:
            return None
        if await _first_visible(page, OWNED, timeout_ms=3000):
            return True
        # Not finding the marker is not the same as not owning it: the page may
        # simply not have rendered the library state yet. The claim flow checks
        # again, and Epic itself refuses a second purchase.
        return None

    # ── Claiming ─────────────────────────────────────────────────────────

    async def claim(
        self, page: Page, offer: FreeOffer, waiter: ChallengeWaiter | None = None
    ) -> ClaimResult:
        namespace = offer.extra.get("namespace")
        offer_id = offer.extra.get("offer_id")
        if not namespace or not offer_id:
            return ClaimResult(
                outcome="failed",
                detail="This offer has no Epic namespace, so it cannot be claimed.",
            )

        # Watch Epic's backend requests, so a checkout that fails names the
        # request that failed instead of leaving us to guess. This is what turns
        # "an error occurred" into "POST .../confirm-order -> net::ERR_...".
        net_errors: list[str] = []

        def _on_request_failed(request) -> None:
            if _is_epic_backend(request.url):
                where = request.url.split("?", 1)[0]
                msg = f"{request.method} {where} -> {request.failure}"
                net_errors.append(msg)
                logger.warning("Epic backend request FAILED: %s", msg)

        def _on_response(response) -> None:
            try:
                if response.status < 400 or not _is_epic_backend(response.url):
                    return
            except Exception:  # a response object mid-teardown is not worth failing on
                return
            request = response.request
            where = response.url.split("?", 1)[0]
            net_errors.append(f"{request.method} {where} -> HTTP {response.status}")

            async def _detail() -> None:
                # Epic's *response* body is its own error message (not a secret),
                # and it says WHY a 400 is a 400 - a captcha it rejected, a field
                # it wanted. Whether the *request* carried a captcha token is the
                # other half; we log the yes/no, never the token itself.
                try:
                    body = (await response.text())[:400]
                except Exception:
                    body = "<body unavailable>"
                token_sent = False
                try:
                    post = request.post_data or ""
                    token_sent = any(
                        k in post.lower() for k in ("captcha", "talon", "token", "arkose")
                    )
                except Exception:
                    pass
                logger.warning(
                    "Epic backend %s %s -> HTTP %s | captcha-token-in-request=%s | response: %s",
                    request.method, where, response.status, token_sent, body,
                )

            try:
                asyncio.get_event_loop().create_task(_detail())
            except Exception:
                pass

        page.on("requestfailed", _on_request_failed)
        page.on("response", _on_response)
        try:
            return await self._claim(page, offer, waiter, namespace, offer_id, net_errors)
        finally:
            try:
                page.remove_listener("requestfailed", _on_request_failed)
                page.remove_listener("response", _on_response)
            except Exception:
                pass

    async def _claim(
        self, page, offer, waiter, namespace, offer_id, net_errors
    ) -> ClaimResult:
        url = _purchase_url(namespace, offer_id)
        try:
            await _goto(page, url)
        except PlaywrightTimeout:
            raise NeedsAttention(
                "Epic's checkout did not load. It may be under load, or the "
                "session may have expired." + _net_note(net_errors),
                await self._shot(page, offer, "checkout-timeout"),
            ) from None

        await self._guard(page, offer, waiter)

        if await _first_visible(page, OWNED, timeout_ms=2000):
            return ClaimResult(
                outcome="already_owned", detail="Already in your library."
            )
        if await _first_visible(page, NOT_ELIGIBLE, timeout_ms=1000):
            return ClaimResult(
                outcome="not_eligible",
                detail="Epic will not sell this to your account, usually a region limit.",
            )

        # Drive the checkout: click whatever it puts up next - Add to library,
        # then the Right of Withdrawal / EULA "I accept", a device-compat
        # "Continue" - until it confirms. A step-loop rather than a fixed
        # order, because Epic interleaves these differently per title and a
        # captcha can land between any two of them.
        outcome = await self._drive_checkout(page, offer, waiter, net_errors)
        if outcome is not None:
            detail = {
                "claimed": "Added to your library.",
                "already_owned": "Already in your library.",
                "not_eligible": "Epic will not sell this to your account, usually a region limit.",
            }[outcome]
            return ClaimResult(outcome=outcome, detail=detail)

        # No banner is not proof of failure - ownership is. Ask the product page
        # directly: if the account now owns it, the checkout worked whatever the
        # overlay said.
        if offer.url:
            logger.info("Epic checkout: no banner; checking the library directly.")
            try:
                await _goto(page, offer.url)
                if await _first_visible(page, OWNED, timeout_ms=6000):
                    logger.info("Epic checkout: %r is now in the library.", offer.title)
                    return ClaimResult(outcome="claimed", detail="Added to your library.")
            except PlaywrightTimeout:
                pass

        raise NeedsAttention(
            "The game was ordered but Trove could not confirm it landed in the "
            "library. Check the account before Trove tries again." + _net_note(net_errors),
            await self._shot(page, offer, "unconfirmed"),
        )

    # ── The order, with nothing attached ─────────────────────────────────

    unattached_checkout = True

    async def claim_unattached(self, port: int, offer: FreeOffer) -> ClaimResult:
        """Place the order over a bare DevTools socket. See `barecdp`.

        The same checkout `claim` drives, in the same phases - the order button
        once, a consent dialog whenever it appears, never the order button
        again - but in a Chrome Playwright was never attached to, which is the
        one Epic's check was measured to pass without asking anybody anything.
        The verdict is the store's own entitlement answer, not a banner.
        """
        from .. import barecdp

        namespace = offer.extra.get("namespace")
        offer_id = offer.extra.get("offer_id")
        if not namespace or not offer_id:
            return ClaimResult(
                outcome="failed",
                detail="This offer has no Epic namespace, so it cannot be claimed.",
            )
        async with barecdp.open_tab(port) as tab:
            return await self._claim_bare(tab, offer, namespace, offer_id)

    async def _bare_shot(self, tab, offer: FreeOffer, tag: str) -> str | None:
        account_id = int(offer.extra.get("account_id") or 0)
        return await tab.screenshot(screenshot_name(account_id, self.store, tag))

    async def _bare_entitlement(self, tab, namespace: str, offer_id: str) -> str | None:
        try:
            return await tab.evaluate(
                f"{_BARE_ENTITLEMENT_JS}({offer_id!r}, {namespace!r})"
            )
        except Exception as exc:  # a tab mid-navigation has no context to ask
            logger.debug("Epic entitlement read failed: %s", exc)
            return None

    async def _claim_bare(self, tab, offer, namespace, offer_id) -> ClaimResult:
        loop = asyncio.get_event_loop()
        await tab.navigate(_purchase_url(namespace, offer_id))
        started = loop.time()
        ordered = False
        consents = 0
        quiet_reads = 0
        asked_owned = False
        last_seen = None

        def named(state, wanted, dialog_first=False):
            found = [
                b for b in state["buttons"]
                if not b["disabled"] and any(b["text"].lower().startswith(w) for w in wanted)
            ]
            if dialog_first:
                found.sort(key=lambda b: not b["dialog"])
            return found[0] if found else None

        while loop.time() - started < UNATTACHED_CHECKOUT_S:
            await asyncio.sleep(BARE_READ_EVERY_S)
            try:
                state = await tab.evaluate(_BARE_STATE_JS)
            except Exception:
                state = None
            if not state:
                continue  # between documents; read again

            labels = [b["text"] for b in state["buttons"]]
            if labels != last_seen:
                last_seen = labels
                logger.info("Epic checkout (unattached): the page shows %s.", labels or "no buttons")

            if is_challenge_title(state.get("title")):
                # Cloudflare's own check, in front of the checkout. Give it the
                # time it is given everywhere else; it answers itself or not.
                if loop.time() - started > CHALLENGE_SETTLE_S:
                    raise StoreChallenged(
                        CHALLENGED_REASON.format(seconds=loop.time() - started),
                        await self._bare_shot(tab, offer, "challenge"),
                    )
                continue

            if state["captcha"]:
                logger.info(
                    "Epic checkout (unattached): a captcha is up after all; "
                    "stopping for the un-driven window."
                )
                raise CheckoutBlocked(
                    CAPTCHA_UNATTACHED_REASON,
                    await self._bare_shot(tab, offer, "captcha"),
                    offer_id=offer.external_id,
                )

            if "/id/login" in state["url"] or "/login?" in state["url"]:
                raise NeedsAttention(
                    "This account is signed out of Epic. Sign in again in the "
                    "sign-in window.",
                    await self._bare_shot(tab, offer, "signed-out"),
                )

            if not ordered:
                if _BARE_NOT_ELIGIBLE.search(state["text"]):
                    return ClaimResult(
                        outcome="not_eligible",
                        detail="Epic will not sell this to your account, usually a region limit.",
                    )
                if not asked_owned and state["buttons"]:
                    # The checkout page offers "Add to library" for a game the
                    # account already has (measured), so ownership is asked of
                    # the store before anything is pressed.
                    asked_owned = True
                    if await self._bare_entitlement(tab, namespace, offer_id) == "OWNED":
                        return ClaimResult(outcome="already_owned", detail="Already in your library.")
            elif _BARE_ERROR.search(state["text"]):
                raise NeedsAttention(
                    "Epic reported an error while processing the order. Trove "
                    "has stopped rather than press the button again.",
                    await self._bare_shot(tab, offer, "order-error"),
                )

            consent = named(state, _BARE_CONSENT, dialog_first=True)
            if consent is not None and ordered and consents < 3:
                logger.info("Epic checkout (unattached): accepting %r.", consent["text"])
                await asyncio.sleep(BARE_BEFORE_CLICK_S)
                await tab.click(*consent["at"])
                consents += 1
                quiet_reads = 0
                continue

            order = named(state, _BARE_ORDER)
            if order is not None and not ordered:
                logger.info("Epic checkout (unattached): pressing %r, once.", order["text"])
                await asyncio.sleep(BARE_BEFORE_CLICK_S)
                await tab.click(*order["at"])
                ordered = True
                continue

            if ordered and consent is None:
                # The order is in. Epic ends a finished checkout by emptying
                # the page (the black screen of the un-driven window), and the
                # order button can linger behind a closing dialog first - so
                # two quiet reads, then the store is asked.
                quiet_reads += 1
                if quiet_reads >= 2 and (order is None or quiet_reads >= 6):
                    break

        if not ordered:
            raise NeedsAttention(
                "Epic's checkout opened but Trove could not find the button "
                "that places the order. Watch a run to see the page.",
                await self._bare_shot(tab, offer, "no-order-button"),
            )

        # The verdict is the library, not the page.
        confirm_started = loop.time()
        went_to_store = False
        while loop.time() - confirm_started < UNATTACHED_CONFIRM_S:
            status = await self._bare_entitlement(tab, namespace, offer_id)
            if status == "OWNED":
                logger.info("Epic checkout (unattached): %r is in the library.", offer.title)
                return ClaimResult(outcome="claimed", detail="Added to your library.")
            if status is None and not went_to_store:
                # The emptied checkout page may have nothing to ask with; the
                # store front does.
                went_to_store = True
                await tab.navigate(f"{STORE_ROOT}/{LOCALE}/")
                await asyncio.sleep(BARE_READ_EVERY_S * 3)
                continue
            await asyncio.sleep(BARE_READ_EVERY_S * 2)

        raise NeedsAttention(
            "The game was ordered but Trove could not confirm it landed in the "
            "library. Check the account before Trove tries again.",
            await self._bare_shot(tab, offer, "unconfirmed"),
        )

    # ── Shared ───────────────────────────────────────────────────────────

    async def _guard(
        self, page: Page, offer: FreeOffer, waiter: ChallengeWaiter | None = None
    ) -> None:
        """Stop on anything only a person can answer.

        Called before and after the order click, because Epic can raise a
        challenge at either point. This is the whole of the app's captcha
        strategy: notice it, and either wait for a person to solve it on the
        screen (a watched run, ``waiter`` given) or stop and ask (a scheduled
        run). Trove never solves it.
        """
        if await _first_visible(page, CHALLENGE, timeout_ms=700):
            await self._handle_challenge(page, offer, waiter)
        if await _first_visible(page, SIGNED_OUT, timeout_ms=600):
            raise NeedsAttention(
                "This account is signed out of Epic. Sign in again in the live "
                "view.",
                await self._shot(page, offer, "signed-out"),
            )

    async def _handle_challenge(
        self, page: Page, offer: FreeOffer, waiter: ChallengeWaiter | None
    ) -> None:
        """A captcha is up at checkout. Route it to the un-driven window.

        Trove does not and will not solve a captcha. And the thing this app
        learned the hard way (Aug 2026, from a real account): a captcha at
        Epic's checkout **cannot be solved in the driven browser at all**, even
        by a person. The order request that follows a solve returns HTTP 400
        ``epic.error.captcha.challenge.failed`` with the token attached - Talon
        refuses the solve because the browser is CDP-driven, and that is
        structural, not a fingerprint to patch.

        So this no longer waits for a solve on the driven screen (the old
        ``waiter`` path, now proven futile for checkout). It raises
        `CheckoutBlocked`, which tells the person to finish this one order in
        the **un-driven** sign-in window - the plain Chrome, no CDP, that Epic's
        captcha already accepts for sign-in. ``waiter`` is left in the signature
        for the adapter contract, but a checkout captcha does not use it.
        """
        logger.info(
            "Epic checkout: a captcha is up; the driven browser cannot pass it, "
            "so stopping for the un-driven window."
        )
        # A screenshot for context in the notification - what is waiting, not a
        # puzzle for Trove to solve.
        shot = await self._shot(page, offer, "captcha")
        raise CheckoutBlocked(
            "Epic put up a captcha to finish this order, and it will not accept "
            "a solve from Trove's automated browser - so this one claim has to "
            "be finished by hand in the sign-in window, the same browser you "
            "signed in with. Press \u201cFinish the claim here\u201d.",
            shot,
            offer_id=offer.external_id,
        )

    async def _drive_checkout(
        self, page: Page, offer: FreeOffer, waiter, net_errors=None
    ) -> str | None:
        """Click through the checkout until it confirms. Returns an outcome or None.

        Phase-aware, and that matters. **The add-to-library button is clicked at
        most once.** The first version clicked "whatever is on the page next",
        and after the consent dialog was accepted it still saw the add-to-library
        button behind the (now closing) dialog and clicked it again - a second
        order racing the first, which Epic answers with "An error occurred while
        trying to process your request." So once the order is placed the loop
        never touches that button again: it only answers a consent dialog, shows
        a real error, or waits for the confirmation.

        Each turn: stop on a captcha or sign-out (`_guard`); return if the page
        says confirmed / owned / not-eligible; answer a consent dialog if one is
        up; stop on an error toast; otherwise, in the opening phase click the
        add-to-library button (once), and after that just wait for the order to
        go through. Bounded, so a checkout that never resolves stops rather than
        spins. None means "clicked but saw no confirmation" - the caller then
        checks the library directly.
        """
        phase = "start"  # start -> ordered -> accepted
        for _ in range(14):
            await self._guard(page, offer, waiter)
            if await _first_visible(page, CONFIRMED, timeout_ms=600):
                logger.info("Epic checkout: confirmed %r.", offer.title)
                return "claimed"
            if await _first_visible(page, OWNED, timeout_ms=500):
                return "already_owned"
            if await _first_visible(page, NOT_ELIGIBLE, timeout_ms=400):
                return "not_eligible"

            # A consent dialog is answered first whatever the phase - it is the
            # thing in front of the person, and the order is not placed until it
            # is accepted.
            accept = await _first_visible(page, ACCEPT, timeout_ms=700)
            if accept is not None:
                logger.info("Epic checkout: accepting the consent dialog.")
                if await self._click(page, offer, accept, waiter):
                    phase = "accepted"
                    await page.wait_for_timeout(1000)
                continue

            # An error Epic raised while processing. Show it rather than clicking
            # into it again.
            if await _first_visible(page, ERROR, timeout_ms=400) is not None:
                raise NeedsAttention(
                    "Epic returned an error at the checkout (its \"could not "
                    "process your request\" message)." + _net_note(net_errors)
                    + " If a request to one of Epic's `.ol.epicgames.com` hosts "
                    "failed to connect, it is the container's networking - most "
                    "likely IPv6; see docs/signing-in.md.",
                    await self._shot(page, offer, "checkout-error"),
                )

            if phase == "start":
                compat = await _first_visible(page, COMPAT_CONTINUE, timeout_ms=500)
                if compat is not None:
                    logger.info("Epic checkout: dismissing a device notice.")
                    await self._click(page, offer, compat, waiter)
                    await page.wait_for_timeout(600)
                    continue
                order = await _first_visible(page, PLACE_ORDER, timeout_ms=8000)
                if order is None:
                    raise NeedsAttention(
                        "Could not find the button that adds the game to your "
                        "library. Epic has probably changed the checkout. Run "
                        "this with \"Run and watch\" to see the page, then the "
                        "button's label goes in PLACE_ORDER or ACCEPT.",
                        await self._shot(page, offer, "no-order-button"),
                    )
                logger.info("Epic checkout: adding %r to the library.", offer.title)
                if await self._click(page, offer, order, waiter):
                    phase = "ordered"
                    await page.wait_for_timeout(1000)
                # If the click did not land (a captcha was handled), loop and
                # re-read: the order button is still there to click once.
                continue

            # Past the order button, with no dialog and no error: the order is
            # being placed. **Do not touch the add-to-library button again.**
            # Just wait and let the top of the loop catch the confirmation.
            await page.wait_for_timeout(1200)
        return None

    async def _click(self, page: Page, offer: FreeOffer, locator, waiter) -> bool:
        """Click once, answering a captcha rather than hammering. True if it landed.

        Epic's Talon can raise an hCaptcha the instant a checkout button is
        pressed, and its iframe then covers the button - which is why the naive
        click looped for forty-five seconds and died with a raw timeout. A
        blocked click is read for what it is: if a challenge is on the page it is
        handed to `_handle_challenge` (the person solves it on the screen) and
        this returns False so the caller re-reads the page; if nothing is
        covering it, the block is a real fault worth stopping on.
        """
        try:
            label = " ".join((await locator.inner_text() or "").split())[:40]
        except Exception:
            label = "?"
        logger.info("Epic checkout: clicking %r.", label)
        try:
            await locator.click(timeout=5000)
            return True
        except PlaywrightTimeout:
            if await _first_visible(page, CHALLENGE, timeout_ms=800):
                await self._handle_challenge(page, offer, waiter)
                return False
            raise NeedsAttention(
                "A checkout button could not be clicked - something is covering "
                "it. Run and watch to see what.",
                await self._shot(page, offer, "click-blocked"),
            )

    async def _shot(self, page: Page, offer: FreeOffer, tag: str) -> str | None:
        account_id = int(offer.extra.get("account_id") or 0)
        return await screenshot(page, screenshot_name(account_id, self.store, tag))


def _parse_element(element: dict) -> FreeOffer | None:
    """One search-store element, if it is free right now.

    Returns None for everything else, which is most of them: the endpoint lists
    next week's giveaway and a handful of ordinary discounts alongside the one
    thing that is actually free today.
    """
    promotions = element.get("promotions") or {}
    current = promotions.get("promotionalOffers") or []
    if not current:
        return None  # announced, not running

    try:
        price = element["price"]["totalPrice"]["discountPrice"]
    except (KeyError, TypeError):
        return None
    if price != 0:
        return None  # a discount, not a giveaway

    namespace = element.get("namespace")
    offer_id = element.get("id")
    title = element.get("title")
    if not (namespace and offer_id and title):
        return None

    window = {}
    try:
        window = current[0]["promotionalOffers"][0]
    except (IndexError, KeyError, TypeError):
        pass

    return FreeOffer(
        external_id=f"{namespace}:{offer_id}",
        title=title,
        url=_product_url(element),
        image_url=_image_url(element),
        kind=_kind(element),
        starts_at=_parse_date(window.get("startDate")),
        ends_at=_parse_date(window.get("endDate")),
        source="store",
        extra={
            "namespace": namespace,
            "offer_id": offer_id,
            # Only set for an add-on: the page of the game it belongs to, so a
            # DLC claim can check the prerequisite before spending a checkout on
            # something the account cannot use.
            "base_url": _base_game_url(element),
        },
    )


def _parse_upcoming_element(element: dict) -> FreeOffer | None:
    """One search-store element, if it is announced to become free.

    The mirror of `_parse_element`, for the calendar: a promotion that is not
    running yet but whose upcoming window will make the thing free when it
    starts. The two-condition reasoning at the top of this file is why the
    *price* filter cannot be reused here: an upcoming giveaway usually still
    lists its full price (the discount has not started), while the "Epic Mage
    Bundle" listed 0 before its week - so the price says nothing reliable
    about next week. What does say it is the upcoming window's own
    `discountSetting`: `discountPercentage == 0` is Epic's way of writing
    "becomes 100 % off", and it is the same field the store's front page reads
    to caption next week's tile.

    An element with a *current* promotional offer is left to `_parse_element`,
    even if it also lists a future window, so one element never becomes two
    rows disagreeing about when it is free.
    """
    promotions = element.get("promotions") or {}
    if promotions.get("promotionalOffers"):
        return None  # running now; the free parser owns it
    upcoming = promotions.get("upcomingPromotionalOffers") or []

    window = None
    for group in upcoming:
        for candidate in group.get("promotionalOffers") or []:
            setting = candidate.get("discountSetting") or {}
            if setting.get("discountPercentage") == 0:
                window = candidate
                break
        if window is not None:
            break
    if window is None:
        return None  # a future discount, not a future giveaway

    namespace = element.get("namespace")
    offer_id = element.get("id")
    title = element.get("title")
    if not (namespace and offer_id and title):
        return None

    return FreeOffer(
        external_id=f"{namespace}:{offer_id}",
        title=title,
        url=_product_url(element),
        image_url=_image_url(element),
        kind=_kind(element),
        starts_at=_parse_date(window.get("startDate")),
        ends_at=_parse_date(window.get("endDate")),
        source="store",
        extra={
            "namespace": namespace,
            "offer_id": offer_id,
            "base_url": _base_game_url(element),
        },
    )


def _slug_url(slug: str | None) -> str | None:
    if not slug:
        return None
    # A `productSlug` arrives with a `/home` suffix that the URL does not want.
    return f"{STORE_ROOT}/{LOCALE}/p/{slug.split('/')[0]}"


def _mapping_slug(element: dict, key: str, page_type: str | None = None) -> str | None:
    """The first `pageSlug` under `element[key]`, optionally of one page type."""
    mappings = element.get(key)
    if isinstance(mappings, dict):  # catalogNs carries its list one level down
        mappings = mappings.get("mappings")
    for mapping in mappings or []:
        if not mapping.get("pageSlug"):
            continue
        if page_type and mapping.get("pageType") != page_type:
            continue
        return mapping["pageSlug"]
    return None


def _product_url(element: dict) -> str | None:
    """The store page **for this offer**, which for a DLC is not the game's page.

    Measured against the live endpoint (Aug 2026), and this is the trap: an
    add-on's `catalogNs.mappings` points at the **base game**, and only
    `offerMappings` points at the add-on. The free "Epic Mage Bundle" lists
    `catalogNs → albion-online-7eb24d` (pageType `productHome`) and
    `offerMappings → albion-online-epic-mage-bundle-2ceb19` (pageType `offer`).

    So preferring `catalogNs` first - which this did - gave a DLC the base
    game's URL, and `is_owned` then answered a question nobody asked: whether
    the account owns *Albion Online*, reported as whether it owns the bundle.
    That is precisely the "teaches the ledger a lie" case the contract warns
    about. For an add-on the offer's own mapping leads; for everything else the
    old order stands, since `catalogNs` is the field most often populated (seven
    of eleven promotions had a null `productSlug`).
    """
    if (element.get("offerType") or "").upper() == "ADD_ON":
        return (
            _slug_url(_mapping_slug(element, "offerMappings", "offer"))
            or _slug_url(_mapping_slug(element, "offerMappings"))
            or _slug_url(element.get("urlSlug"))
            or _slug_url(_mapping_slug(element, "catalogNs"))
        )
    return (
        _slug_url(_mapping_slug(element, "catalogNs"))
        or _slug_url(_mapping_slug(element, "offerMappings"))
        or _slug_url(element.get("productSlug") or element.get("urlSlug"))
    )


def _base_game_url(element: dict) -> str | None:
    """The page of the game a DLC belongs to, or None if this is not a DLC.

    `catalogNs.mappings` with pageType `productHome` is the base product, and a
    DLC shares its namespace with the game it extends - which is what makes the
    relationship discoverable at all, without a second request.
    """
    if (element.get("offerType") or "").upper() != "ADD_ON":
        return None
    return _slug_url(
        _mapping_slug(element, "catalogNs", "productHome")
        or _mapping_slug(element, "catalogNs")
    )


def _image_url(element: dict) -> str | None:
    """The widest artwork Epic offers for the tile.

    The offer's picture is content rather than chrome (STYLE-GUIDE 7.21), so it
    is worth picking properly: the wide image first, because the offer cards in
    the interface are landscape, then anything with a URL.
    """
    images = element.get("keyImages") or []
    by_type = {image.get("type"): image.get("url") for image in images if image.get("url")}
    for wanted in ("OfferImageWide", "DieselStoreFrontWide", "Thumbnail", "OfferImageTall"):
        if by_type.get(wanted):
            return by_type[wanted]
    return next(iter(by_type.values()), None)


def _kind(element: dict) -> str:
    """What claiming this gets you.

    Epic's `offerType` is its own vocabulary; the ledger has three words. A
    bundle is a game as far as a person reading the ledger is concerned.
    """
    offer_type = (element.get("offerType") or "").upper()
    if offer_type == "ADD_ON":
        return "dlc"
    if element.get("isCodeRedemptionOnly"):
        return "key"
    return "game"


def _parse_date(value: str | None) -> datetime | None:
    if not value:
        return None
    try:
        # Epic sends `2026-08-13T15:00:00.000Z`, and `fromisoformat` before
        # Python 3.11 refuses the trailing Z rather than reading it as UTC.
        return datetime.fromisoformat(value.replace("Z", "+00:00")).astimezone(
            timezone.utc
        )
    except ValueError:
        logger.debug("Could not read the date %r from Epic.", value)
        return None
