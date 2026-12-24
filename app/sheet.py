"""Lecture d'un tableau .xlsx ou .csv et écriture d'un .xlsx simple, sans bibliothèque à installer."""
from __future__ import annotations

import csv
import io
import re
import zipfile
import zlib
from xml.etree import ElementTree
from xml.sax.saxutils import escape, quoteattr

MAX_PART = 40 * 1024 * 1024      # une feuille une fois décompressée
MAX_ROWS, MAX_COLUMNS = 3000, 60
BROKEN = (KeyError, ValueError, IndexError, zipfile.BadZipFile, zlib.error, ElementTree.ParseError, EOFError, RuntimeError, NotImplementedError)


def read(name: str, raw: bytes) -> list[tuple]:
    """[(nom de la feuille, lignes de textes)]. ValueError avec une explication si le fichier ne convient pas."""
    if raw[:4] == b"PK\x03\x04":
        try:
            with zipfile.ZipFile(io.BytesIO(raw)) as archive:
                if "xl/workbook.xml" not in {n.lower() for n in archive.namelist()}:
                    raise ValueError("Ce n'est pas un classeur Excel. Enregistrez-le au format .xlsx.")
                return Workbook(archive).sheets()
        except BROKEN as error:
            if type(error) is ValueError and str(error).endswith("."):
                raise
            raise ValueError("Ce classeur Excel est illisible. Ouvrez-le dans Excel et enregistrez-le à nouveau au format .xlsx.")
    if raw[:4] == b"\xd0\xcf\x11\xe0":
        raise ValueError("Ce fichier est un ancien .xls ou il est protégé par un mot de passe. Enregistrez-le au format .xlsx, sans mot de passe.")
    if not re.search(r"\.(csv|txt|tsv)$", name, re.I) or not raw.strip():
        raise ValueError("Choisissez un fichier .xlsx ou .csv.")
    return [("", text_rows(raw))]


def text_rows(raw: bytes) -> list[list[str]]:
    if raw[:2] in (b"\xff\xfe", b"\xfe\xff"):
        text = raw.decode("utf-16", "replace")
    else:
        try:
            text = raw.decode("utf-8-sig")
        except UnicodeDecodeError:      # Excel en français, sans l'option UTF-8
            text = raw.decode("cp1252", "replace")
    text = text.replace("\0", "")
    head = text.splitlines()[:15]
    split = max(";\t,|", key=lambda c: sum(line.count(c) for line in head))
    try:
        return trim(csv.reader(io.StringIO(text, newline=""), delimiter=split))
    except csv.Error:
        raise ValueError("Ce fichier .csv est illisible. Enregistrez-le au format .xlsx.")


def trim(rows) -> list[list[str]]:
    """Sans les colonnes et les lignes vides de la fin."""
    out, last = [], 0
    for n, row in enumerate(rows):
        if n >= MAX_ROWS + 20:
            if last == n:
                raise ValueError(f"Ce tableau dépasse {MAX_ROWS} lignes. Coupez-le en plusieurs fichiers.")
            break
        row = [str(v).strip()[:300] for v in row[:MAX_COLUMNS]]
        out.append(row)
        last = n + 1 if any(row) else last
    width = max((i + 1 for row in out[:last] for i, v in enumerate(row) if v), default=0)
    return [(row + [""] * width)[:width] for row in out[:last]]


def local(node) -> str:
    return node.tag.rsplit("}", 1)[-1]


class Workbook:
    def __init__(self, archive):
        self.archive = archive
        self.names = {n.lower(): n for n in archive.namelist()}
        self.shared = [self.text(si) for si in self.tree("xl/sharedStrings.xml")] if "xl/sharedstrings.xml" in self.names else []
        self.percent = self._percent() if "xl/styles.xml" in self.names else set()

    def tree(self, path):
        info = self.archive.getinfo(self.names[path.lower()])
        if info.file_size > MAX_PART:
            raise ValueError("Ce classeur est trop grand.")
        raw = self.archive.read(info)
        if b"<!DOCTYPE" in raw[:2000] or b"<!ENTITY" in raw[:2000]:
            raise ValueError("Ce classeur est illisible.")
        return ElementTree.fromstring(raw)

    def text(self, node) -> str:
        """Texte d'une cellule, morceaux mis en forme compris, sans les indications de prononciation."""
        return "".join(c.text or "" if local(c) == "t" else "" if local(c) == "rPh" else self.text(c) for c in node)

    def _percent(self) -> set[int]:
        """Numéros des styles en pourcentage : la cellule 80 % contient 0,8."""
        styles = self.tree("xl/styles.xml")
        own = {f.get("numFmtId") for f in styles.iter() if local(f) == "numFmt" and "%" in (f.get("formatCode") or "")} | {"9", "10"}
        cells = next((n for n in styles if local(n) == "cellXfs"), ())
        return {i for i, xf in enumerate(cells) if xf.get("numFmtId") in own}

    def sheets(self) -> list[tuple]:
        targets = {r.get("Id"): r.get("Target") for r in self.tree("xl/_rels/workbook.xml.rels")}
        found = []
        for sheet in self.tree("xl/workbook.xml").iter():
            if local(sheet) == "sheet" and sheet.get("state") in (None, "visible"):
                target = targets[next(v for k, v in sheet.attrib.items() if k.endswith("}id"))]
                path = target.lstrip("/") if target.startswith("/") else "xl/" + target
                if path.lower() in self.names and "worksheets" in path.lower():
                    found.append((sheet.get("name") or "", trim(self.rows(self.tree(path)))))
        return found

    def rows(self, sheet):
        expected = 1
        for row in sheet.iter():
            if local(row) != "row":
                continue
            number = int(row.get("r") or expected)
            for _ in range(min(number - expected, MAX_ROWS + 21)):      # lignes vides, absentes du fichier
                yield []
            expected, cells = number + 1, []
            for cell in row:
                if local(cell) != "c":
                    continue
                letters = re.match(r"[A-Z]+", cell.get("r") or "")
                at = column(letters[0]) if letters else len(cells)
                if at < MAX_COLUMNS:
                    cells += [""] * (at + 1 - len(cells))
                    cells[at] = self.value(cell)
            yield cells

    def value(self, cell) -> str:
        kind = cell.get("t")
        if kind == "inlineStr":
            return self.text(next((c for c in cell if local(c) == "is"), ()))
        raw = next((c.text or "" for c in cell if local(c) == "v"), "")
        if kind == "s":
            return self.shared[int(raw)]
        if kind == "b":
            return "oui" if raw == "1" else "non"
        if kind == "e":
            return ""
        if kind == "str" or not raw:
            return raw
        number = float(raw)
        if int(cell.get("s") or 0) in self.percent:
            return f"{number * 100:.10g} %"
        return f"{number:.12g}"


def column(letters: str) -> int:
    n = 0
    for c in letters:
        n = n * 26 + ord(c) - 64
    return n - 1


def letter(at: int) -> str:
    return (letter(at // 26 - 1) if at >= 26 else "") + chr(65 + at % 26)


NS = 'xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main"'
REL = "http://schemas.openxmlformats.org/officeDocument/2006/relationships"
HEAD = '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'


def write(sheets: list[dict]) -> bytes:
    """[{name, rows, widths, lists: {colonne: choix}}] ; la première ligne est un titre en gras, figé."""
    def cell(v, at, line, bold):
        ref = f'r="{letter(at)}{line}"' + (' s="1"' if bold else "")
        if isinstance(v, (int, float)):
            return f"<c {ref}><v>{v}</v></c>"
        return f'<c {ref} t="inlineStr"><is><t xml:space="preserve">{escape(v)}</t></is></c>' if v else ""

    def page(s):
        cols = "".join(f'<col min="{i + 1}" max="{i + 1}" width="{w}" customWidth="1"/>' for i, w in enumerate(s["widths"]))
        rows = "".join(f'<row r="{n}">{"".join(cell(v, i, n, n == 1) for i, v in enumerate(row))}</row>' for n, row in enumerate(s["rows"], 1))
        lists = "".join(f'<dataValidation type="list" allowBlank="1" showErrorMessage="0" sqref="{letter(c)}2:{letter(c)}{MAX_ROWS}"><formula1>'
                        f'{escape(chr(34) + ",".join(v) + chr(34))}</formula1></dataValidation>' for c, v in s.get("lists", {}).items())
        return (f'{HEAD}<worksheet {NS}><sheetViews><sheetView workbookViewId="0"><pane ySplit="1" topLeftCell="A2" activePane="bottomLeft" state="frozen"/>'
                f'</sheetView></sheetViews><cols>{cols}</cols><sheetData>{rows}</sheetData>'
                + (f'<dataValidations count="{len(s["lists"])}">{lists}</dataValidations>' if lists else "") + "</worksheet>")
    parts = {
        "[Content_Types].xml": f'{HEAD}<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">'
        '<Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/><Default Extension="xml" ContentType="application/xml"/>'
        '<Override PartName="/xl/workbook.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet.main+xml"/>'
        '<Override PartName="/xl/styles.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.styles+xml"/>'
        + "".join(f'<Override PartName="/xl/worksheets/sheet{i}.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.worksheet+xml"/>'
                  for i in range(1, len(sheets) + 1)) + "</Types>",
        "_rels/.rels": f'{HEAD}<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships"><Relationship Id="rId1" Type="{REL}/officeDocument" Target="xl/workbook.xml"/></Relationships>',
        "xl/workbook.xml": f'{HEAD}<workbook {NS} xmlns:r="{REL}"><sheets>'
        + "".join(f'<sheet name={quoteattr(s["name"])} sheetId="{i}" r:id="rId{i}"/>' for i, s in enumerate(sheets, 1)) + "</sheets></workbook>",
        "xl/_rels/workbook.xml.rels": f'{HEAD}<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
        + "".join(f'<Relationship Id="rId{i}" Type="{REL}/worksheet" Target="worksheets/sheet{i}.xml"/>' for i in range(1, len(sheets) + 1))
        + f'<Relationship Id="rId{len(sheets) + 1}" Type="{REL}/styles" Target="styles.xml"/></Relationships>',
        "xl/styles.xml": f'{HEAD}<styleSheet {NS}><fonts count="2"><font><sz val="11"/><name val="Calibri"/></font><font><b/><sz val="11"/><name val="Calibri"/></font></fonts>'
        '<fills count="2"><fill><patternFill patternType="none"/></fill><fill><patternFill patternType="gray125"/></fill></fills><borders count="1"><border/></borders>'
        '<cellStyleXfs count="1"><xf numFmtId="0" fontId="0" fillId="0" borderId="0"/></cellStyleXfs>'
        '<cellXfs count="2"><xf numFmtId="0" fontId="0" fillId="0" borderId="0" xfId="0"/><xf numFmtId="0" fontId="1" fillId="0" borderId="0" xfId="0" applyFont="1"/></cellXfs><cellStyles count="1"><cellStyle name="Normal" xfId="0" builtinId="0"/></cellStyles></styleSheet>',
        **{f"xl/worksheets/sheet{i}.xml": page(s) for i, s in enumerate(sheets, 1)},
    }
    out = io.BytesIO()
    with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as archive:
        for name, text in parts.items():
            archive.writestr(name, text)
    return out.getvalue()
