"""Écriture d'un fichier Excel simple, sans dépendance."""
import io
import re
import zipfile
from xml.sax.saxutils import escape

NS = 'xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main"'
REL = "http://schemas.openxmlformats.org/officeDocument/2006/relationships"
HEAD = '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'


def _col(n):
    s = ""
    while n:
        n, r = divmod(n - 1, 26)
        s = chr(65 + r) + s
    return s


def _sheet(rows):
    widths = [min(60, max(len(str(r[i])) for r in rows if i < len(r)) + 3) for i in range(len(rows[0]))]
    out = [HEAD, f'<worksheet {NS}><sheetViews><sheetView workbookViewId="0"><pane ySplit="1" '
           'topLeftCell="A2" activePane="bottomLeft" state="frozen"/></sheetView></sheetViews><cols>']
    out += [f'<col min="{i}" max="{i}" width="{w}" customWidth="1"/>' for i, w in enumerate(widths, 1)]
    out.append("</cols><sheetData>")
    for y, row in enumerate(rows, 1):
        out.append(f'<row r="{y}">')
        for x, v in enumerate(row, 1):
            v = escape(re.sub(r"[^\t\n\r\x20-\ud7ff\ue000-\ufffd]", "", str(v)))
            out.append(f'<c r="{_col(x)}{y}" t="inlineStr"{" s=\"1\"" if y == 1 else ""}>'
                       f'<is><t xml:space="preserve">{v}</t></is></c>')
        out.append("</row>")
    out.append(f'</sheetData><autoFilter ref="A1:{_col(len(rows[0]))}{len(rows)}"/></worksheet>')
    return "".join(out)


def workbook(sheets):
    """sheets : [(nom, [[entêtes], [ligne], ...])] -> octets .xlsx"""
    buf, n = io.BytesIO(), range(1, len(sheets) + 1)
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as z:
        z.writestr("[Content_Types].xml", HEAD + '<Types xmlns="http://schemas.openxmlformats.org/package/'
                   '2006/content-types"><Default Extension="rels" ContentType="application/vnd.openxmlformats-'
                   'package.relationships+xml"/><Default Extension="xml" ContentType="application/xml"/>'
                   '<Override PartName="/xl/workbook.xml" ContentType="application/vnd.openxmlformats-'
                   'officedocument.spreadsheetml.sheet.main+xml"/><Override PartName="/xl/styles.xml" '
                   'ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.styles+xml"/>'
                   + "".join(f'<Override PartName="/xl/worksheets/sheet{i}.xml" ContentType="application/vnd.'
                             'openxmlformats-officedocument.spreadsheetml.worksheet+xml"/>' for i in n) + "</Types>")
        rels = 'xmlns="http://schemas.openxmlformats.org/package/2006/relationships"'
        z.writestr("_rels/.rels", f'{HEAD}<Relationships {rels}><Relationship Id="rId1" '
                   f'Type="{REL}/officeDocument" Target="xl/workbook.xml"/></Relationships>')
        z.writestr("xl/workbook.xml", f'{HEAD}<workbook {NS} xmlns:r="{REL}"><sheets>' + "".join(
            f'<sheet name="{escape(s[0])}" sheetId="{i}" r:id="rId{i}"/>' for i, s in zip(n, sheets))
            + "</sheets></workbook>")
        z.writestr("xl/_rels/workbook.xml.rels", f"{HEAD}<Relationships {rels}>" + "".join(
            f'<Relationship Id="rId{i}" Type="{REL}/worksheet" Target="worksheets/sheet{i}.xml"/>' for i in n)
            + f'<Relationship Id="rId{len(sheets) + 1}" Type="{REL}/styles" Target="styles.xml"/></Relationships>')
        z.writestr("xl/styles.xml", f'{HEAD}<styleSheet {NS}><fonts count="2"><font><sz val="11"/><name '
                   'val="Calibri"/></font><font><b/><sz val="11"/><name val="Calibri"/></font></fonts>'
                   '<fills count="2"><fill><patternFill patternType="none"/></fill><fill><patternFill '
                   'patternType="gray125"/></fill></fills><borders count="1"><border/></borders>'
                   '<cellStyleXfs count="1"><xf/></cellStyleXfs><cellXfs count="2"><xf xfId="0"/>'
                   '<xf xfId="0" fontId="1" applyFont="1"/></cellXfs></styleSheet>')
        for i, (_, rows) in zip(n, sheets):
            z.writestr(f"xl/worksheets/sheet{i}.xml", _sheet(rows))
    return buf.getvalue()
