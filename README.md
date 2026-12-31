# FinTech Intelligence Platform

Three independent data science projects in one local web application:

| Project | Questions it answers |
|---|---|
| **UPI Transaction Intelligence** | How many payments succeed? Which banks, hours and payment types fail most? Which payments look unusual? How likely is the next one to fail? |
| **AML Graph Intelligence** | Which accounts move money in circles, chains or bursts? Which transfer links are unusual? What should a reviewer look at first? |
| **Automated Financial Reconciliation** | Which records match across two to six files? What is missing, repeated, late or different in amount, and why? |

It runs on your own computer with Python and a browser. It connects to no bank, payment network or outside service.

> **Synthetic data only.** Every bundled record is made up and carries a red "Synthetic data" stamp. Do not load real customer
> data. AML alerts are possible indicators for a person to review. They are not proof of a crime.

## Start

You need Python 3.12 or newer, and the internet once to install the packages. Nothing else: no Node.js, no Docker.

**Windows (PowerShell), in the project folder:**

```powershell
.\start.bat
```

**Linux or macOS:** `sh start.sh` (on macOS, XGBoost also needs `brew install libomp`)

The first start takes a few minutes, up to ten on an older computer. It creates a private environment in `.venv`, installs the
packages and opens the browser. The three projects then load their sample files and train their first models, which you can
follow on the pages. Later starts take a few seconds.

**To stop,** press Ctrl+C in the window. A task that is still running, such as training, is finished first. Press Ctrl+C again
to stop at once.

**The same by hand (PowerShell):**

```powershell
python -m venv .venv
.\.venv\Scripts\python -m pip install -r requirements.txt
.\.venv\Scripts\python run.py
```

On Linux and macOS, write `.venv/bin/python` instead of `.\.venv\Scripts\python`.

| Page | Address |
|---|---|
| Home, all three projects | <http://127.0.0.1:8000> |
| UPI Transaction Intelligence | <http://127.0.0.1:8000/upi.html> |
| AML Graph Intelligence | <http://127.0.0.1:8000/aml.html> |
| Automated Financial Reconciliation | <http://127.0.0.1:8000/reconciliation.html> |
| History of everything that was done | <http://127.0.0.1:8000/history.html> |
| API documentation | <http://127.0.0.1:8000/api/docs> |

Options for `run.py`, `start.bat` and `start.sh`:

| Option | Meaning |
|---|---|
| `--port 9000` | Use another port. If the port is taken, the next free one is used and shown in the window |
| `--modules aml` | Run only some projects: any of `upi`, `aml`, `recon`, separated by commas |
| `--no-browser` | Do not open the browser |
| `--host 0.0.0.0` | Let other computers connect. **There is no login**, so use this only on a network you trust |

## Step by step, with pictures

All pictures show the running application with its synthetic sample data. Click a picture to see it in full size.

1. [Start and choose a project](#1-start-and-choose-a-project)
2. [Add your own file](#2-add-your-own-file)
3. [Work with UPI payments](#3-work-with-upi-payments)
4. [Review money flows (AML)](#4-review-money-flows-aml)
5. [Reconcile files](#5-reconcile-files)
6. [Reports, history and quick search](#6-reports-history-and-quick-search)
7. [Light theme and phone](#7-light-theme-and-phone)

### 1. Start and choose a project

Run `.\start.bat`. The browser opens the home page, with the latest figures of each project. The first time, wait about a
minute until the sample data is ready. Then choose **UPI**, **AML** or **Reconciliation** at the top.

![Home page with the three projects and their latest figures](docs/screenshots/home.webp)

### 2. Add your own file

The same steps work in every project. In **Data**, choose **Upload a file**, confirm that the file holds no real customer data,
and pick a CSV or Excel file.

![Data page with the upload area](docs/screenshots/upload-1.webp)

Connect the columns. The suite suggests a column for each field, and you can change every choice.

![Each field with its suggested column and first values](docs/screenshots/upload-2.webp)

Select **Check the file**. You see how many rows can be used and what is wrong with the others. Then select **Import**.

![Result of the check with the import button](docs/screenshots/upload-3.webp)

The project opens your data at once.

![The imported file, opened in the UPI project](docs/screenshots/upload-4.webp)

### 3. Work with UPI payments

**Overview:** the success rate and a dial of 24 hours. Each column is an hour, and its red foot shows the failed payments.

![UPI overview with the 24-hour dial](docs/screenshots/upi-overview.webp)

**Trends, Volume, Banks and Failures** show when, where and why payments fail. The filters at the top work on all of them.

| Trends | Volume |
|---|---|
| ![Payments and their value over time](docs/screenshots/upi-trends.webp) | ![Payments compared with the expected level](docs/screenshots/upi-volume.webp) |
| **Banks** | **Failures** |
| ![Streams of payments between banks](docs/screenshots/upi-banks.webp) | ![Failure reasons and suspected outages](docs/screenshots/upi-failures.webp) |

**Unusual payments:** each star is a payment that does not fit the usual habits. Select one to see why.

![Unusual payments as stars](docs/screenshots/upi-unusual.webp)

**Prediction:** fill in the sentence and select **Predict**. The needle shows the chance of failure, and the reasons follow below.

![Chance of failure for one payment](docs/screenshots/upi-predict.webp)

Under **Models** you train the models and compare their measured results.

![Trained models with their test results](docs/screenshots/upi-models.webp)

### 4. Review money flows (AML)

**Overview:** each ray is an alert that waits for a person. An alert is a possible indicator, not proof of a crime.

![AML overview, one ray for each alert](docs/screenshots/aml-overview.webp)

**Network:** the accounts and the money between them. Zoom, drag, select an account, or replay the transfers over time.

![Transfer network between accounts](docs/screenshots/aml-network.webp)

**Alerts:** open an alert to see the money trail, the reasons and suggested checks. Then save your decision with a note.

| List of alerts | One alert |
|---|---|
| ![List of alerts with filters](docs/screenshots/aml-alerts.webp) | ![Details of one alert](docs/screenshots/aml-alert.webp) |

**Accounts** lists every account with its score. In **Rules and models** you set what counts as a pattern and run the analysis again.

| Accounts | Rules and models |
|---|---|
| ![Accounts by risk score](docs/screenshots/aml-accounts.webp) | ![Settings of the analysis](docs/screenshots/aml-rules.webp) |

### 5. Reconcile files

In **New comparison**, choose two to six files, set the rules and select **Compare the files**.

![Choosing the files and the rules](docs/screenshots/recon-run.webp)

**Overview:** the part the two coins share is the part that matches. Below, you see where every record went.

| Overview | Where every record went |
|---|---|
| ![Two coins that overlap by the share of matching records](docs/screenshots/recon-overview.webp) | ![Flow of matched and unmatched records](docs/screenshots/recon-flow.webp) |

**Results:** go through the open items and accept or reject each possible match. Your decisions are kept.

![Open items with accept and reject buttons](docs/screenshots/recon-results.webp)

### 6. Reports, history and quick search

In **Reports**, choose PDF, Excel or CSV. The file is downloaded, and a copy stays in the list.

![Reports page](docs/screenshots/upi-reports.webp)

Pages of a PDF report:

![Pages of the UPI performance summary](docs/screenshots/report-pdf.webp)

**History** lists everything that was done. **Ctrl+K** finds any section, dataset, account or payment.

| History | Quick search |
|---|---|
| ![History of imports, training and reports](docs/screenshots/history.webp) | ![Command line opened with Ctrl+K](docs/screenshots/command.webp) |

### 7. Light theme and phone

The sun or moon at the top right switches the theme. The pages also fit a phone.

![Home page in the light theme](docs/screenshots/home-day.webp)

![Home, UPI, AML and Reconciliation on a phone](docs/screenshots/phone.webp)

## The pages

The suite looks like an observatory, after the stone instruments of Jantar Mantar in Jaipur. Each project has its own instrument
and its own way of showing data:

| Page | What you see | How to read it |
|---|---|---|
| Home | Three instruments on one horizon | One for each project, with its latest figures below |
| UPI | A dial of 24 hours | Each column is an hour. Its height is the number of payments, its red foot the part of them that failed. **Play the day** walks through the hours |
| AML | An eclipse | Each ray is an alert. Its length is the score, its colour the level. Select a ray to open the alert |
| Reconciliation | Two coins | Each coin is a file, and its size is the number of records. The part they share is exactly the part that matches |

- **Sections** are on the scale at the foot of the window.
- **Ctrl+K** or **/** opens a command line. It goes to every section and dataset, and finds accounts, payments and records in the open dataset.
- **The sun or moon** at the top right switches between the light and the dark theme. Your choice is remembered.
- **The table button** next to a chart shows its values as a table.
- The pages work from phone to desktop size and with the keyboard. If your system asks for less motion, nothing moves.

## Technologies

| Part | Built with |
|---|---|
| Pages | HTML5, CSS3 and plain JavaScript. Chart.js and the canvas of the browser draw the charts. No framework and no build step |
| Server | Python, FastAPI (REST API), Uvicorn |
| Data | pandas, NumPy, calamine and openpyxl for Excel files, fpdf2 for PDF reports |
| Models | scikit-learn, XGBoost, SciPy |
| Network analysis | NetworkX |
| Database | SQLAlchemy with SQLite, or PostgreSQL if you prefer it |

## Use your own files

Open a project, choose **Data**, then **Upload a file**. There are four steps: choose the file, connect its columns, check the
result, import. Nothing is stored in the project until you import.

- **File types:** CSV, TSV and Excel (`.xlsx`, `.xlsm`), up to 25 MB and 200,000 rows. Save old `.xls` files as `.xlsx` first.
- **Column names do not matter.** The suite suggests which column is which, and you can change every choice.
- **Bank statements** may have the account details above the table. The row with the column names is found automatically.
- **Amounts** may use Indian or international commas, a currency sign, brackets for negatives, or Dr/Cr.
- **Dates** may be day-first or month-first. A file that could be read both ways is taken as day-first, and you can change that
  before the import.
- **Rows that cannot be used** are listed with their row number and the reason. They are never dropped silently.

### Files to try

The sample files in [datasets/samples](datasets/samples) are loaded at the first start. The files in
[datasets/test_files](datasets/test_files) were used to test the upload. Each has another layout, and all of them are synthetic.

| Project | File | What it tests | Rows that can be used |
|---|---|---|---|
| UPI | `upi_other_layout_synthetic.csv` | Other column names, date and time in two columns, `₹` amounts, UPI IDs that are replaced with codes | 2,956 of 3,025. The other 69 have an unclear status |
| UPI | `upi_october_payments_synthetic.csv` | The file in the pictures above | 3,000 of 3,000 |
| AML | `aml_two_sheets_synthetic.xlsx` | An Excel file with the data on the second sheet, and two columns called "Account" | 2,933 of 2,933 |
| Reconciliation | `recon_bank_statement_drcr_synthetic.csv` | Day-first dates and a Dr/Cr column | 252 of 252 |
| Reconciliation | `recon_ledger_debit_credit_synthetic.xlsx` | Separate debit and credit columns | 254 of 254 |
| Reconciliation | `recon_gateway_semicolon_synthetic.csv` | Semicolons between the columns | 256 of 256 |

Upload the three reconciliation files together: with the bank statement as the base file, 81.3% of the records match.

### Dataset formats

The column names below are examples. The ones in **bold** are needed, the others make the analysis richer.

**UPI:** **date and time, amount, status, payer bank, payee bank**; also transaction ID, payer, payee, UPI app, payment type,
merchant category, device, network, state, failure reason, response time (ms)

```csv
Txn ID,Date and Time,Amount,Status,Payer Bank,Payee Bank,Payer ID,Payee ID,UPI App,Failure Reason
T1001,2026-11-03 18:42:10,1499.00,SUCCESS,Banyan Bank,Neem Bank,USER-17,SHOP-04,Comet Pay,
T1002,2026-11-03 18:43:55,250.00,FAILED,Neem Bank,Sandal Bank,USER-08,USER-31,Peacock Pay,Payer bank timeout
```

**AML:** **date and time, from account, to account, amount**; also transaction ID, channel, from region, to region, and a 0/1
label, which only the supervised model needs

```csv
Transfer ID,Date and Time,From Account,To Account,Amount,Channel,Label
X501,2026-11-02 10:15:00,AC-0012,AC-0407,48500.00,IMPS,0
X502,2026-11-02 11:02:30,AC-0407,AC-0533,47900.00,NEFT,0
```

**Reconciliation:** **date**; **amount**, or **debit** and **credit**; at least one of **reference, description, counterparty**;
also a Dr/Cr marker and the currency. Upload two to six files. They may use different layouts:

```csv
Date,Narration,Ref No,Withdrawal,Deposit,Balance
03/11/2026,NEFT CR-ASTER TRADERS,UTR8812,,"1,25,000.00","4,10,000.00"
04/11/2026,UPI DR-INDIGO STUDIO,UTR8813,"2,360.00",,"4,07,640.00"
```

```csv
Posting Date,Party Name,Bank Reference,Amount
2026-11-03,Aster Traders,UTR8812,125000.00
2026-11-05,Indigo Studio,UTR8813,-2360.00
```

A real date column is needed. A running step number (as in the public PaySim dataset) cannot be used as a date.

**Personal data.** Uploads are for test data, and you confirm this with each file. As a safeguard, columns that look like email
addresses, UPI IDs, PAN, Aadhaar, card or mobile numbers are pointed out before the import and can be replaced with codes.
Equal values get equal codes, so the analysis still works. The original upload is deleted after the import.

You can also create synthetic datasets of any size under **Data**, then **Generate synthetic data**. The same seed always gives
the same data.

## What each project does

### UPI Transaction Intelligence

- Success and failure rates, value, volume and response time, by hour, day, week, bank, app, payment type, network or state
- Bank comparison with separate technical and business failures, and the streams of payments between every pair of banks
- Failure patterns: risky combinations with their statistical strength, suspected outages, failure reasons
- Volume monitoring: hours and days with far more or fewer payments than expected, and how close the expected level is
- Unusual payments: Isolation Forest combined with rules, each payment with its reasons
- Failure prediction with XGBoost, random forest and logistic regression, for one payment or a whole file

### AML Graph Intelligence

- A directed transfer network (NetworkX) that you can zoom, filter and replay over time
- Eight patterns: circular flow, rapid chain, many to one, one to many, just below threshold, quiet account wakes up, unusual
  link, unusual behaviour
- An account score from 0 to 100, always shown with its parts, its reasons and what moved the trained model
- The money through each account: who pays it, whom it pays, and how much
- Alerts with the money trail, ordinary explanations, suggested checks, and a review history with status and notes
- An investigation report for each alert

### Automated Financial Reconciliation

- Two to six files. The first is the base, and each of the others is compared with it
- Matching in stages: exact matching in SQL, then tolerance on amount and date, then fuzzy matching on reference, text, amount
  and date. Each record is used once, and the best overall assignment wins
- Duplicates, missing records, amount and date differences, each with a likely cause such as a fee, tax, rounding or swapped
  digits
- Close calls are left to you, for example two equal payments of one party without a reference
- Your decisions are kept. An optional model, trained on synthetic files with known answers, also learns from them

### Reports and history

Every project makes PDF, Excel and CSV reports, which stay under **Reports** until you delete them. **History** lists every
import, analysis, training run, review and report, and can be downloaded as CSV.

## Model training and testing

The first start trains every model on the samples. To train again, or on your own data:

| Project | Where | What it needs |
|---|---|---|
| UPI | **Prediction**, then **Models**, then **Train** | At least 1,000 payments with some failures throughout the period |
| AML | **Rules and models**, then **Train** | A 0/1 label column with at least 20 accounts of each kind. Patterns and outlier scores need no labels |
| Reconciliation | **Matching model**, then **Train** | Nothing. It learns from synthetic files, and your own decisions on possible matches count more |

The Models page shows accuracy, precision, recall, F1 score, ROC-AUC with its 95% range, average precision and Brier score,
next to what a fixed answer would score. That comparison matters because failures are rare: a model that never warns is right
92% of the time and still useless. Results on the bundled samples:

| Model | How it is tested | Result |
|---|---|---|
| Payment failure (XGBoost, random forest, logistic regression) | Learns from the first 70% of the payments, is tuned on the next 10%, and is tested once on the most recent 20% | ROC-AUC 0.74 (0.71 to 0.77), F1 0.35 to 0.36, accuracy 89% to 91%. Many failures are random, so it ranks risk and does not foretell single payments |
| AML accounts (same three) | Five-fold cross-validation. Accounts linked by labelled transfers stay together, so no model is tested on a ring it has partly seen | ROC-AUC 0.92 to 0.93, F1 0.74 to 0.78 |
| Learned matcher (random forest, logistic regression) | Three synthetic file sets that are not used in training: 524 pairs, 52 of them wrong | ROC-AUC 0.98, a rough guide because wrong pairs are few |
| Expected payment volume (Poisson regression) | Each of the last four weeks is predicted from the weeks before | MAE 7.1 and RMSE 10.7 payments an hour. Repeating the week before gives 7.8 and 12.2 |

Detection without training, measured against problems planted in the samples:

| Check | Result |
|---|---|
| Unusual payments (Isolation Forest) | Of the 1% marked, 64 of the 66 planted ones. Most others marked are rare but ordinary |
| AML alerts | 270 of 273 planted transfers are covered. 32 of the 51 alerts are about them, and a person has to clear the rest |
| Reconciliation | 99.4% of the true pairs are matched or offered for review, with no wrong automatic match |

How wrong conclusions are avoided: every input of a prediction was known before the payment, cut-offs and the choice of model
never use the test data, planted labels are never an input, and the automatic tests train on mixed-up answers to prove that
nothing leaks. These numbers describe made-up data. Real data is messier, so expect lower results.

## Run the projects separately

Each project has its own page, API, models, tables and reports, and none of them imports another.

```powershell
.\start.bat --modules upi
.\start.bat --modules aml
.\start.bat --modules recon
```

You can run several side by side, each in its own window. If one is already running, a second start opens the running one, so
two programs never write to the same project.

## Settings

Copy `.env.example` to `.env` and change what you need. Every setting is optional.

| Setting | Default | Meaning |
|---|---|---|
| `FIS_MODULES` | `upi,aml,recon` | Projects to run |
| `FIS_SEED_DEMO` | `1` | Load the samples into an empty project at the start. `0` starts empty |
| `FIS_HOST`, `FIS_PORT` | `127.0.0.1`, `8000` | Address and port |
| `FIS_MAX_UPLOAD_MB`, `FIS_MAX_ROWS` | `25`, `200000` | Upload limits |
| `FIS_MODEL_THREADS` | `2` | Processor threads for training |
| `FIS_STORAGE_DIR` | `storage` | Folder for the database, uploads, models and reports |
| `FIS_DATABASE_URL` | empty | Empty means SQLite in the storage folder |

To start again from nothing, stop the suite and empty the `storage` folder.

### PostgreSQL (optional)

Create an empty database, then install the driver:

```powershell
.\.venv\Scripts\python -m pip install -r requirements-postgres.txt
```

Put the address in `.env`. The tables are created at the next start.

```
FIS_DATABASE_URL=postgresql+psycopg://user:password@localhost:5432/fintech_suite
```

## API

Everything on the pages goes through a REST API, described at <http://127.0.0.1:8000/api/docs>. That one page loads its viewer
from cdn.jsdelivr.net, so it needs the internet. Everything else works offline. Long tasks (training, analysis, comparison)
return a job number, and `/api/jobs/{id}` reports the progress.

## Folders

```
run.py, start.bat, start.sh   start the suite
backend/
  api/                 REST routes, one file for each project
  preprocessing/       reading files, column mapping, cleaning, validation, masking
  analytics/           UPI trends, banks, failure patterns, volume monitoring
  graph_analytics/     AML network, patterns, scoring, explanations
  reconciliation/      matching stages, differences and their causes
  ml_models/           upi/, aml/, reconciliation/: training, testing, prediction
  database/            tables, sessions, queries (SQLAlchemy)
  reports/             PDF, Excel and CSV writers
  services/            what each project does, step by step
datasets/
  samples/             the five synthetic sample files
  test_files/          six more synthetic files in other layouts, to try the upload
  generators/          the code that makes them (python -m datasets.generate)
frontend/              HTML, CSS and plain JavaScript, no build step
  css/, js/core/, js/shared/, js/upi/, js/aml/, js/reconciliation/, js/suite/
  img/                 the instruments by day and by night, made for this project with Blender
  vendor/              Chart.js and the Anek Latin font, stored locally
docs/screenshots/      the pictures in this file
storage/               created at run time: database, uploads, models, reports
tests/                 automated tests
```

## Tests

```powershell
.\.venv\Scripts\python -m pip install -r requirements-dev.txt
.\.venv\Scripts\python -m pytest
```

The tests use temporary folders and never touch `storage`. Set `FIS_TEST_DATABASE_URL` to an empty PostgreSQL database to run
them there.

## Limits

- It is a demonstration for one user on one computer: there are no accounts, no login and no encryption of the database.
- Files are read as a whole. There is no live feed and no connection to a bank.
- One long task runs at a time, and at most twelve can be waiting or running.
- Models learn only when you press **Train**. They do not update themselves when new data arrives.
- An alert, a score or a prediction is a hint for a person. It is not a decision and not proof.

Chart.js is under the MIT licence and Anek Latin under the SIL Open Font Licence. Both licence texts are next to the files.
