# Krov WorkAgent website (Cloudflare Pages)

The public marketing site at krovworkagent.pages.dev. It is static HTML: upload this
folder (or a zip of its contents) in Cloudflare → Workers & Pages → your project →
**Create deployment**.

* `krov-config.js` holds the settings to keep current:
  * `KROV_APP_URL`: the app's address (the Cloudflare Tunnel hostname, for example
    `https://app.krovworkagent.com`). Log in, Sign up and Portal send people there.
  * `KROV_AI_URL`: the website's Krov AI (a free Cloudflare Worker; set it up with
    `cloudflare/krov-ai-worker/README.md`). Empty hides the Krov AI button.
* Passwords are never typed on the website. Log in and Sign up pass the email (and
  business name) to the app in the address fragment (`#email=…`), which browsers do not
  send to any server, and people type their password in the app.
* Pricing: three monthly plans (Starter $199, Business $499, Enterprise $1,199) and Custom
  for more than 50 people ($1,199 + $22 per person beyond 50, calculator under the cards,
  and the full estimate page `estimate.html`),
  each with every feature; the cards are in `CONFIG.plans` near the bottom of `index.html` and must
  match the app (`src/flowforge/billing/plans.py`). Each card opens
  `signup.html?plan=…`, which passes the plan on to the app's sign-up page.
  `enterprise-signup.html` forwards to `signup.html?plan=enterprise`.
* **Try the demo** buttons (`data-demo`) open `KROV_APP_URL/demo`: each visitor gets a
  private made-up company for 24 hours. The app keeps a few ready when
  `FLOWFORGE_DEMO_POOL` is set (production: 2).
* `krov-ai.js` is the Krov AI chat button. It talks only to the Krov AI Worker, which
  knows the public product guide and has no access to any account.
