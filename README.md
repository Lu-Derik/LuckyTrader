# LuckyTrading

Private single-user web UI for Binance USDT-M Futures: place an entry order with
mandatory stop-loss/take-profit, watch open orders and positions, review trade
history. Backend in Python (FastAPI), frontend in React + TypeScript + Tailwind.

## Rules enforced by the backend

- Up to **two** trades per calendar day, **Beijing time (UTC+8)**, with a catch: if
  a trade closes via **take-profit**, that ends the day immediately even if only 1
  of the 2 was used. A trade that closes via stop-loss or manual close allows a
  second attempt. A pending (unfilled) entry order can be cancelled and re-placed
  freely without using up a trade. This is enforced against live Binance state
  (open position/orders/trades), not just local bookkeeping, so it holds even if
  the local db is wiped or another instance traded the same account.
- Fixed leverage (configurable per network -- see `LEVERAGE_MAINNET`/`LEVERAGE_TESTNET`
  in `.env.example`; Binance caps some accounts, e.g. sub-accounts, below the default
  10x), cross margin, entire available USDT balance sized into every entry order.
- Stop-loss and take-profit are required at order placement and are placed on the
  exchange as `STOP_MARKET` / `TAKE_PROFIT_MARKET` `closePosition` orders once the
  entry fills. Either can be replaced (cancel + re-place) after the position is open.
- Manual market close is available any time a position is open.
- A background poller (every 20s) advances the day's order through
  `PENDING → FILLED → CLOSED` and keeps SL/TP orders in sync with the live position.
- Mainnet and testnet are independent, both configurable at once, switched from the
  frontend header (defaults to testnet on a fresh browser). Each network has its own
  API credentials, its own daily order-slot bookkeeping, and its own rate-limit
  circuit breaker -- trading on one never touches the other's account or state. The
  terminal identity (client ID + signing key) is shared across both; only the
  Binance account being traded changes.

## Security model

- **Secrets at rest**: the Binance API key/secret are encrypted with a locally
  generated Fernet key (`backend/master.key`, never committed) and stored encrypted
  in `backend/.env`. Run `python scripts/setup_secrets.py` to set them.
- **Client auth**: every terminal (phone, laptop, ...) gets its own ECDSA P-256
  keypair. The public key + an IP whitelist go into `backend/clients.json` on the
  server; the private key stays in that terminal's browser (`localStorage`) and is
  never transmitted. Every API request is signed
  (`method\npath\ntimestamp\nnonce\nbody`) and the server verifies the signature,
  a timestamp window, and a nonce cache (anti-replay) before checking the IP
  whitelist.

## Run locally

Start the backend and frontend in separate terminal windows from the project
directory:

**Terminal 1 — backend**

```bash
cd backend
.venv/bin/uvicorn app.main:app --host 0.0.0.0 --port 8009
```

**Terminal 2 — frontend**

```bash
cd frontend
npm run dev
```

Open the local URL printed by Vite, usually <http://localhost:5173>. The frontend
dev server proxies API requests to the backend on port 8009. If dependencies
aren't installed yet, follow the Backend setup and Frontend setup sections below.
In the app's Settings page, configure the terminal's client credentials if they
aren't already saved in that browser. The app defaults to testnet; check the
network switch before trading.

## Backend setup

```bash
cd backend
python3 -m venv .venv
.venv/bin/pip install -r requirements.txt

# 1. Encrypt your Binance API credentials into .env -- run once per network you
#    want to use (testnet keys come from https://testnet.binancefuture.com,
#    mainnet keys from your real Binance account; they are not interchangeable)
.venv/bin/python scripts/setup_secrets.py testnet
.venv/bin/python scripts/setup_secrets.py mainnet

# 2. Edit .env: set SYMBOL, LEVERAGE (shared by both networks)

# 3. Generate a keypair for each terminal that should be allowed to connect and
#    register it in clients.json in one step (creates the file if it doesn't exist)
.venv/bin/python scripts/add_client.py my-phone                  # any IP (mobile/dynamic)
.venv/bin/python scripts/add_client.py office-pc 203.0.113.10    # locked to one IP
# -> prints my-phone_private_key.pem: paste its contents into the frontend's
#    Settings page on that device only, then delete the local copy.
# (scripts/gen_client_key.py still exists if you just want a raw keypair without
#  touching clients.json.)

# 4. Run
.venv/bin/uvicorn app.main:app --host 0.0.0.0 --port 8000
```

## Frontend setup

```bash
cd frontend
npm install
npm run dev       # dev server, proxies /api to localhost:8000
# or
npm run build && npm run preview   # production build
```

Open the app, go to **Settings**, and enter the terminal's client ID, server URL,
and the private key PEM generated above. The other three tabs (下单 / 持仓挂单 /
历史成交) become usable once credentials are saved. The layout is a single
responsive column that works as a phone bottom-nav app or a desktop page.

Pick mainnet or testnet from the switch in the header at any time -- it defaults to
testnet on a fresh browser, since mainnet orders use real funds. Switching reloads
whichever page you're on against the newly selected network immediately.

## Deploying to a server

`deploy/deploy.sh` builds the frontend, syncs both frontend and backend to the
server over `rsync`/`ssh`, installs any new backend dependencies, sanity-checks
that the new backend code imports before touching the live process, and restarts
the `systemd` service -- run it after any change:

```bash
./deploy/deploy.sh
```

Edit the `SERVER` / `REMOTE_DIR` / `HEALTH_URL` variables at the top of the script
for your own server. It never touches `.env`, `master.key`, `clients.json`, or the
live SQLite db on the server -- those are configured once directly on the server
(see `deploy/luckytrading-backend.service` and `deploy/nginx-luckytrading.conf` for
the systemd unit and nginx config it expects to already be in place there).

Local and VPS backends each keep their own SQLite file. Binance order, position,
trade, and conditional-order data is the shared source of truth: each backend
reconciles active orders and today's trade slot from Binance on page refresh and in the background.
App entry orders carry a client ID with the side and SL/TP prices, so another
instance can recover a pending or filled order and its entry date. Both instances
must use API credentials for the same Binance account and network.

To whitelist a new terminal against the deployed server, `deploy/add_client.sh`
does the full local-to-server round trip in one step (generate a keypair, add it
to `backend/clients.json`, push the updated whitelist to the server -- no backend
restart needed, `clients.json` is read fresh on every request):

```bash
./deploy/add_client.sh my-ipad                   # any IP (mobile/dynamic)
./deploy/add_client.sh office-pc 203.0.113.10    # locked to one IP
```

## Notes

- Only one trading symbol is active at a time (`SYMBOL` in `.env`); this matches
  the "one order per day" requirement without needing multi-symbol bookkeeping.
- `backend/data/trading.db` (SQLite) tracks only the day's order-slot state
  machine; positions, open orders and trade history are always read live from
  Binance.
- Never commit `backend/.env`, `backend/master.key`, `backend/clients.json`, or any
  `*_private_key.pem` file — they're already covered by `backend/.gitignore`.
