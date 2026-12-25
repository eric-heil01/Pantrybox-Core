# Pantrybox-Core

**A simpler way to manage your household kitchen.**

Pantrybox is a mobile-friendly, self-hosted web app for keeping track of groceries, pantry inventory, meals, and recipes. It is designed to make everyday household tasks easier while using [Grocy](https://grocy.info/) as the underlying household management engine.

Pantrybox-Core is the open-source software component of Pantrybox. You can install it yourself on a compatible computer or server.

## See Pantrybox in action

![Desktop household dashboard showing meals, shopping and pantry status](docs/images/dashboard-desktop.png)

<details>
<summary>More screenshots (mobile, groceries, pantry and meal planner)</summary>

<table>
<tr><td><b>Mobile dashboard</b></td><td><b>Shopping list</b></td></tr>
<tr><td><img src="docs/images/dashboard-mobile.png" width="270" alt="Mobile home dashboard"></td><td><img src="docs/images/groceries.png" width="600" alt="Desktop shopping list"></td></tr>
<tr><td colspan="2"><b>Pantry inventory</b></td></tr>
<tr><td colspan="2"><img src="docs/images/pantry-desktop.png" alt="Pantry with stock grouped by storage locations"></td></tr>
<tr><td colspan="2"><b>Weekly meal planner</b></td></tr>
<tr><td colspan="2"><img src="docs/images/meal-planner.png" alt="Weekly dinner planner"></td></tr>
</table>

</details>

*Screenshots show the actual application against fictional, disposable mock data; no real household information was used.*

**Project status:** Early alpha — intended for curious self-hosters and testers, not a production-ready consumer appliance. See the [roadmap](ROADMAP.md), [changelog](CHANGELOG.md), [contributing guide](CONTRIBUTING.md), and [security policy](SECURITY.md).

## What you can do

- See tonight's dinner, upcoming meals, and items running low on your dashboard.
- Create and manage grocery lists, including items that are not part of your inventory.
- Track what you have, where it is stored, and what you have bought or used.
- Plan meals for the week, create and edit recipes, and review missing ingredients before adding them to your shopping list.
- Use Cooking Mode and confirm inventory deductions as you cook.
- Create reusable household saved lists and customize your dashboard, appearance, and themes.
- Optionally display a simplified household dashboard on an Original TRMNL e-ink display.

Grocy remains the source of truth for products, groceries, inventory, recipes, and meals. Pantrybox stores its own saved-list metadata separately in SQLite. Browser-specific appearance and dashboard preferences are kept on the device.

## Before you begin

Pantrybox is under active development. It is intended for self-hosting and does not need a separate Pantrybox cloud account. It requires a running Grocy instance and access to that instance through its API. Grocy is not installed automatically by the Compose files in this repository.

The automated test suite uses an isolated mock Grocy service. Compatibility with every Grocy version, configuration, permission set, and real-world write operation has not been established. Start with a disposable test instance and back up your existing household data before using Pantrybox with it. Many implementation mappings were reviewed against Grocy v4.5.0; see the feature-specific verification notes in [docs/](docs/).

## Installation

### 1. Get the prerequisites

You need:

- A computer or home server that can run Docker.
- [Git](https://git-scm.com/downloads).
- [Docker Engine](https://docs.docker.com/engine/install/) with the [Compose v2 plugin](https://docs.docker.com/compose/install/), or [Docker Desktop](https://docs.docker.com/desktop/) on Windows/macOS.
- An existing or newly installed Grocy instance.

Verify that Docker, Compose, and Git are available:

```sh
docker --version
docker compose version
git --version
```

Run the rest of the commands in a terminal on the host where Pantrybox will run. Commands use a Linux/macOS shell unless otherwise specified; Windows users can use PowerShell and the copy command provided below.

### 2. Prepare Grocy

Already have Grocy? Open its normal web interface and confirm that you can sign in. If not, install it first using the [official Grocy project](https://github.com/grocy/grocy) or its documented hosting options. Keep Grocy protected and accessible only to authorized household users.

In Grocy:

1. Make sure the inventory, shopping list, recipes, and meal-plan features you intend to use are enabled.
2. Create or identify at least one quantity unit (such as piece or gram), storage location (such as Pantry), and shopping list.
3. Create a meal-plan section named `Dinner`, or note the ID of the dinner section you want Pantrybox to use.
4. Open Grocy's API key management screen and create an API key for the account Pantrybox should use. Copy the key and keep it private.
5. For product and inventory changes, turn off Grocy's automatic shopping-list addition setting for items below minimum stock on that API user's account. Pantrybox blocks these writes if it cannot safely verify the setting is disabled.

Do not paste your API key into issues, screenshots, chat logs, or frontend code. The key belongs in the server-side configuration.

### 3. Download Pantrybox-Core

```sh
git clone https://github.com/eric-heil01/Pantrybox-Core.git
cd Pantrybox-Core
```

If you are updating an existing installation, use your existing checkout directory instead of cloning again. Keeping the existing Compose project name prevents Docker from creating a different set of volumes.

For an existing checkout from the former repository name, you can update its Git remote without renaming the local directory:

```sh
git remote set-url origin https://github.com/eric-heil01/Pantrybox-Core.git
```

### 4. Create your configuration

On Linux/macOS, from the repository root:

```sh
cp .env.docker.example .env
```

On Windows PowerShell:

```powershell
Copy-Item .env.docker.example .env
```

Only copy the example for a new installation. Do not overwrite an existing `.env`.

Open the new `.env` with a text editor. The following example connects to a Grocy instance published on the Docker host at port 9283:

```dotenv
GROCY_URL=http://host.docker.internal:9283
GROCY_API_KEY=replace-with-your-grocy-api-key
HOUSEHOLD_TIMEZONE=America/Denver
TRMNL_PUBLISH_ENABLED=false
```

Replace the API key with your own and the timezone with your household's IANA timezone, such as `America/Chicago`, `Europe/London`, or `UTC`.

The Grocy address must be reachable **from the Pantrybox API container**, not simply from your browser. Do not append `/api` to the URL; Pantrybox does that itself. Preserve a Grocy installation subpath if applicable.

Choose **one** of these connection methods:

#### Option A — Grocy is reachable through a host port or another server

Use `http://host.docker.internal:PORT` for a port published on the Docker host, replacing `PORT` with Grocy's actual published port. If Grocy runs on another server, use its reachable base URL instead.

On Linux, a Grocy port bound only to `127.0.0.1` on the host may not be reachable from the container. Do not expose Grocy to the internet to fix this. If both apps run in Docker on the same host, Option B is generally the better choice.

Validate and start Pantrybox:

```sh
docker compose config --quiet
docker compose up -d --build
```

#### Option B — Grocy already runs in Docker on the same host

You can connect Pantrybox to Grocy's existing Docker network without opening Grocy's port to the outside world.

Find the existing network and Grocy container/service alias:

```sh
docker network ls
docker network inspect YOUR_GROCY_NETWORK
```

Replace the placeholders below with the actual network name, service alias, and internal HTTP port. For example, a Grocy service named `grocy` on an existing `grocy_default` network that listens internally on port 80 would use:

```dotenv
GROCY_DOCKER_NETWORK=grocy_default
GROCY_URL=http://grocy:80
GROCY_API_KEY=replace-with-your-grocy-api-key
HOUSEHOLD_TIMEZONE=America/Denver
```

Do not assume those example names match your installation. Use the actual network details you found. The existing network must be attached to Grocy.

Validate and start both Pantrybox services using the network override:

```sh
docker compose -f compose.yaml -f compose.grocy-network.yaml config --quiet
docker compose -f compose.yaml -f compose.grocy-network.yaml up -d --build
```

For this option, keep using the same pair of `-f` files for subsequent commands, including updates, logs, and stopping the application.

### 5. Open Pantrybox

After the image build finishes, open [http://127.0.0.1:8088](http://127.0.0.1:8088) in a browser on the Docker host.

Check that the containers are running:

```sh
docker compose ps
curl http://127.0.0.1:8088/api/health
```

Use the Option B Compose file pair if you selected that connection method. The health endpoint confirms the Pantrybox API is running; opening your dashboard or grocery list is the separate check that it can actually reach Grocy.

If Pantrybox runs on a remote Linux server, the default binding is loopback-only. From a computer that has SSH access to that server, you can create a local tunnel:

```sh
ssh -L 8088:127.0.0.1:8088 YOUR_USER@YOUR_SERVER
```

Then open the same local URL on your computer while the SSH session is running. Replace the SSH placeholders with your real server details. For ongoing household access, use a trusted private network or authenticated reverse proxy. Pantrybox does not provide an independent application login in the current configuration; anyone with access to its interface can act through the configured Grocy key. Do not expose it directly to the public internet.

### 6. Set up your household

Start with the **Settings** area to choose your preferences, units, storage locations, and dashboard sections. Then:

1. Add a few products with their normal storage locations and units.
2. Use **Inventory** to record what you already have in stock.
3. Create your grocery list and add anything you need to buy.
4. Open **Meals** to create recipes and plan dinners for the week.
5. Use the home dashboard and saved lists to see what needs attention.

Adding a product definition does not add current stock. Grocery-list entries, stock purchases, and consumption are distinct operations. Review and confirm inventory changes rather than assuming they happen automatically.

## Configuration reference

The Docker configuration file is `.env`. Native development uses `.env.local` instead.

| Setting | Purpose |
| --- | --- |
| `GROCY_URL` | Required. Grocy's base URL as reachable from the backend, without `/api`. |
| `GROCY_API_KEY` | Required for normal authenticated Grocy usage. Keep it private. |
| `HOUSEHOLD_TIMEZONE` | Household calendar timezone; defaults to UTC. |
| `GROCY_DOCKER_NETWORK` | Required only for Option B. Name of an existing Grocy Docker network. |
| `GROCY_SHOPPING_LIST_ID` | Optional shopping-list scope; blank includes all lists in dashboard counts. |
| `GROCY_DINNER_SECTION_ID` | Optional meal-plan section ID. Blank requires a unique section named Dinner; `-1` explicitly selects unsectioned meals. |
| `PANTRYBOX_DB_PATH` | Optional SQLite metadata location. In Docker, defaults to `/data/pantrybox.db`. |
| `TRMNL_PUBLISH_ENABLED` | Optional webhook publishing; disabled by default. |
| `TRMNL_WEBHOOK_URL` | Secret HTTPS TRMNL webhook URL, only for opt-in publishing. |
| `TRMNL_TIMEOUT_SECONDS` | Optional publisher timeout, default 10 seconds. |
| `TRMNL_INCLUDE_DINNER_NOTES` | Opt-in inclusion of dinner notes in TRMNL payloads; false by default. |

See [the Docker environment example](.env.docker.example) for the full list of settings.

## Updating and backing up

Before updating, back up Grocy and Pantrybox's saved-list database. Preserve your working `.env` and any local Compose overrides privately.

From your existing checkout, use:

```sh
git pull --ff-only
docker compose up -d --build
```

For Option B, use the same Compose override as during installation:

```sh
git pull --ff-only
docker compose -f compose.yaml -f compose.grocy-network.yaml up -d --build
```

Use your original Compose project name and overrides when relevant. Do not change your existing checkout directory, delete Docker volumes, or run `docker compose down -v` as part of a normal update. Doing so can lose access to or delete saved-list data.

Pantrybox's saved-list metadata is stored in the named Docker volume `pantrybox_data`. A Grocy backup alone does **not** include it. Use the documented SQLite-safe backup procedure, not a plain copy of an actively written database:

- [Pantrybox saved-list backup and restore](docs/phase-9f2a-saved-list-backend.md#backup-restore-and-operational-notes)
- [Saved-list JSON import/export](docs/phase-9f4-saved-list-portability.md) for portability, not as a full backup substitute.

## Troubleshooting

| Problem | What to check |
| --- | --- |
| The website does not open | Run `docker compose ps` and `docker compose logs --tail=100`. Check whether port 8088 is already occupied and whether you are on the Docker host or using an authorized tunnel. |
| Health is OK but inventory or groceries are unavailable | Check your API key, Grocy URL, Grocy feature settings, and container network. Remember that `127.0.0.1` inside the API container refers to that container, not the host. |
| Dinner planner is unavailable | Configure a unique Dinner section in Grocy or set its exact ID in `.env`. |
| Product or inventory changes are blocked | Check the connected Grocy user's permissions and automatic shopping-list setting. |
| A write timed out | Refresh the affected page and review the current data before retrying. A timeout does not prove a write failed. |

After changing `.env`, rerun your chosen Compose `up -d --build` command so the backend receives the updated configuration. Redact secrets from logs before sharing them.

If you need help, [open a GitHub issue](https://github.com/eric-heil01/Pantrybox-Core/issues). Include your Grocy version, operating system, Docker/Compose version, setup method, and the exact steps that reproduce the problem. Never include API keys or private household data.

## Optional: TRMNL household display

Pantrybox supports an optional Original TRMNL (800 × 480) e-ink dashboard for dinner plans, grocery counts, and low-stock items. Publishing is disabled by default and requires an explicitly configured HTTPS private-plugin webhook. Dinner notes are excluded by default.

See [TRMNL display setup](trmnl/README.md) and the [publisher and timer guide](docs/phase-8b-trmnl-publisher.md). Do not put the webhook URL in Git.

## Development and contributions

Please read the [contributing guide](CONTRIBUTING.md) and [code of conduct](CODE_OF_CONDUCT.md) before submitting changes. Report security concerns according to [SECURITY.md](SECURITY.md).

The frontend uses React, TypeScript, and Vite. The backend uses Python and FastAPI; Nginx serves the built frontend in Docker. Grocy integration is handled by the backend.

To run natively, install Python 3.11+ and Node.js 22.18+. From the repository root on Linux/macOS:

```sh
cp .env.example .env.local
python3 -m venv backend/.venv
backend/.venv/bin/python -m pip install -r backend/requirements.txt
cd backend
.venv/bin/python -m uvicorn app.main:app --reload --env-file ../.env.local
```

Configure `.env.local` with a local/test Grocy URL and key before starting the backend. On Windows, use `Copy-Item .env.example .env.local`, `python` in place of `python3`, and `.venv/Scripts/python` in place of `.venv/bin/python`.

In a second terminal, from the repository root:

```sh
cd frontend
npm ci
npm run dev
```

Open the URL printed by Vite. Native development proxies requests to the backend on port 8000.

To preview the application without any Grocy credentials, install the same dependencies and run the isolated mock backend and frontend in separate terminals:

```sh
cd backend
.venv/bin/python -m uvicorn preview:app --app-dir tests --host 127.0.0.1 --port 18001
```

```sh
cd frontend
npm run dev -- --config tests/vite.browser.config.ts
```

Open `http://127.0.0.1:15173`. Mock data is disposable and resets on restart. Keep the preview on loopback and stop it before browser tests.

Before submitting a change, run the backend tests from `backend`:

```sh
.venv/bin/python -m unittest discover -s tests -v
```

And from `frontend`:

```sh
npm ci
npm test
npm run lint
npm run typecheck
npm run build
npx playwright install chromium
npm run test:browser
```

The CI workflow runs automated checks on pushes and pull requests. Never use real household credentials or live household data in tests. Mock success is not proof of compatibility with a real Grocy installation.

For technical design and safety details, see:

- [Design system](docs/DESIGN_SYSTEM.md) and [themes](docs/theming.md)
- [Inventory operations](docs/phase-5-inventory.md) and [inventory transfers](docs/phase-f2a-inventory-transfers.md)
- [Recipe editing](docs/phase-6b2-recipe-editing.md) and [recipe-deletion safety](docs/phase-6b3-recipe-deletion.md)
- [Connected cooking and inventory](docs/phase-7-connected-cooking-inventory.md)
- [Measurement support](docs/phase-9-measurements.md)
- [Saved-list architecture](docs/phase-9f1-saved-list-architecture.md)
- [Additional technical documentation](docs/)

## AI use disclosure

Pantrybox-Core has been developed with substantial assistance from generative AI tools, including ChatGPT/Codex, Claude, and Google Gemini. AI has been used to help plan features, design interfaces, write and refactor code, produce automated tests, troubleshoot issues, and draft documentation.

The project direction, product decisions, and release decisions are made by its human maintainer. AI-assisted code is not assumed to be correct, secure, or fully tested simply because it was generated. The project uses review, automated checks, and manual validation where available; users and contributors should report bugs, security concerns, and inaccurate documentation.

This disclosure concerns the **development process**, not a requirement for users to use an AI service. Normal Pantrybox household workflows do not require an AI subscription or AI API key. Optional integrations such as TRMNL are separately configured.

## License and attribution

Pantrybox-Core is distributed under the [GNU General Public License version 3](LICENSE). You are welcome to use, study, modify, and redistribute the software under the license's terms.

Pantrybox is independently developed and is not officially affiliated with Grocy. Grocy is a separate open-source project and is distributed under its own license. See [Grocy's repository](https://github.com/grocy/grocy) for its source and license.

Thank you for helping make self-hosted household management easier and more accessible.
