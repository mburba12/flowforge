# Krov WorkAgent website (Cloudflare Pages)

The public marketing site at krovworkagent.pages.dev. It is static HTML: upload this
folder (or a zip of its contents) in Cloudflare → Workers & Pages → your project →
**Create deployment**.

* `krov-config.js` holds the settings to keep current:
  * `KROV_APP_URL`: the app's address (the Cloudflare Tunnel hostname, for example
    `https://app.krovworkagent.com`). Log in, Sign up and Portal send people there.
  * `KROV_AI_URL`: the website's Krov AI (a free Cloudflare Worker; set it up with
    `cloudflare/krov-ai-worker/README.md`). Empty hides the Krov AI button.
  * `KROV_PRICING`: the same cost and margin numbers as the server
    (`docs/KROV_PRICING.md`), used by the pricing calculator.
* Passwords are never typed on the website. Log in and Sign up pass the email (and
  business name) to the app in the address fragment (`#email=…`), which browsers do not
  send to any server, and people type their password in the app.
* `enterprise-signup.html` only forwards to `signup.html`: every account includes
  everything and pays for usage.
* **Try the demo** buttons (`data-demo`) open `KROV_APP_URL/demo`: each visitor gets a
  private made-up company for 24 hours. The app keeps a few ready when
  `FLOWFORGE_DEMO_POOL` is set (production: 2).
* `krov-ai.js` is the Krov AI chat button. It talks only to the Krov AI Worker, which
  knows the public product guide and has no access to any account.
