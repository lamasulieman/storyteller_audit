# Storyteller Audit Pipeline

A small Python audit pipeline for validating digital story feeds. It checks structure, semantic consistency, and duplicate risk before producing a reusable batch report.

## Setup

1. Clone the repository.
2. Create and activate a virtual environment:

```bash
python3 -m venv .venv
source .venv/bin/activate
```

3. Install dependencies:

```bash
pip install -r requirements.txt
```

4. Copy `.env.example` to `.env` and add your Gemini API key:

```bash
cp .env.example .env
```

Edit `.env` and add:

```bash
GEMINI_API_KEY=your_api_key_here
```

## Dependencies

- `google-generativeai`
- `python-dotenv`

## Running

Default run with the sample feed:

```bash
python audit_pipeline.py
```

Run a specific feed file:

```bash
python audit_pipeline.py sample_data.json
```

Run a directory of feeds and write a report:

```bash
python audit_pipeline.py path/to/feeds/ --output reports/latest_report.json
```
