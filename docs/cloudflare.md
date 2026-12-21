# Cloudflare — distilled cross-project lessons

Lessons about Cloudflare services, independent of the project's language. Workers deployment entries captured earlier stay in `docs/typescript.md` § Cloudflare Workers deployment and `docs/rust.md` § Distribution, updates & release engineering.

## The token that deploys a Worker from CI

**A Worker does not exist until its first deploy, so a token cannot be limited to it before that.** Start with a token that may create it, and narrow the token afterwards (gkms-tops, 2026-12-19, wrangler 4.176; the first push deployed and the narrowed token then deployed again):

1. **Make the token,** from scratch, with two policies:

   | Scope | Permission | Level |
   |---|---|---|
   | Entire Account | Workers | **Admin**: Editor cannot create a Worker |
   | Specified Domains: only the custom domain's zone | Workers Routes | **Edit** (the roles page calls it Write) |

2. **Set the repository secrets** `CLOUDFLARE_API_TOKEN` and `CLOUDFLARE_ACCOUNT_ID`.
3. **Push to the deploying branch.** The workflow creates the Worker, and with a `custom_domain` route also its address and DNS record. No deployment by hand is needed.
4. **Narrow the token:** edit it, remove both policies, and add Specified Workers: only this Worker, Individual Workers, **Editor**. The secret stays the same.
5. **Run the workflow once more.** Every later deploy relies on the narrowed token, so see it pass.

Write a project's deployment guide in this order too. One that names the finished permissions first asks for a Worker that is not there yet.

- **Where:** the account that holds the zone, Manage account → Settings → Access management → Account API tokens. An account-owned token outlives any member's leaving. A Super Administrator makes it, or a member with API Token Provisioning, and only with permissions they hold themselves.
- **Editor alone deploys a Worker whose custom domain stays as it is.** For a deploy that changes or restores the domain, go back to the two policies of step 1, with Workers Routes on every zone the change touches, and narrow again after: custom domains have no per-Worker role yet. A token that kept Workers Routes works too; it just holds more than it needs.
- **Not the permission "Workers Scripts",** which the roles page lists as legacy and account-wide, **nor the template "Edit Cloudflare Workers",** which grants it ([Cloudflare's list of templates](https://developers.cloudflare.com/fundamentals/api/reference/template/), read 2026-12-19). Cloudflare's [GitHub Actions page](https://developers.cloudflare.com/workers/ci-cd/external-cicd/github-actions/) still named that template that day, so go by the roles page.
- **Bindings need no permission:** deploying a Worker bound to R2, D1 or KV takes only Editor. A workflow that itself reads or writes R2 through `wrangler r2 object … --remote` needs the account-wide **Workers R2 Storage: Edit**; the permission limited to one bucket works only on R2's S3-compatible API and is refused with `10000: Authentication error` (gakumas-supportcards, 2026-10-04).
- **Expiry one year, no IP filter** (gakumas-supportcards' choice, 2026-09-22): GitHub's runners have no fixed addresses.
- **A new `name` in `wrangler.toml` is a new Worker,** not a rename: the next deploy creates it beside the old one (gkms-hif-final-stats, 2026-10-29). So it is a first deployment again. Widen the token before it and narrow it after, as above (not tried for a rename), and have someone with Admin delete the old Worker in the dashboard, which the narrowed token cannot do.

Cloudflare introduced the per-Worker roles on [2026-09-15](https://developers.cloudflare.com/changelog/post/2026-09-15-granular-worker-permissions/), and not all its pages agree yet. Read the current ones before naming a permission: [Workers roles and permissions](https://developers.cloudflare.com/workers/authorization/workers/) and [Account API tokens](https://developers.cloudflare.com/fundamentals/api/get-started/account-owned-tokens/).

## R2 object storage

**The Cache-Control stored with an R2 object follows it beyond your own Worker.** The value given at upload (`wrangler r2 object put --cache-control …`) is stored with the object as HTTP metadata and returned with it on downloads that pass it through — observed on downloads through the Cloudflare dashboard, not only on requests that go through your own Worker. So "this object is private and never served, caching doesn't matter" is wrong: private images uploaded with `public, max-age=31536000, immutable` were later overwritten with corrected versions, and the browser kept serving the old copies from the dashboard, so a correct bucket looked stale. Comparing checksums of `wrangler r2 object get … --remote` against the local files proved the bucket was right (gakumas-supportcards, 2026-09-21).

**Base the stored Cache-Control on how the object may change, not on who serves it.** Use `private, no-cache` for anything you expect to overwrite, and `immutable` only for objects whose key never gets new content (content-hashed names, for instance). Only a layer in front that replaces the header (a Worker setting its own `Cache-Control`, for instance) is unaffected; the dashboard and direct downloads still get the stored value.

**A bulk upload retries a failed put instead of stopping.** One `wrangler r2 object put` can fail with `500: Internal Server Error` and `{"code":10500,"message":"Internal authentication error: internal server error"}` in the middle of a run whose other puts, with the same login, succeed. Despite its wording it is not a login problem. The 22nd put of about 3,400 failed after 21 had succeeded about two seconds apart, and a rerun with the same login finished. A script that stops on the first non-zero exit is then left a few files in.

How to handle it:
- **Retry the same put after a short wait** (5 and then 20 seconds there), and raise only when the last attempt fails. Retrying is safe: the same key written from the same file is idempotent, and the command returns only once the object is written.
- **Keep the order that makes a stop harmless anyway.** A script that relies on an upload order (a private master before its public copy, say) keeps it through the retries. That order is also why the bucket stayed consistent when the run stopped: each file's master went up before its public rendition (gakumas-supportcards, 2026-10-31).
