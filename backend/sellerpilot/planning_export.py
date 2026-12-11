"""Build review ledgers and clean Sponsored Products workbooks from approved rows."""
import csv
import io
import re
import zipfile
from decimal import Decimal

from openpyxl import Workbook, load_workbook
from openpyxl.utils.exceptions import InvalidFileException


MAX_TEMPLATE = 4 * 1024 * 1024


def safe_csv(value):
    if isinstance(value, str) and value.lstrip().startswith(("=", "+", "-", "@")):
        return "'" + value
    return value


def review_csv(records):
    output = io.StringIO(newline="")
    writer = csv.writer(output)
    writer.writerow(["Proposal", "Action", "Campaign", "Ad Group", "Keyword", "Match Type", "Bid INR", "Reason"])
    for identifier, proposal in records:
        writer.writerow([safe_csv(value) for value in (identifier, proposal["action"],
            proposal.get("destination_campaign_key", proposal["campaign_key"]),
            proposal.get("destination_group_key", proposal["group_key"]),
            proposal["keyword"], proposal["match_type"], Decimal(proposal["bid_paise"]) / 100
            if proposal.get("bid_paise") is not None else "", proposal["reason"])])
    return output.getvalue().encode("utf-8-sig")


def operation(proposal):
    harvest = proposal["action"] == "harvest"
    campaign = proposal["destination_campaign_key"] if harvest else proposal["campaign_key"]
    group = proposal["destination_group_key"] if harvest else proposal["group_key"]
    if not all(re.fullmatch(r"[0-9]{1,24}", str(value)) for value in (campaign, group)):
        raise ValueError("Use report mappings with Amazon campaign and ad group IDs to export uploadable rows")
    return {"product": "Sponsored Products", "entity": "Keyword" if harvest else "Negative Keyword",
            "operation": "Create", "campaign id": str(campaign), "ad group id": str(group),
            "state": "enabled", "keyword text": proposal["keyword"], "match type": proposal["match_type"],
            "bid": Decimal(proposal["bid_paise"]) / 100 if harvest else None}


def render_sp_workbook(template, rows, *, required=(), verify_target_examples=False):
    try:
        with zipfile.ZipFile(io.BytesIO(template)) as archive:
            files = archive.infolist()
            if len(files) > 500 or sum(file.file_size for file in files) > MAX_TEMPLATE * 8:
                raise ValueError("The workbook exceeds the template expansion limit")
        incoming = load_workbook(io.BytesIO(template), read_only=True, keep_links=False)
        try:
            sheet = next((sheet for sheet in incoming if sheet.title.casefold() == "sponsored products campaigns"), None)
            if sheet is None:
                raise ValueError("Select the official template with a Sponsored Products Campaigns sheet")
            if sheet.max_column is None or sheet.max_column > 150:
                raise ValueError("The template has an invalid header width")
            headers = list(next(sheet.iter_rows(min_row=1, max_row=1, values_only=True), ()))
            name = sheet.title
            if verify_target_examples:
                expression_types = {str(row["product targeting expression"]).split("=", 1)[0].casefold()
                                    for row in rows if row.get("product targeting expression")}
                keys = [str(value or "").strip().casefold() for value in headers]
                if expression_types and "product targeting expression" in keys:
                    column = keys.index("product targeting expression") + 1
                    for (value,) in sheet.iter_rows(min_row=2, min_col=column, max_col=column,
                                                   max_row=min(sheet.max_row or 1, 5000), values_only=True):
                        example = re.fullmatch(r'(asin(?:-category)?)="([A-Z0-9]+)"', str(value or "").strip(), re.I)
                        if example:
                            expression_types.discard(example[1].casefold())
                        if not expression_types:
                            break
                    if expression_types:
                        raise ValueError("Use an account bulksheet containing an example of each proposed product targeting expression type")
        finally:
            incoming.close()
    except (InvalidFileException, zipfile.BadZipFile, KeyError, OSError, SyntaxError, TypeError) as error:
        raise ValueError("Could not read the supplied XLSX template") from error
    keys = [str(value or "").strip().casefold() for value in headers]
    required = {"product", "entity", "operation", "campaign id", *required, *(key for row in rows for key in row)}
    nonempty = [key for key in keys if key]
    if not required <= set(keys) or len(set(nonempty)) != len(nonempty):
        raise ValueError("The Sponsored Products template headers are incomplete or ambiguous")
    output = Workbook()
    sheet = output.active
    sheet.title = name
    sheet.append(headers)
    for cell in sheet[1]:
        if isinstance(cell.value, str):
            cell.data_type = "s"
    money_columns = {"bid", "daily budget", "ad group default bid"}
    for row in rows:
        sheet.append([row.get(key) for key in keys])
        for key, cell in zip(keys, sheet[sheet.max_row]):
            if key in money_columns and isinstance(cell.value, int):
                cell.value = Decimal(cell.value) / 100
            if isinstance(cell.value, str):
                cell.data_type = "s"  # Preserve identifiers and disallow formula evaluation.
    buffer = io.BytesIO()
    output.save(buffer)
    return buffer.getvalue()


def bulk_workbook(template, records):
    return render_sp_workbook(template, [operation(proposal) for _, proposal in records],
                              required={"ad group id", "state", "keyword text", "match type", "bid"})
