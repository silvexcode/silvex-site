# silvex.ai — public site

Static site for [silvex.ai](https://silvex.ai/) — SilvexAI brand hub with two
project subsites: `/silvexcode/` (DeFi security research) and `/security/`
(SilvexAI Security product, preview).

Bilingual (EN at root + RU at `/ru/`), no JS frameworks, no build step.
Hosted on Namecheap Stellar shared hosting; deployed via SFTP/lftp.

## Structure

```
silvex-site/
├── index.html                    # SilvexAI hub (EN)
├── ru/index.html                 # SilvexAI hub (RU)
├── silvexcode/
│   ├── index.html                # silvexcode researcher page
│   └── news/
│       ├── index.html            # auto-generated industry news
│       └── notes.json            # editorial commentary mappings
├── ru/silvexcode/                # RU mirrors
├── security/index.html           # SilvexAI Security preview
├── ru/security/index.html
├── shared/
│   ├── style.css                 # all CSS (single file, no preprocessor)
│   └── assets/                   # logos, favicons, OG images
├── scripts/
│   └── build-news.py             # RSS aggregator (pure stdlib)
├── .github/workflows/
│   └── news.yml                  # automation: build news + deploy on schedule
├── .htaccess, robots.txt, sitemap.xml
└── README.md, .gitignore
```

## Local workflow

```bash
python3 scripts/build-news.py    # regenerate news pages
./deploy.sh                       # deploy to silvex.ai (local only, not in repo)
```

## Automated workflow

`.github/workflows/news.yml` runs every 6 hours:

1. Checkout repo
2. Run `scripts/build-news.py` (RSS fetch + page generation)
3. Deploy to silvex.ai via SFTP using stored SSH key

Required Secrets (Settings → Secrets and variables → Actions):

- `SSH_PRIVATE_KEY` — private SSH key authorized in cPanel
- `SSH_HOST` — server hostname
- `SSH_PORT` — SFTP port
- `SSH_USER` — cPanel username
- `REMOTE_PATH` — remote root directory (e.g. `public_html`)

For research collaborations: `security@silvex.ai`
