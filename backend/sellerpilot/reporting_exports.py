"""Local report exports with explicit missing values and formula-safe sheets."""
import csv
from decimal import Decimal, InvalidOperation
from io import BytesIO, StringIO
from xml.sax.saxutils import escape

from fastapi import Response
from openpyxl import Workbook
from openpyxl.cell import WriteOnlyCell
from reportlab.graphics.shapes import Drawing, Line, PolyLine, Rect, String
from reportlab.lib import colors
from reportlab.lib.pagesizes import A4, landscape
from reportlab.lib.styles import ParagraphStyle, getSampleStyleSheet
from reportlab.platypus import KeepTogether, LongTable, Paragraph, SimpleDocTemplate, Spacer, TableStyle

from sellerpilot.domain.reporting import METRIC_LABELS
from sellerpilot.profit_api import csv_value

INK = colors.HexColor("#19243d")
MUTED = colors.HexColor("#485978")
INDIGO = colors.HexColor("#5b49cb")


def values(table, row):
    result = [row["label"]]
    for key in table.metrics:
        raw = row[key]
        if raw is not None:
            try:
                raw = Decimal(str(raw))
            except (ValueError, InvalidOperation):
                pass
        result.append(raw)
    return result


def sections(report):
    for kind, tables in (("Current", report.tables), ("Comparison", report.comparison)):
        for table in tables:
            heads = [table.dimension, *(METRIC_LABELS[m] for m in table.metrics)]
            yield kind, table, heads, [values(table, row) for row in table.rows]


def csv_report(report):
    output = StringIO(newline="")
    writer = csv.writer(output)
    writer.writerow(["Report", csv_value(report.title), "Dataset", report.mode.value, "Currency", "INR", "Timezone", "IST"])
    for kind, table, heads, rows in sections(report):
        writer.writerow([])
        writer.writerow([kind, table.title, table.start, table.end, table.source, table.caveat])
        writer.writerow(heads)
        writer.writerows([csv_value(item) for item in row] for row in rows)
    return output.getvalue().encode("utf-8-sig")


def xlsx_report(report):
    book = Workbook(write_only=True)
    for index, (kind, table, heads, rows) in enumerate(sections(report), 1):
        sheet = book.create_sheet(f"{index:02} {kind}")
        sheet.freeze_panes = "B5"
        sheet.column_dimensions["A"].width = 32

        def append(row):
            cells = []
            for value in row:
                if isinstance(value, Decimal) and len(value.as_tuple().digits) > 15:
                    value = str(value)
                cell = WriteOnlyCell(sheet, value=value)
                if isinstance(value, str):
                    cell.data_type = "s"
                cells.append(cell)
            sheet.append(cells)

        append([report.title, report.mode.value, "INR", "IST"])
        append([table.title, kind, table.start, table.end])
        append([table.source, table.caveat])
        append(heads)
        for row in rows:
            append(row)
    buffer = BytesIO()
    book.save(buffer)
    return buffer.getvalue()


def graphic(table, rows):
    if table.chart == "table" or not rows:
        return None
    charted = [(index, float(row[1])) for index, row in enumerate(rows[:60]) if isinstance(row[1], Decimal)]
    if not charted:
        return None
    width, height = 480, 92
    canvas = Drawing(width, height)
    low = min(0, min(mark for _, mark in charted))
    high = max(0, max(mark for _, mark in charted))
    scale = high - low or 1
    def y(value):
        return 16 + (value - low) * 53 / scale
    step = (width - 12) / min(60, len(rows))
    canvas.add(Line(0, y(0), width, y(0), strokeColor=colors.HexColor("#c6cfdf")))
    if table.chart == "line":
        segment = []
        points = dict(charted)
        for index in range(min(60, len(rows)) + 1):
            if index not in points:
                if len(segment) >= 4:
                    canvas.add(PolyLine(segment, strokeColor=INDIGO, strokeWidth=2))
                elif segment:
                    canvas.add(Rect(segment[0] - 2, segment[1] - 2, 4, 4, fillColor=INDIGO, strokeColor=None))
                segment = []
            else:
                segment += [6 + step * (index + .5), y(points[index])]
    else:
        for index, mark in charted:
            canvas.add(Rect(6 + step * index, min(y(mark), y(0)), max(2, step * .72),
                            abs(y(mark) - y(0)) or .8, fillColor=INDIGO, strokeColor=None))
    caption = METRIC_LABELS[table.metrics[0]] + (" (first 60 rows)" if len(rows) > 60 else "")
    canvas.add(String(0, 77, caption, fontName="Helvetica-Bold", fontSize=9, fillColor=INK))
    canvas.add(String(0, 3, str(rows[0][0])[:48], fontSize=7, fillColor=MUTED))
    if len(charted) > 1:
        canvas.add(String(width, 3, str(rows[min(59, len(rows) - 1)][0])[:48], textAnchor="end", fontSize=7, fillColor=MUTED))
    return canvas


def pdf_report(report):
    buffer = BytesIO()
    doc = SimpleDocTemplate(buffer, pagesize=landscape(A4), leftMargin=40, rightMargin=40,
                            topMargin=35, bottomMargin=40, title=report.title)
    styles = getSampleStyleSheet()
    normal = ParagraphStyle("Report body", parent=styles["BodyText"], textColor=INK, fontSize=9, leading=13)
    small = ParagraphStyle("Report detail", parent=normal, fontSize=8, leading=11, textColor=MUTED)
    head = ParagraphStyle("Column header", parent=small, fontName="Helvetica-Bold", textColor=colors.white)
    story = [Paragraph(escape(report.title.replace("₹", "INR ")), styles["Title"]),
             Paragraph("Amazon India  |  " + report.mode.value.title() + " workspace  |  INR  |  Asia/Kolkata", small)]
    for kind, table, heads, rows in sections(report):
        block = [Spacer(1, 11), Paragraph(escape(kind + " - " + table.title), styles["Heading2"]),
                 Paragraph(escape(f"{table.start} to {table.end} IST | {table.source}"), small)]
        if table.caveat:
            block.append(Paragraph(escape(table.caveat.replace("₹", "INR ")), small))
        plot = graphic(table, rows)
        if plot:
            block.extend([Spacer(1, 6), plot])
        if rows:
            header = [Paragraph(escape(label.replace("×", "x")), head) for label in heads]
            cell_rows = [[Paragraph(escape(str(v).replace("₹", "INR ")) if v is not None else "Unavailable", normal)
                          for v in row] for row in rows]
            weights = [doc.width * .32] + [doc.width * .68 / len(table.metrics)] * len(table.metrics)
            grid = LongTable([header, *cell_rows], colWidths=weights, repeatRows=1, hAlign="LEFT")
            grid.setStyle(TableStyle([("BACKGROUND", (0, 0), (-1, 0), INK), ("VALIGN", (0, 0), (-1, -1), "TOP"),
                ("ROWBACKGROUNDS", (0, 1), (-1, -1), [colors.white, colors.HexColor("#f2f5fa")]),
                ("LINEBELOW", (0, 0), (-1, 0), .3, INDIGO)]))
            block.extend([Spacer(1, 7), grid])
        if len(rows) <= 8:
            story.append(KeepTogether(block))
        else:
            story.extend(block)

    def footer(canvas, document):
        canvas.setFillColor(MUTED)
        canvas.setFont("Helvetica", 8)
        canvas.drawString(document.leftMargin, 22, "SellerPilot AI  |  Local report")
        canvas.drawRightString(document.pagesize[0] - document.rightMargin, 22, f"Page {document.page}")

    doc.build(story, onFirstPage=footer, onLaterPages=footer)
    return buffer.getvalue()


def export(report, form):
    formatter, mime = {
        "csv": (csv_report, "text/csv; charset=utf-8"),
        "xlsx": (xlsx_report, "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"),
        "pdf": (pdf_report, "application/pdf"),
    }[form]
    return Response(formatter(report), media_type=mime,
                    headers={"Content-Disposition": f'attachment; filename="sellerpilot-report.{form}"', "Cache-Control": "no-store"})
