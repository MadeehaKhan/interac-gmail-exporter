# INTERAC E-Transfer Gmail Exporter

Turn INTERAC e-Transfer emails into a CSV. You can load a batch of downloaded mail (Google Takeout `.mbox`, `.eml`, `.box`, or a `.zip` of those) or pull them live from Gmail.

Each row includes the date, whether you sent or received the transfer, the other person's email and full name, the amount, the reference number, and the message note. A status column (`Deposited`, `Pending`, `Cancelled`, `Expired`, `Rejected`) is added when most of the emails in a new file actually say what happened.

## Install

```bash
cd interac-gmail-exporter
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
```

On Windows, activate with `.venv\Scripts\activate`. The Google packages are only required for the live Gmail option. Reading local mail files uses the Python standard library.

## GUI

```bash
python -m src.gui
```

1. Choose **Email files** (a batch of about 50 is a comfortable size; larger Takeout files work too).
2. **Add files** or **Add folder**.
3. Choose where to save the CSV.
4. Leave **Append to this file** checked to add new rows to an existing CSV. Uncheck it to replace that file. Use **Save as…** when you want a different file name.
5. Click **Export**.

Choose **Gmail** instead if you want the app to search your inbox. The first run opens a browser to sign in and saves `token.json`.

## CLI

Local mail:

```bash
python -m src.main --input ~/Downloads/takeout.mbox --output output/interac_transfers.csv
python -m src.main --input ~/Downloads/eml-folder --input extra.eml
python -m src.main --input mail.zip --output output/january.csv --no-append
python -m src.main --input takeout.mbox --dry-run
```

Gmail:

```bash
python -m src.main --output output/interac_transfers.csv
python -m src.main --after 2025/01/01 --before 2026/01/01
```

| Flag | Description |
|------|-------------|
| `--input`, `-i` | `.mbox`, `.eml`, `.box`, `.zip`, or a folder. Repeat for more than one. Omit to use Gmail. |
| `--output`, `-o` | CSV path. Default: `output/interac_transfers.csv` |
| `--no-append` | Replace the CSV. Without this flag, new rows are appended and the same email is not written twice. |
| `--after`, `--before` | Gmail date filters (`YYYY/MM/DD`) |
| `--max` | Max Gmail messages (default 500). Local files are all read. |
| `--query` | Custom Gmail search |
| `--dry-run` | Parse only, no CSV write |

## CSV columns

`date`, `direction`, `status`, `email`, `name`, `amount`, `currency`, `reference_number`, `notes`, `subject`, `message_id`

- `direction` is `sent` or `received` (`unknown` when the email does not say).
- `email` and `name` are the other party, not the Interac notification address.
- `notes` is the message typed with the transfer.
- `date` is the transfer date printed in the email when it is there, otherwise the email date (`YYYY-MM-DD`).
- `status` is left out of a new file when most emails do not say whether the transfer was deposited, pending, cancelled, expired, or rejected. Appending keeps the columns the file already has.
- Re-running against the same file skips rows whose `message_id` is already present.

## Gmail setup (only for the live option)

1. Go to [Google Cloud Console](https://console.cloud.google.com/).
2. Create a project (or use an existing one).
3. Enable **Gmail API**: APIs & Services → Library → search "Gmail API" → Enable.
4. Configure the **OAuth consent screen** and add your Gmail address as a test user while the app is in testing.
5. Create credentials: **OAuth client ID** → **Desktop app**.
6. Download the JSON file and save it as `credentials.json` in this project root.

Google Takeout mail is usually one `.mbox` inside a `.zip`. You can point `--input` at either the zip or the `.mbox`.

## Troubleshooting

- **Missing credentials.json** — Only the Gmail source needs this. Email files do not.
- **Access blocked / app not verified** — Add your account as a test user on the OAuth consent screen.
- **Empty or partial fields** — Bank wording varies. Run `--dry-run` and compare a row with the original email.
- **Status column missing** — Most of that batch did not state a status. Export the same mail to a new file after you have notices that do, or keep appending to a file that already has the column.
- **Token expired** — Delete `token.json` and sign in again.

## Security

Never commit `credentials.json`, `token.json`, or downloaded mailboxes. Credentials and tokens are listed in `.gitignore`.
