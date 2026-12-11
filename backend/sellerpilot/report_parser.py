"""Bounded CSV/XLSX parsing. Preview and commit run the same validators."""

import csv
import hashlib
import io
import json
import re
import unicodedata
import zipfile
from dataclasses import dataclass
from datetime import date, datetime
from decimal import Decimal, InvalidOperation
from typing import Literal

from openpyxl import load_workbook
from pydantic import BaseModel, Field, model_validator

from sellerpilot.config import CURRENCY, IST
from sellerpilot.report_specs import AD_FIELDS, FIELDS, REPORTS, ReportSpec

MAX_FILE = 8 * 1024 * 1024
MAX_ROWS = 20_000
MAX_COLUMNS = 160
MAX_ISSUES = 500
EMPTY = {"", "-", "—", "n/a", "na", "null"}
WINDOW = re.compile(r"\b(\d{1,2})\s*days?\b")
DATE_LAYOUTS = {
    "dmy": ("%d/%m/%Y", "%d-%m-%Y"),
    "mdy": ("%m/%d/%Y", "%m-%d-%Y"),
}
UNSIGNED = re.compile(r"(?:\d+|\d{1,3}(?:,\d{3})+|\d{1,2}(?:,\d{2})*,\d{3})(?:\.\d+)?")


class InvalidFile(ValueError):
    def __init__(self, message, sheets=(), sheet=None):
        super().__init__(message)
        self.sheets = sheets
        self.sheet = sheet


class ImportOptions(BaseModel):
    model_config = {"extra": "forbid"}

    kind: str = Field(min_length=1, max_length=42)
    sheet: str | None = Field(default=None, max_length=128)
    header_row: int = Field(default=1, ge=1, le=50)
    mapping: dict[str, int | None] = Field(default_factory=dict, max_length=60)
    date_format: Literal["dmy", "mdy"] = "dmy"
    fixed_start: date | None = None
    fixed_end: date | None = None
    attribution_days: int | None = Field(default=None, ge=1, le=30)
    attribution_basis: Literal["click", "view", "mixed", "unspecified"] = "unspecified"
    ad_type: Literal["SP", "SB", "SD"] | None = None
    profile: str | None = Field(default=None, min_length=1, max_length=180)

    @model_validator(mode="after")
    def validate_options(self):
        if self.kind not in REPORTS:
            raise ValueError("Unknown report type")
        if self.fixed_end and (not self.fixed_start or self.fixed_end < self.fixed_start):
            raise ValueError("End date requires a start date on or before it")
        if set(self.mapping) - set(REPORTS[self.kind].fields):
            raise ValueError("Column mapping includes an unknown field for this report")
        if any(index is not None and not 0 <= index < MAX_COLUMNS for index in self.mapping.values()):
            raise ValueError("Column indices must be within the supported range")
        return self


@dataclass(frozen=True)
class Formula:
    value: str


@dataclass
class RawReport:
    headers: list[str]
    rows: list[tuple[int, list[object]]]
    sheets: list[str]
    sheet: str | None


@dataclass(frozen=True)
class Issue:
    row_no: int | None
    field: str | None
    message: str


@dataclass
class ParsedRow:
    row_no: int
    original: list
    values: dict
    key: str


@dataclass
class ParsedReport:
    raw: RawReport
    mapping: dict[str, int | None]
    rows: list[ParsedRow]
    issues: list[Issue]
    error_count: int

    @property
    def coverage(self):
        starts = [row.values["day"] for row in self.rows if row.values.get("day")]
        ends = [row.values.get("end_day", row.values.get("day")) for row in self.rows if row.values.get("day")]
        return (min(starts), max(ends)) if starts else (None, None)

    @property
    def reported_periods(self):
        return len({(row.values["day"], row.values.get("end_day", row.values["day"]))
                    for row in self.rows if row.values.get("day")})


def normalized_header(value):
    return " ".join(re.findall(r"[a-z0-9]+", unicodedata.normalize("NFKC", value).lower()))


def json_value(value):
    if isinstance(value, Formula):
        return value.value
    if isinstance(value, (date, datetime)):
        return value.isoformat()
    if isinstance(value, Decimal):
        return str(value)
    return value


def collect_records(records, options: ImportOptions, sheets, sheet):
    headers = None
    rows = []
    for sequence, (row_no, values) in enumerate(records, 1):
        if len(values) > MAX_COLUMNS:
            raise InvalidFile(f"File exceeds {MAX_COLUMNS} columns")
        if sequence > MAX_ROWS + options.header_row:
            raise InvalidFile(f"File exceeds {MAX_ROWS:,} data rows")
        if sequence < options.header_row:
            continue
        if headers is None:
            headers = [str(json_value(value) or "").strip() for value in values]
            if any(len(value) > 600 for value in headers):
                raise InvalidFile("Header values are too long")
            continue
        if not any(value is not None and str(value).strip() for value in values):
            continue
        if len(values) > len(headers) and any(value is not None and str(value).strip() for value in values[len(headers):]):
            raise InvalidFile(f"Data on row {row_no} extends beyond the header")
        if any(len(str(json_value(value))) > 16_000 for value in values if value is not None):
            raise InvalidFile(f"Cell on row {row_no} exceeds the size limit")
        rows.append((row_no, values[:len(headers)]))
    if not headers or not any(headers):
        raise InvalidFile("Select the row containing the report's column names")
    return RawReport(headers, rows, sheets, sheet)


_BUYER_HEADERS = {
    "buyername", "buyeremail", "buyerphone", "buyerphonenumber", "buyeraddress",
    "customername", "customeremail", "customerphone", "customeraddress", "recipientname",
    "recipientphone", "shippingaddress", "shippingaddress1", "shippingaddress2",
    "shipaddress1", "shipaddress2", "shipaddress3", "shipphone", "billingaddress",
    "emailaddress", "phonenumber", "contactname", "recipientemail", "shipname",
}
_CONTACT = re.compile(r"(?i)[A-Z0-9._%+-]+@[A-Z0-9.-]+\.[A-Z]{2,}")


def check_buyer_data(values, *, header_candidate):
    for value in values:
        if not isinstance(value, str):
            continue
        key = "".join(char for char in value.casefold() if char.isalnum()) if header_candidate else ""
        if key in _BUYER_HEADERS or _CONTACT.search(value):
            raise InvalidFile("Remove buyer contact or address fields before uploading the report.")


def csv_report(content, options):
    encoding = "utf-16" if content.startswith((b"\xff\xfe", b"\xfe\xff")) else "utf-8-sig"
    decoded = content.decode(encoding)
    if "\x00" in decoded:
        raise InvalidFile("Save the report as UTF-8 CSV or UTF-16 with a byte-order mark")
    stream = io.StringIO(decoded, newline="")
    # Amazon reports commonly use CSV or tab-delimited exports. Sniffer falls back to comma.
    sample = "\n".join(decoded.splitlines()[options.header_row - 1:options.header_row + 4])[:16_384]
    try:
        delimiter = csv.Sniffer().sniff(sample, delimiters=",\t;").delimiter
    except csv.Error:
        delimiter = ","
    reader = csv.reader(stream, delimiter=delimiter, strict=True)

    def records():
        while True:
            row_no = reader.line_num + 1
            try:
                row = next(reader)
                check_buyer_data(row, header_candidate=row_no <= max(50, options.header_row))
                yield row_no, row
            except StopIteration:
                return

    return collect_records(records(), options, [], None)


def xlsx_report(content, options):
    with zipfile.ZipFile(io.BytesIO(content)) as archive:
        members = archive.infolist()
        if len(members) > 1_500 or sum(member.file_size for member in members) > 90 * 1024 * 1024:
            raise InvalidFile("Workbook exceeds the expanded file limit")
        if any(member.flag_bits & 1 for member in members):
            raise InvalidFile("Encrypted workbooks are unsupported")
        if any(member.filename.casefold().startswith(("xl/embeddings/", "xl/externallinks/", "xl/media/", "xl/comments")) for member in members):
            raise InvalidFile("Upload a data-only workbook without attachments, images, comments or external links.")
    workbook = load_workbook(io.BytesIO(content), read_only=True, data_only=False, keep_links=False)
    try:
        sheets = workbook.sheetnames
        selected = options.sheet or sheets[0]
        if selected not in sheets:
            raise InvalidFile("The selected worksheet was not found", sheets)
        sheet = workbook[selected]
        if not hasattr(sheet, "iter_rows"):
            raise InvalidFile("Select a data worksheet", sheets, selected)
        # The stored original includes every sheet, including hidden sheets.
        def privacy_rows(worksheet):
            worksheet.reset_dimensions()
            for i, row in enumerate(worksheet.iter_rows(), 1):
                if i > 100_000 or len(row) > 400:
                    raise InvalidFile("Workbook exceeds the privacy scan limits.")
                check_buyer_data((cell.value for cell in row), header_candidate=i <= max(50, options.header_row))
                yield i, row

        for worksheet in workbook.worksheets:
            if worksheet.title != selected:
                for _ in privacy_rows(worksheet):
                    pass
        # Ignore stale declared dimensions and enforce bounds while streaming actual rows.
        sheet.reset_dimensions()
        records = (
            (i, [Formula(str(cell.value)) if cell.data_type == "f" else cell.value for cell in row])
            for i, row in privacy_rows(sheet)
        )
        try:
            return collect_records(records, options, sheets, selected)
        except InvalidFile as exc:
            raise InvalidFile(str(exc), sheets, selected) from exc
    finally:
        workbook.close()


def read_report(filename, content, options):
    if not 0 < len(content) <= MAX_FILE:
        raise InvalidFile("Upload a nonempty file of at most 8 MiB")
    extension = filename.rpartition(".")[2].lower()
    try:
        if extension in {"csv", "tsv", "txt"}:
            return csv_report(content, options)
        if extension == "xlsx":
            return xlsx_report(content, options)
    except InvalidFile:
        raise
    except (UnicodeError, csv.Error, OSError, ValueError, zipfile.BadZipFile, KeyError, SyntaxError, TypeError, IndexError) as exc:
        raise InvalidFile("The selected file could not be read as CSV or XLSX") from exc
    raise InvalidFile("Select an XLSX, CSV, or tab-delimited text report")


def suggest(fields, headers, options):
    normalized = [normalized_header(header) for header in headers]
    result = {}
    used = set()
    for key in fields:
        if key in options.mapping:
            result[key] = options.mapping[key]
            continue
        aliases = [normalized_header(alias) for alias in FIELDS[key].aliases]
        candidates = []
        for index, title in enumerate(normalized):
            window = WINDOW.search(title) if key in {"ad_sales", "ad_orders"} else None
            if window and options.attribution_days != int(window[1]):
                continue
            match = re.sub(r"\s+", " ", WINDOW.sub("", title)).strip() if window else title
            if match in aliases and (index not in used or key == "campaign_name"):
                candidates.append((0 if window else 1, aliases.index(match), index))
        chosen = min(candidates)[2] if candidates else None
        result[key] = chosen
        if chosen is not None:
            used.add(chosen)
    return result


def numeric(value, kind):
    text = str(value).strip()
    negative = text.startswith("(") and text.endswith(")")
    if negative:
        text = text[1:-1].strip()
    text = re.sub(r"^(?:INR|₹)\s*", "", text, flags=re.IGNORECASE)
    signed = text[:1] in ("+", "-")
    sign = -1 if negative or text.startswith("-") else 1
    if negative and signed:
        raise ValueError("Use a valid number")
    if signed:
        text = text[1:]
    if not UNSIGNED.fullmatch(text):
        raise ValueError("Use a valid number in INR or a whole count")
    try:
        amount = Decimal(text.replace(",", "")) * sign
    except InvalidOperation as exc:
        raise ValueError("Use a valid number") from exc
    if kind in {"count", "hour"}:
        if amount != amount.to_integral_value() or not 0 <= amount <= (23 if kind == "hour" else 10**15):
            raise ValueError("Use an hour from 0 to 23" if kind == "hour" else "Use a nonnegative whole count")
        return int(amount)
    if abs(amount) >= Decimal(10**14) or amount != amount.quantize(Decimal("0.0001")):
        raise ValueError("Use at most 14 integral and 4 fractional currency digits")
    if kind == "nonnegative_money" and amount < 0:
        raise ValueError("Use a nonnegative amount")
    return amount.quantize(Decimal("0.0001"))


def parse_date(value, date_format):
    if isinstance(value, datetime):
        return value.astimezone(IST).date() if value.tzinfo else value.date()
    if isinstance(value, date):
        return value
    text = str(value).strip()
    try:
        return parse_date(datetime.fromisoformat(text), date_format)
    except ValueError:
        pass
    for layout in DATE_LAYOUTS[date_format] + ("%d-%b-%Y", "%b %d, %Y", "%d %b %Y", "%B %d, %Y"):
        try:
            return datetime.strptime(text, layout).date()
        except ValueError:
            continue
    raise ValueError("Use an unambiguous date or select the matching date convention")


def parsed_value(key, value, options):
    if value is None or (isinstance(value, str) and value.strip().lower() in EMPTY):
        return None
    if isinstance(value, Formula):
        raise ValueError("Mapped XLSX cells must contain values. Paste formula results as values")
    descriptor = FIELDS[key]
    kind = descriptor.kind
    if kind == "date":
        return parse_date(value, options.date_format)
    if kind in {"money", "nonnegative_money", "count", "hour"}:
        return numeric(value, kind)
    if isinstance(value, (int, float)) and abs(value) >= 10**15:
        raise ValueError("Save long Excel identifiers as text before exporting")
    text = str(int(value) if isinstance(value, float) and value.is_integer() else value).strip()
    if not text or len(text) > descriptor.limit:
        raise ValueError(f"Use at most {descriptor.limit} characters")
    if kind == "currency" and text.upper() not in {"INR", "₹"}:
        raise ValueError("This account supports only INR")
    if kind == "marketplace" and text.lower() not in {"in", "india", "amazon.in", "a21tjruun4kgv"}:
        raise ValueError("This account supports only Amazon India")
    if kind == "channel":
        channels = {"sp": "SP", "sponsored products": "SP", "sb": "SB", "sponsored brands": "SB",
                    "sd": "SD", "sponsored display": "SD", "display": "SD"}
        if normalized_header(text) not in channels:
            raise ValueError("Choose Sponsored Products, Sponsored Brands, or Display")
        return channels[normalized_header(text)]
    if kind in {"offer_type", "price_tax"}:
        values = {"item", "landed"} if kind == "offer_type" else {"inclusive", "exclusive", "unknown"}
        if text.lower() not in values:
            raise ValueError("Choose " + ", ".join(sorted(values)))
        return text.lower()
    if kind == "asin":
        if not re.fullmatch(r"[A-Z0-9]{10}", text.upper()):
            raise ValueError("Use a 10-character ASIN")
        return text.upper()
    return text


KEYS = {
    "prices": ("sku", "asin", "offer_type", "tax_basis"),
    "search_query_performance": ("term", "asin"), "search_catalog_performance": ("asin",),
    "keyword_recommendations": ("recommended_term", "asin"), "research_catalog": ("asin",),
    "campaigns": (), "hourly_campaigns": ("hour",),
    "search_terms": ("group", "term", "keyword", "match", "target"),
    "targeting": ("group", "keyword", "match", "target"),
    "advertised_products": ("group", "sku", "asin", "ad"), "placements": ("placement",),
    "budgets": (), "bulk": ("entity", "record_id", "group", "sku", "asin", "ad", "keyword", "match", "target", "placement"),
    "sales": ("sku", "asin"), "inventory": ("sku", "location"),
    "transactions": ("settlement", "transaction", "order", "line", "sku", "transaction_type", "amount_type", "component"),
    "orders": ("order", "line", "sku"), "brand_queries": ("term", "asin"), "product_costs": ("sku", "component"),
}


def record_key(spec, values):
    grain = list(KEYS[spec.family])
    if spec.family != "orders":
        grain += ["day", "end_day"]
    if "ad_type" in spec.fields:
        grain += ["profile", "ad_type", "campaign"]
    if spec.measures == ("spend", "ad_sales", "impressions", "clicks", "ad_orders"):
        grain += ["attribution_days", "attribution_basis"]
    if spec.family == "transactions" and values.get("transaction") is None:
        grain.append("amount")
    payload = [json_value(values.get(key)) for key in grain]
    return hashlib.sha256(json.dumps(payload, ensure_ascii=False, separators=(",", ":")).encode()).hexdigest()


def validate_row(spec: ReportSpec, values, options, headers, mapping, row_no):
    issues = []
    if "day" in spec.fields:
        row_date = values.get("day")
        values["day"] = row_date or options.fixed_start
        if "end_day" in spec.fields and values["day"]:
            values["end_day"] = values.get("end_day") or (options.fixed_end if row_date is None else None) or values["day"]
            if values["end_day"] < values["day"]:
                issues.append(Issue(row_no, "end_day", "End date precedes the start date"))
        if spec.family == "hourly_campaigns" and values.get("end_day") != values.get("day"):
            issues.append(Issue(row_no, "end_day", "An hourly row must describe a single day"))
    values["currency"] = CURRENCY
    if "ad_type" in spec.fields:
        channel = values.get("ad_type")
        if spec.channel and channel and channel != spec.channel:
            issues.append(Issue(row_no, "ad_type", "This row does not match the selected report's ad channel"))
        values["ad_type"] = spec.channel or channel or options.ad_type
        if not values["ad_type"]:
            issues.append(Issue(row_no, "ad_type", "Map the ad channel or select a file-wide channel"))
        values["profile"] = values.get("profile") or options.profile or "local-unassigned"
    if spec.measures == ("spend", "ad_sales", "impressions", "clicks", "ad_orders"):
        values["attribution_days"] = options.attribution_days
        values["attribution_basis"] = options.attribution_basis
        for key in ("ad_sales", "ad_orders"):
            if values.get(key) is None:
                continue
            if options.attribution_days is None or options.attribution_basis == "unspecified":
                issues.append(Issue(row_no, key, "Declare the report's attribution window and basis"))
                continue
            header = normalized_header(headers[mapping[key]])
            match = WINDOW.search(header)
            if match and int(match[1]) != options.attribution_days:
                issues.append(Issue(row_no, key, "Mapped column conflicts with the selected attribution window"))
        if values.get("impressions") is not None and values.get("clicks") is not None and values["clicks"] > values["impressions"]:
            issues.append(Issue(row_no, "clicks", "Clicks cannot exceed impressions"))
    if values.get("match"):
        values["match"] = values["match"].lower()
    for alternatives in spec.required:
        if all(values.get(key) is None for key in alternatives):
            names = " or ".join(FIELDS[key].label for key in alternatives)
            issues.append(Issue(row_no, alternatives[0], f"Required: {names}"))
    if spec.measures and all(values.get(key) is None for key in spec.measures):
        issues.append(Issue(row_no, None, "Map at least one reported metric with a value"))
    if spec.family == "inventory":
        values["location"] = values.get("location") or "Unspecified"
    if spec.family == "prices":
        if values.get("sku") and values.get("asin"):
            issues.append(Issue(row_no, "sku", "Use seller SKU for an own offer or ASIN for a competitor offer."))
        amount = values.get("offer_price")
        if amount is not None and (amount <= 0 or amount.quantize(Decimal(".01")) != amount):
            issues.append(Issue(row_no, "offer_price", "Use a positive observed price with at most two decimal places."))
    if spec.family == "bulk":
        values["entity"] = normalized_header(values.get("entity") or "")
        if not values["entity"]:
            issues.append(Issue(row_no, "entity", "Select a recognizable bulk entity"))
        negative = values["entity"].startswith("negative") or values["entity"].startswith("campaign negative")
        if negative:
            required = "target" if "target" in values["entity"] else "keyword"
            if not values.get(required) or not values.get("campaign"):
                issues.append(Issue(row_no, required, "Negative rows require a campaign and the negative expression"))
    return issues


def analyze(filename, content, options):
    spec = REPORTS[options.kind]
    raw = read_report(filename, content, options)
    mapping = suggest(spec.fields, raw.headers, options)
    issues = []
    total = 0

    def add(errors):
        nonlocal total
        total += len(errors)
        issues.extend(errors[:max(0, MAX_ISSUES - len(issues))])

    if not raw.rows:
        add([Issue(None, None, "The report contains no data rows")])
    invalid_indices = [key for key, index in mapping.items() if index is not None and index >= len(raw.headers)]
    if invalid_indices:
        add([Issue(None, key, "Mapped column is outside the selected worksheet") for key in invalid_indices])
        return ParsedReport(raw, mapping, [], issues, total)
    assigned = {}
    for key, index in mapping.items():
        if index is not None:
            assigned.setdefault(index, []).append(key)
    repeated = [index for index, keys in assigned.items() if len(keys) > 1 and set(keys) != {"campaign", "campaign_name"}]
    if repeated:
        add([Issue(None, None, f"Source column {index + 1} maps to more than one field") for index in repeated])
        return ParsedReport(raw, mapping, [], issues, total)
    seen = set()
    rows = []
    for row_no, cells in raw.rows:
        values, errors = {}, []
        for key, index in mapping.items():
            try:
                values[key] = parsed_value(key, cells[index], options) if index is not None and index < len(cells) else None
            except ValueError as exc:
                errors.append(Issue(row_no, key, str(exc)))
        if not errors:
            errors = validate_row(spec, values, options, raw.headers, mapping, row_no)
        if errors:
            add(errors)
            continue
        key = record_key(spec, values)
        if key in seen:
            add([Issue(row_no, None, "Duplicate or indistinguishable records in this file. Map a more specific identifier when available")])
        else:
            rows.append(ParsedRow(row_no, [json_value(cell) for cell in cells], values, key))
            seen.add(key)
    return ParsedReport(raw, mapping, rows, issues, total)
