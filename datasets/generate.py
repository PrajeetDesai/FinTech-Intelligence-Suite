"""Rebuild the sample files:  python -m datasets.generate"""
from __future__ import annotations

from pathlib import Path

import pandas as pd

SAMPLES = Path(__file__).resolve().parent / "samples"

# Shown on the data pages. "role" labels the reconciliation files.
SAMPLE_FILES: dict[str, list[dict[str, str]]] = {
    "upi": [{"file": "upi_transactions_synthetic.csv", "title": "UPI payments sample"}],
    "aml": [{"file": "aml_transfers_synthetic.csv", "title": "Account transfers sample"}],
    "recon": [
        {"file": "recon_bank_statement_synthetic.csv", "title": "Bank statement sample", "role": "bank"},
        {"file": "recon_company_ledger_synthetic.xlsx", "title": "Company ledger sample", "role": "ledger"},
        {"file": "recon_payment_gateway_synthetic.csv", "title": "Payment gateway sample", "role": "gateway"},
    ],
}


def write_samples(folder: Path = SAMPLES) -> list[Path]:
    from datasets.generators.aml import generate_aml
    from datasets.generators.reconciliation import generate_reconciliation
    from datasets.generators.upi import generate_upi

    folder.mkdir(parents=True, exist_ok=True)
    recon = generate_reconciliation()
    frames: dict[str, pd.DataFrame] = {
        "upi_transactions_synthetic.csv": generate_upi(),
        "aml_transfers_synthetic.csv": generate_aml(),
        "recon_bank_statement_synthetic.csv": recon["bank"],
        "recon_company_ledger_synthetic.xlsx": recon["ledger"],
        "recon_payment_gateway_synthetic.csv": recon["gateway"],
    }
    paths = []
    for name, frame in frames.items():
        path = folder / name
        if path.suffix == ".xlsx":
            frame.to_excel(path, index=False, sheet_name="Ledger")
        else:
            frame.to_csv(path, index=False, date_format="%Y-%m-%d %H:%M:%S")
        paths.append(path)
        print(f"{name}: {len(frame):,} rows")
    return paths


if __name__ == "__main__":
    write_samples()
