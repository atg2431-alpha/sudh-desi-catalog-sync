# Sudh Desi — Automated AI Catalog & Inventory Synchronization

An automated, reusable Python + AI pipeline that updates the **Product Details** Excel catalog using incoming **Farmer Extract** delivery and pricing sheets, while safely flagging ambiguous SKU matches, separating unmatched products, and preserving all untouched fields.

---

## 1. Problem & Real-Data Findings

Inspecting the supplied files (`Product Details XL.xls` and `Farmer Extract XL.xls`) revealed several real-world data challenges beyond simple name matching:

1. **Misleading `.xls` Extensions:** Both `.xls` files have `PK\x03\x04` (OOXML `.xlsx`) signatures rather than legacy binary BIFF `.xls`. Standard `pandas.read_excel()` fails under `xlrd` unless file magic bytes are inspected.
2. **Bilingual & Multi-Variant Catalog Naming:** `parent_product_name` mixes English, Hindi, and marketing descriptors (e.g., `Palak / Spinach - Natural`, `Raw Banana (For Curry) - Natural`), while `child_product_name` encodes Hindi weight/count tokens (`ढाई सौ ग्राम`, `आधा किलो`, `एक`, `950 - 1050 gm`).
3. **Pack-Size Disambiguation & Stock Semantics:**
   - `Yellow Capsicum` has two variants in the catalog (`250 gm` on row 517 and `500 gm` on row 518). The Farmer Extract entry has `Delivered Qnty = 2 kg`, `Pack Size = 0.25`, `Count of Pack = 8` (`=D4/G4`), and `Sale Price = 55` (per 250 gm pack).
   - Matching `Pack Size = 0.25 kg` (`250 g`) uniquely selects row 517 (`250 gm`), and incrementing `stock` by **`Count of Pack` (`+8` sellable packs)** matches per-SKU pack inventory (configurable via `--stock-mode delivered_qty` if raw delivered weight/count is desired).
4. **Cross-Unit Equivalence:** `Papaya` appears as `Unit = kg` (`Pack Size = 1`) in Farmer Extract, whereas the catalog lists `quantity = 1, unit = Piece` with `child_product_name = '950 - 1050 gm'` (~1 kg).
5. **Ambiguity & False-Positive Traps:**
   - `Rose Apple` (`Pack Size = 0.25`, `Sale = ₹45`) has catalog variants `Rose Apple/Panneer - Natural` at `500 gm` (₹145) and `1 kg` (₹279)—neither matching `250 gm`, plus a 3.2x price gap—requiring manual review rather than silent auto-update.
   - `Beetroot Ooty` (`Vegetables`) must not cross-match into `Kanji Traditional Drink (Beetroot)` (`Ready to Eat`), and `Mint Leaves` / `Cauliflower, 1 pc` / `Lettuce Green` must cleanly surface as unmatched.
6. **Data Hygiene:** `Product Details XL.xls` contains 3 completely blank trailing rows (rows 816–818) and `374` rows categorized as `Not Used`.

---

## 2. Approach & Research Inspiration

Our multi-stage pipeline combines deterministic domain guardrails with modern entity-matching research:

- **Attribute-Aware Normalization (*Ditto*, Li et al., VLDB 2021):** Strips boilerplate suffixes (`- Natural`, `(For Curry)`), splits `/` aliases (`Palak / Spinach` $\rightarrow$ `["palak", "spinach"]`), maps Hindi/regional produce synonyms, and extracts canonical SI pack sizes (`g`, `ml`, `piece`, `bundle`) from both English ranges and Devanagari size words.
- **Hybrid Lexical + Corpus TF-IDF + Dense Semantic Retrieval:** Combines `rapidfuzz` (`token_sort_ratio` / `token_set_ratio`), word + character n-gram TF-IDF cosine similarity (down-weighting frequent generic tokens like `leaves` or `green`), and local `SentenceTransformer` embeddings (`all-mpnet-base-v2`, with `all-MiniLM-L6-v2` fallback).
- **Top-$K$ Joint Selection & Abstention (*ComEM*, Wang et al., COLING 2025; *Decision Model Cascades*, Steiner et al.):** Evaluates the top-5 candidate pool jointly instead of isolated binary yes/no matching, enforcing category compatibility and pack-size gates before triaging every item into:
  - `AUTO_MATCHED` (high score, clear runner-up margin, compatible category & pack size, active catalog status)
  - `AMBIGUOUS_REVIEW` (abstains and flags competing variants, pack-size mismatches, `'Not Used'` SKUs, or sharp price divergences)
  - `UNMATCHED` (new/unmapped farmer items)
- **Optional LLM Cascade (*Peeters & Bizer*, arXiv:2310.11244; *Narayan et al.*, PVLDB 2022):** When `--use-llm` is passed (with `GEMINI_API_KEY` or `OPENAI_API_KEY`), only `AMBIGUOUS_REVIEW` top-$K$ pools are escalated to an LLM judge with strict JSON schema output—keeping bulk execution fast, deterministic, and offline-capable by default.

---

## 3. Repository Structure

```text
├── config.yaml                 # Column mappings, thresholds, guardrails, synonyms
├── main.py                     # Reusable CLI & run_sync() orchestrator
├── app.py                      # Optional Streamlit Human-in-the-Loop review UI
├── pyproject.toml              # Packaging & pytest configuration
├── requirements.txt            # Dependencies
├── src/
│   ├── models.py               # Typed dataclasses & config loader
│   ├── normalizer.py           # Text cleaning, alias splitting, Hindi/English unit parsing
│   ├── loader.py               # Magic-byte Excel ingestion, formula fallback, deduping
│   ├── matcher.py              # Hybrid retrieval, guardrails, triage & optional LLM cascade
│   └── updater.py              # Cell-preserving openpyxl updater & 5-tab report writer
├── api/
│   └── server.py               # FastAPI backend for Inventory Explorer & Farmer Sync
├── frontend/                   # Lovable React + TanStack Start Operations Hub dashboard
├── docs/                       # Problem statement & solution design PDFs/LaTeX sources
├── tests/
│   ├── test_catalog_sync.py    # Unit, cell-preservation & Streamlit AppTest tests
│   └── test_api_server.py      # FastAPI endpoint & read/edit mode integration tests
├── assignment_data/            # Original input files
└── output/                     # Generated deliverables & walkthrough demo
    ├── Updated_Product_Details.xlsx
    ├── Reconciliation_Report.xlsx
    └── Sudh_Desi_Operations_Hub_Demo.mp4
```

### Walkthrough & Documentation
- **Product Demo Video:** [Sudh Desi Operations Hub Demo (`output/Sudh_Desi_Operations_Hub_Demo.mp4`)](output/Sudh_Desi_Operations_Hub_Demo.mp4)
- **Problem Statement:** [Problem Statement (`docs/01_Problem_Statement.pdf`)](docs/01_Problem_Statement.pdf)
- **Solution Design:** [Solution Design (`docs/02_Solution_Design.pdf`)](docs/02_Solution_Design.pdf)

---

## 4. Setup & Execution Steps

### Prerequisites & Clone
- **Python `>= 3.10`** (required for CLI, FastAPI backend, and Streamlit UI)
- **Node.js `>= 20.19` (or `>= 22.12`)** (required only for the React + TanStack Start frontend)

```bash
git clone https://github.com/atg2431-alpha/sudh-desi-catalog-sync.git
cd sudh-desi-catalog-sync
```

### Install Python Dependencies
```bash
python -m venv .venv
# Activate the virtual environment:
#   macOS/Linux: source .venv/bin/activate
#   Windows PowerShell: .venv\Scripts\Activate.ps1
pip install -r requirements.txt
```
*(Local embeddings use `sentence-transformers/all-mpnet-base-v2` when cached/available, or pass `--no-embeddings` for instant zero-model lexical + TF-IDF execution.)*

### Run the Automated Sync (CLI)
```bash
python main.py --product "assignment_data/Product Details XL.xls" --farmer "assignment_data/Farmer Extract XL.xls" --out-dir output
```

Useful optional flags:
- `--dry-run`: Print matching decisions without writing output Excel files.
- `--stock-mode delivered_qty`: Add raw `Delivered Qnty` instead of `Count of Pack` (default: `count_of_pack`).
- `--no-embeddings`: Run pure lexical + TF-IDF mode without loading PyTorch/Transformer embeddings.
- `--use-llm`: Escalate flagged ambiguous items to Gemini (`GEMINI_API_KEY`) or OpenAI (`OPENAI_API_KEY`).

### Launch the Full-Stack Operations Dashboard (Recommended)
1. **Start the FastAPI backend** (port `8000`):
   ```bash
   uvicorn api.server:app --reload --port 8000
   ```
2. **Start the React frontend** (in a second terminal):
   ```bash
   cd frontend
   npm install
   npm run dev
   ```
   Open `http://localhost:8080` in your browser (it connects to the FastAPI backend at `http://localhost:8000` by default, or falls back to Demo Preview Mode if the backend isn't running). Use the sidebar to switch between **Inventory Explorer** (with **Read-Only / Edit Mode** toggle, multi-facet filters, grouped variants, analytics, and `.csv`/`.xlsx` exports) and **Inventory Update** (Farmer Extract AI Sync).

### Launch the Streamlit Review UI (Standalone Alternative)
```bash
streamlit run app.py
```
Upload any Product + Farmer Excel pair (or use the built-in sample files), inspect/resolve `Manual Review Queue` items in-browser, and download both `Updated_Product_Details.xlsx` and `Reconciliation_Report.xlsx`.

### Run Automated Tests
```bash
# Backend & pipeline tests
pytest -v

# Frontend unit & routing tests
cd frontend && npm test
```

---

## 5. Results on Provided Assignment Files

Running `python main.py` on the provided data produces:
- **Catalog SKUs loaded:** `814` (rows `816–818` empty skipped cleanly)
- **Farmer items parsed:** `9`
- **Auto-matched & updated (`4`):**
  - `Palak` $\rightarrow$ Row `89` (`Palak / Spinach - Natural`, `1 Bundle`): Sale `29 -> 29`, MRP `30 -> 30`, Stock `990 + 45 = 1035`
  - `Yellow Capsicum` $\rightarrow$ Row `517` (`Yellow Capsicum - Natural [ढाई सौ ग्राम]`, `250 gm`): Sale `69 -> 55`, MRP `70 -> 55`, Stock `0 + 8 = 8`
  - `Raw Banana` $\rightarrow$ Row `527` (`Raw Banana (For Curry) - Natural [एक]`, `1 Piece`): Sale `25 -> 21`, MRP `25 -> 25`, Stock `1 + 4 = 5`
  - `Papaya` $\rightarrow$ Row `522` (`Papaya [950 - 1050 gm]`, `1 Piece`): Sale `55 -> 55`, MRP `55 -> 55`, Stock `3 + 5 = 8`
- **Flagged for manual review (`1`):** `Rose Apple` (pack-size mismatch `250 g` vs `500 g` / `1 kg` + close competing variants + ₹45 vs ₹145 price divergence)
- **Unmatched / new products (`4`):** `Cauliflower, 1 pc`, `Lettuce Green`, `Mint Leaves`, `Beetroot Ooty`
- **Preservation guarantee:** All other 11 columns on updated rows and all 14 columns on non-matched rows remain identical to the source workbook.
