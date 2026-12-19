# ConvertX AI

ConvertX AI is a Python and Streamlit document-conversion application. Phases 1–9 are implemented: the dashboard and upload flow support real PDF, Word, spreadsheet, CSV, JSON, text, image, and PowerPoint conversions using local Python libraries. It also includes persistent SQLite history, security validation, background jobs, rotating logs, and application health monitoring. No AI model or paid API is required for file conversion.

## Requirements

- Python 3.12 or newer (the project has been tested with Python 3.13.3)
- pip

## Setup on Windows

From the project directory, create and activate a virtual environment, then install the dependencies:

```powershell
py -3.12 -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install --upgrade pip
python -m pip install -r requirements.txt
```

If Python 3.12 is not installed, replace `py -3.12` with `python` to use another supported version.

## Start the application

```powershell
python -m streamlit run app.py
```

Open the local URL printed by Streamlit, usually `http://localhost:8501`.

## Modern workspace navigation

ConvertX AI uses categorized workspace navigation for PDF tools, image tools,
document tools and conversion history. The dashboard provides real database-backed
statistics, tool search, dashboard upload, popular tools and recently used tools.
Settings persist appearance, output-quality and processing preferences using the
existing SQLite settings storage.

## AI Background Remover

The **Background Remover** page processes JPG, JPEG, PNG and WEBP images locally
with the U2Net segmentation model. The `rembg[cpu]` and ONNX Runtime dependencies
are included in `requirements.txt`.

The U2Net model is downloaded automatically by rembg on the first processing
run and cached under the local user model cache. Internet access is required for
this first model download; subsequent processing runs use the cached model. No
user image is sent to an external AI API.

The tool supports transparent PNG output, solid and custom replacement
backgrounds, JPG/WEBP export, image previews, batch processing, retrying failed
images, and ZIP downloads.

## Images to PDF

The **Images to PDF** page combines multiple JPG, JPEG, PNG, WEBP, BMP or TIFF
images into one PDF. Uploaded images can be reordered with Move Up/Move Down
controls, removed individually or cleared together. Page size, orientation,
fitting, margins, background, quality, filename, metadata, page numbers,
watermark and password protection are configurable. Transparent PNG and TIFF
images are supported, and Pillow applies EXIF orientation before rendering.

## Gemini document translation

The **Document Translator** page uses Gemini for real document translation.
No translation is performed unless a valid Gemini API key is configured.

Copy `.env.example` to `.env`, then set:

```text
GEMINI_API_KEY=your_api_key_here
GEMINI_MODEL=gemini-3.5-flash-lite
GEMINI_TIMEOUT_SECONDS=60
GEMINI_MAX_RETRIES=3
```

Keep the API key in `.env` and never commit it. Supported translation inputs
are PDF, DOCX, PPTX, XLSX, TXT, and CSV. Large text is split into chunks,
translated in sequence, and translated-only or bilingual outputs are offered.
Password-protected PDFs must be unlocked before translation. Scanned PDFs are
supported only when the Tesseract executable is installed and available on
`PATH`; otherwise the app reports that OCR is unavailable instead of claiming
that the document was translated.

## PDF conversions and tools

On **Upload document**, upload a PDF, choose an output format, and select **Convert PDF**. Generated files appear as downloads only after conversion completes successfully.

- **Word:** PDF to DOCX using `pdf2docx`.
- **Excel:** Extract detected PDF tables into separate worksheets.
- **PowerPoint:** Create one slide per page, using a 150 DPI page image.
- **Images:** Render every page as PNG or JPG. Download individual pages or all pages in a ZIP. Choose 72, 96, 150, or 300 DPI.
- **TXT:** Extract selectable text from all pages.

Use the **PDF tools** page to merge PDFs, split a PDF into selected page ranges, optimize/compress a PDF, or rotate every page or selected pages. Page ranges are 1-based; for example, `1-3,5`.

Use **PDF Password Remover** on the PDF tools page to unlock one or more PDFs
that you are authorized to access. Enter the supplied password, verify the
processing preview, and download the unlocked PDF or batch ZIP. The password is
used only for the current processing request and is not persisted or logged.
Unknown passwords are never guessed or bypassed.

## Word and text conversions

- **DOCX to TXT:** Extract paragraphs and tables in document order.
- **TXT to DOCX:** Create a Word document with a paragraph for each input line.
- **DOCX to PDF:** Uses LibreOffice in headless mode when installed. LibreOffice is not installed in the current development environment, so this conversion reports a clear installation error here rather than generating a substitute or incomplete PDF.

## Spreadsheet and structured-data conversions

- **XLSX to CSV:** Choose one worksheet or export every non-empty worksheet as separate CSV downloads.
- **XLSX to JSON:** Export worksheets as named arrays of records, using the first non-empty row as column headers.
- **XLSX to PDF:** Export worksheet data as readable, paginated tables.
- **CSV to XLSX:** Preserve row/column structure and infer basic booleans, numbers, and ISO dates.
- **CSV to JSON:** Convert each row to an object; values are kept as text.
- **JSON to XLSX / CSV:** Accept an array of objects or an object containing named arrays of objects. Named arrays become separate worksheets or downloads. Nested objects flatten to dotted column names (for example `customer.address.city`); nested arrays are written as compact JSON text. Missing fields are blank.

## Image conversions

- **Format conversion:** JPEG, PNG, WEBP, BMP, and TIFF conversions supported by the installed Pillow engine.
- **Image to PDF:** One image or a batch of images becomes a paginated PDF with A4 or Letter size and portrait or landscape orientation.
- **Compression:** JPEG, PNG, and WEBP compression with quality selection. The UI reports before/after sizes and only describes compression as successful when the output is smaller.
- **Resizing:** Percentage or custom pixel dimensions, optional aspect-ratio preservation, and LANCZOS resampling.
- **Inspection:** Actual format, dimensions, colour mode, transparency, preview, and frame count are validated and displayed.
- **Batch operations:** A common format can be applied to selected images; successful conversions remain available when one file fails.

Transparent content is flattened onto a configurable background when converting to JPEG or PDF. Image decompression is limited to 40 million pixels.

## PowerPoint conversions

- **PPTX to TXT:** Extracts ordered slide titles, text boxes, paragraphs, and table contents.
- **PPTX to PDF:** Uses LibreOffice headless conversion when LibreOffice is installed.
- **PPTX to PNG/JPG:** Uses LibreOffice to render a PDF, then PyMuPDF to create ordered slide images at selectable resolution. JPG quality is configurable.
- **Inspection:** Displays slide count, slide dimensions, and a text/table preview.
- **Batch operations:** Multiple presentations can be converted with shared output settings and partial-failure status.

LibreOffice is an optional external dependency for PPTX and DOCX PDF rendering. No substitute PDF is generated when it is unavailable. Embedded images are not OCR-processed.

## Persistent storage and Phase 8

- SQLite database: `convertx.db`
- SQLAlchemy models: documents, conversions, artifacts, settings, and background jobs
- Alembic migrations in `alembic/`
- Persistent uploads in `storage/uploads/`
- Persistent outputs in `storage/converted/`
- Temporary resources in `storage/temp/`
- Validated database backups in `storage/backups/`
- Conversion History search, filters, pagination, downloads, and deletion
- Database-backed dashboard statistics and most-used output formats
- Retention cleanup and orphan/missing-artifact detection

## Security and Phase 9

- File-size limits and signature/extension/MIME mismatch validation
- PDF, Office ZIP, image, JSON, CSV, and UTF-8 text validation
- Office macros and embedded executable content rejection
- Optional ClamAV integration through `clamscan`
- Mandatory ClamAV mode is configurable and never claims a scan occurred when unavailable
- Structured JSON application and error logs in `logs/`
- Rotating log files
- Lightweight background job queue using Python threads
- Queued, processing, completed, and failed job states
- Duplicate-job protection and abandoned-job recovery
- Application health, database health, storage health, disk usage, and average duration metrics

Environment defaults are documented in `.env.example`. Copy it to `.env` and keep secrets outside source control.

## Limitations and file handling

- Scanned PDFs without selectable text are rejected; OCR/Tesseract is not configured.
- PDF-to-Word layout and formatting are best-effort. PDF-to-Excel only exports tables PyMuPDF detects; borderless or complex tables may not be recognized.
- PDF-to-PowerPoint preserves page appearance as images, so slide text is not editable. Mixed page sizes are fitted within the presentation slide dimensions.
- XLSX-to-PDF uses table-based ReportLab layout and does not preserve Excel styling, formulas, charts, or page setup. Very wide worksheets are exported in column sections.
- Excel output protects against formula injection by escaping formula-like text. CSV-to-Excel type inference is intentionally basic.
- Compression is best-effort and may not reduce every file's size; the app reports the actual input and output sizes.
- The upload page limits files to 25 MB each and 100 MB total per session. PDF tools also limit each uploaded file to 25 MB and merged inputs to 100 MB combined.
- Uploads and conversion outputs are held in memory for the current Streamlit session; the converters do not write user documents to disk. Files are not persisted across sessions.
- Conversion history is not persisted. FastAPI and OCR are not part of these phases.

## Tests

The complete suite contains 81 automated tests covering conversions, storage, migrations,
security validation, background jobs, and Streamlit upload workflows.

Run the complete unit and Streamlit app-test suite:

```powershell
.\.venv\Scripts\python.exe -m unittest discover -s tests -v
```

PDF test documents are generated locally by the test helpers; no external samples are required.

## Project layout

```text
app.py                              Streamlit entry point and navigation
app_pages/                          Dashboard, upload, PDF tools, history, settings
convertx/
  converters/                       PDF, Word, Excel, CSV, and JSON converters
  services/conversion_service.py    Output artifacts and conversion orchestration
  files.py                          File detection and output-format definitions
  uploads.py                        In-memory upload handling and upload UI
tests/                              Generated PDF fixtures and automated tests
requirements.txt                    Python dependencies
```

