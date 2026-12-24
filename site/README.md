# The site

Next.js 16. It talks to the Python service in `../api`, which has to be running
(see the README one level up).

```bash
npm install
npm run dev
```

In development `/api/*` is forwarded to `API_ORIGIN`, by default
`http://127.0.0.1:8777`.

| | |
|---|---|
| `app/page.tsx` | landing page |
| `app/app/` | the library, a paper being read, and the workspace: read, build, audit |
| `app/merge/` | combining two papers |
| `app/evidence/` | the accuracy page, from `lib/evidence.json` (`python eval/publish.py`) |
| `components/Paper.tsx` | the typeset paper, with evidence and gaps marked in it |
| `lib/brand.ts` | the product name and repository link |

Red always means "the paper doesn't say" or "this disagrees with it". What was
found stays black and white. Don't use red to decorate a page.
