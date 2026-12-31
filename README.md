# asense

Python SDK and command-line tool for the Asense v2 data API
(`GET https://api.semitronica.pt/asense/v2/`). It returns pandas DataFrames,
or Polars DataFrames if you ask for them, and follows the API's pagination
for you.

## Install

```bash
pip install asense            # pandas
pip install 'asense[polars]'  # adds Polars
```

## Quickstart

You need an API key for your devices; the API reads it from the `x-api-key`
header. Set it once in your shell:

```bash
export ASENSE_API_KEY=...
```

```python
from asense import Client

client = Client()  # or Client(api_key="...")

# Hourly summaries for one day (one row per hour)
hourly = client.get("data", "ASENSE00000005", "2025-10-01", "2025-10-02")

# Five minutes of raw acceleration (one row per sample)
acc = client.get("acc", "ASENSE00000005",
                 "2025-10-01T10:00:00Z", "2025-10-01T10:05:00Z")
acc.plot(x="timestamp", y=["acc_x", "acc_y", "acc_z"])

# The same as a Polars frame
acc_pl = client.get("acc", "ASENSE00000005",
                    "2025-10-01T10:00:00Z", "2025-10-01T10:05:00Z", engine="polars")
```

Times can be epoch milliseconds, ISO 8601 strings, `datetime` or `date`
objects. A time without a zone is read as UTC.

## Tables

| Table | What it holds | Frame layout |
|---|---|---|
| `acc` | Acceleration samples | one row per sample: `acc_x`, `acc_y`, `acc_z`, plus sparse `tamb`, `w_s`, `w_d` |
| `gyr` | Gyroscope samples | one row per sample: `gyr_x`, `gyr_y`, `gyr_z` |
| `ain` | Analogue input samples | one row per sample: `ain_a`, `ain_b` |
| `fft` | Acceleration spectra | one row per record and bin: `freq`, `fft_x`, `fft_y`, `fft_z` |
| `data` | Hourly summaries | one row per record; `w_s_avg` becomes `w_s_avg_0`...`w_s_avg_5` |
| `env` | Environmental records | one row per record |
| `connected` | Connection events | one row per record |

Every frame has `id`, `time` (epoch ms) and `timestamp` (UTC datetime).

## Query options

`Client.get`, `Client.query`, `Client.pages` and `Client.items` take these
keyword arguments. Any option left out is not sent, so the API's default
applies.

| Option | API parameter | Notes |
|---|---|---|
| `limit` | `limit` | stored records per page; API default 256 |
| `ascending` | `ascending` | `False` (newest first) works for `data`, `env`, `connected` only |
| `merge` | `merge` | API default true: merges a page of `acc`/`gyr`/`ain` packets, and `fft` axes by hour |
| `output_format` | `output_format` | `map` (API default), `tuple_array`, `dict_array`, `combined_tuple`, `combined_dict`; `get()` always uses `dict_array` |
| `enable_correction` | `enable_correction` | timestamp glitch fix for `acc`/`gyr`/`ain` |
| `sync_acc_gyr` | `sync_acc_gyr` | align `gyr` timestamps to `acc` |
| `auto_odr` | `auto_odr` | API default true: re-derive sample spacing |
| `load_prior_elements` | `load_prior_elements` | fetch 3 s of context before `start` for the corrections |
| `extra` | anything | a dict of further query parameters, sent as they are |

Other calls:

```python
client.query("env", "ASENSE00000005", start, end)        # one raw page (dict)
for page in client.pages("acc", "ASENSE00000005", start, end, limit=64):
    ...                                                   # every raw page
client.timestamps("data", "ASENSE00000005", start, end)  # record times only (data, env)
client.health("ASENSE00000005", start, end)              # connection times
```

`pages()` follows `next_timestamp`: it becomes the next `start_time`, or the
next `end_time` when `ascending=False`.

## Errors

Every error derives from `asense.AsenseError`:

- `ValidationError`: bad arguments, caught before any request is sent.
- `BadRequestError` (400), `AuthenticationError` (401/403),
  `RateLimitError` (429), `ServerError` (5xx), all subclasses of `APIError`
  with `status_code`, `message` and `body`.
- `TransportError`: no HTTP answer (network, DNS, timeout).

## Command line

```bash
asense tables
asense get data ASENSE00000005 --start 2025-10-01 --end 2025-10-02
asense get acc ASENSE00000005 --start 2025-10-01T10:00Z --end 2025-10-01T10:05Z -o acc.csv
asense get env ASENSE00000005 --start 2025-10-01 --end 2025-10-08 --descending --format json
asense get fft ASENSE00000005 --start 2025-10-01 --end 2025-10-02 --raw   # raw JSON pages
asense timestamps data ASENSE00000005 --start 2025-10-01 --end 2025-11-01
asense health ASENSE00000005 --start 2025-10-01 --end 2025-10-02
asense --help
```

The key comes from `--api-key` or `ASENSE_API_KEY`. `-o file.parquet` needs
`pyarrow` installed.

## Scheduled reports

`examples/automation/` has ready-made jobs for your own account that email a daily report: a GitHub Actions workflow, a cron script, an AWS Lambda (SAM) template and a Docker image. See its README.

## Development

```bash
python -m venv .venv
.venv/bin/pip install -e '.[polars,test]'
.venv/bin/pytest
```

The tests never call the network. `tests/fixtures/*.json` were recorded by
running the API's own code offline over synthetic packets
(`scripts/record_fixtures.py`, which needs a local copy of the API source).

## Licence

See [LICENSE](LICENSE).
