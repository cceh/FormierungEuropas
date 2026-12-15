from pathlib import Path
import xml.etree.ElementTree as ET
from fpdf import FPDF


############################################################
############################################################
####### Globals
############################################################
############################################################

basis_ordner = Path(__file__).parent
eingabe_ordner = basis_ordner / "input"
ausgabe_ordner = basis_ordner / "output"
ausgabe_ordner.mkdir(exist_ok=True)

TEI_NS = "{http://www.tei-c.org/ns/1.0}"


############################################################
############################################################
####### Helper Functions
############################################################
############################################################

def element_text(element: ET.Element) -> str:
    """Liefert den normalisierten Textinhalt des angegebennen XML-Elements."""

    return " ".join(" ".join(element.itertext()).split())


def descendants(element: ET.Element, tag: str) -> list[ET.Element]:
    """Sucht alle Nachfahren mit dem angegebenen TEI-Tag."""

    return element.findall(f".//{TEI_NS}{tag}")


def contains_list(node: ET.Element) -> bool:
    """Prüft, ob das angegebene Element eine Liste ist."""

    return any(
        item.tag in (f"{TEI_NS}list", f"{TEI_NS}listBibl")
        for item in node.iter()
    )


def format_list_items(items: list[ET.Element], bullet_lists: bool = False) -> list[str]:
    """Gibt den Inhalt der Elemente einer Liste zurück. Im Falle des Abstracts als Stichpunkte formatiert."""

    values = [element_text(item) for item in items if element_text(item)]
    if bullet_lists and len(values) > 1:
        return [f"• {value}" for value in values]
    return values


def sections_text_formatting(node: ET.Element, bullet_lists: bool = False) -> list[str]:
    """Schaut, ob der XML Abschnitt eine Liste (oder bibl Liste) enthält und gibt den Textinhalt entsprechend formatiert zurück."""

    if node.tag == f"{TEI_NS}list":
        return format_list_items(
            node.findall(f"./{TEI_NS}item"), bullet_lists=bullet_lists
        )
    if node.tag == f"{TEI_NS}listBibl":
        return format_list_items(
            node.findall(f"./{TEI_NS}bibl"), bullet_lists=bullet_lists
        )

    if not contains_list(node):
        value = element_text(node)
        return [value] if value else []

    parts = []
    plain_text = node.text or ""

    def flush_plain_text() -> None:
        """Fügt den bisher gesammelten normalen Text als Abschnitt hinzu."""

        value = " ".join(plain_text.split())
        if value:
            parts.append(value)

    for child in node:
        if child.tag == f"{TEI_NS}head":
            continue
        if contains_list(child):
            flush_plain_text()
            parts.extend(sections_text_formatting(child, bullet_lists=bullet_lists))
            plain_text = child.tail or ""
        else:
            plain_text += element_text(child) + (child.tail or "")

    flush_plain_text()
    return parts


def sections_text(section: ET.Element, bullet_lists: bool = False) -> str:
    """Gibt den Text eines XML Abschnitts zurück"""
    
    parts = []
    for child in section:
        if child.tag != f"{TEI_NS}head":
            parts.extend(sections_text_formatting(child, bullet_lists=bullet_lists))
    separator = "\n" if bullet_lists else "\n\n"
    return separator.join(parts)


def sections(
    body: ET.Element, section_type: str, default_label: str
) -> list[tuple[str, str]]:
    """Liest Inhalt und Überschrift pganzer XML Abschnitte aus."""
    
    fields = []
    for section in body.findall(f".//{TEI_NS}div[@type='{section_type}']"):
        value = sections_text(section, bullet_lists=section_type == "abstract")
        if not value:
            continue
        head = section.find(f"./{TEI_NS}head")
        label = element_text(head) if head is not None else default_label
        fields.append((label, value))
    return fields


def part_fields(
    body: ET.Element, part_type: str, default_label: str
) -> list[tuple[str, str]]:
    """Liest typisierte Diplomateile samt Überschrift ihres Abschnitts aus."""

    parents = {
        child: parent
        for parent in body.iter()
        for child in parent
    }
    fields = []
    for part in descendants(body, "diploPart"):
        if part.get("type") != part_type:
            continue
        label = default_label
        parent = parents.get(part)
        while parent is not None:
            if parent.tag == f"{TEI_NS}div":
                head = parent.find(f"./{TEI_NS}head")
                if head is not None:
                    label = element_text(head)
                    break
            parent = parents.get(parent)
        value = "\n\n".join(sections_text_formatting(part))
        if value:
            fields.append((label, value))
    return fields


############################################################
############################################################
####### Functions
############################################################
############################################################

def extract_fields(root: ET.Element) -> list[tuple[str, str]]:
    """Extrahiert die auszugebenden Metadaten und Inhalte aus dem XML und gibt sie als Liste von Tupeln zurück, die dann jeweils als Tabellenreihe in der PDF sein werden."""

    header = root.find(f"./{TEI_NS}teiHeader/{TEI_NS}fileDesc")
    diplo_desc = root.find(
        f"./{TEI_NS}teiHeader/{TEI_NS}fileDesc/{TEI_NS}sourceDesc/"
        f"{TEI_NS}diploDesc"
    )
    body = root.find(f"./{TEI_NS}text/{TEI_NS}body")
    if header is None or diplo_desc is None or body is None:
        return []

    fields: list[tuple[str, str]] = []

    def add(label: str, values: list[str]) -> None:
        """Fügt ein Tupel hinzu, wenn Textinhalt vorhanden ist."""

        value = "\n\n".join(value for value in values if value)
        if value:
            fields.append((label, value))

    def add_sections(section_type: str, default_label: str) -> None:
        """Ergänzt die Tupel-Liste um den Inhalt von ganzen XML Abschnitte."""

        fields.extend(sections(body, section_type, default_label))

    title = header.find(f"./{TEI_NS}titleStmt/{TEI_NS}title")
    if title is not None:
        add("Title", [element_text(title)])

    issued = diplo_desc.find(f"./{TEI_NS}issued")
    if issued is not None:
        place = issued.find(f"./{TEI_NS}placeName")
        date = issued.find(f"./{TEI_NS}date")
        if place is not None:
            add("Place (issued)", [element_text(place)])
        if date is not None:
            add("Date (issued)", [element_text(date)])

    for role, label in (("issuer", "Issuer"), ("recipient", "Recipient")):
        add(
            label,
            [
                element_text(actor)
                for actor in descendants(diplo_desc, "legalActor")
                if actor.get("type") == role
            ],
        )

    add(
        "Object Type",
        [element_text(item) for item in descendants(diplo_desc, "objectType")],
    )
    add(
        "Echtheitskriterien",
        [
            element_text(item)
            for item in descendants(diplo_desc, "authen")
        ],
    )

    add_sections("abstract", "Abstract")
    fields.extend(part_fields(body, "incipit", "Incipit"))
    fields.extend(part_fields(body, "subscriptio", "Subscriptiones"))

    fields.extend(part_fields(body, "datatio", "Datatio"))
    add_sections("msSources", "Manuscript Sources")
    add_sections("decretals", "Decretals")
    add_sections("historiography", "Historiography")
    add_sections("editions", "Editions")
    add_sections("regesta", "Regesta")

    add(
        "Jaffe Nr",
        [
            element_text(item)
            for item in descendants(root, "bibl")
            if item.get("type") == "jaffe"
        ],
    )

    for section in body.findall(f".//{TEI_NS}div"):
        head = section.find(f"./{TEI_NS}head")
        if head is None:
            continue
        label = element_text(head)
        if label in ("Diplomatischer Kommentar", "Sachkommentar"):
            value = sections_text(section)
            if value:
                fields.append((label, value))

    add_sections("bibliography", "Bibliography")
    add_sections("note", "Note")
    return fields


def to_pdf(xml_pfad: Path, pdf_pfad: Path) -> None:
    """Extrahiert aus der XML Datei die relevanten Kategorien + INhalte und schreibt sie im Tabellenformat in eine PDF Datei."""

    # Die relevanten Kategorien aus der XML Datei werden als Tupel (label, inhalt) in der Liste fields gespeichert
    wurzel = ET.parse(xml_pfad).getroot()
    fields = extract_fields(wurzel)

    pdf = FPDF()
    pdf.set_auto_page_break(auto=True, margin=15)
    pdf.add_font("Arial", "", r"C:\Windows\Fonts\arial.ttf", uni=True)
    pdf.add_font("Arial", "B", r"C:\Windows\Fonts\arialbd.ttf", uni=True)
    pdf.add_page()

    margin = 15
    label_width = 48
    content_width = pdf.w - (2 * margin) - label_width
    line_height = 5
    padding = 2

    # Für jede Kategorie wird eine Zeile in der Tabelle erstellt
    for label, content in fields:
        pdf.set_font("Arial", "B", 10)
        label_lines = pdf.multi_cell(
            label_width - (2 * padding),
            line_height,
            label,
            split_only=True,
        )
        pdf.set_font("Arial", "", 10)
        content_lines = pdf.multi_cell(
            content_width - (2 * padding),
            line_height,
            content,
            split_only=True,
        )
        row_height = max(len(label_lines), len(content_lines)) * line_height
        row_height = max(row_height, line_height) + (2 * padding)

        if pdf.get_y() + row_height > pdf.h - pdf.b_margin:
            pdf.add_page()

        x = margin
        y = pdf.get_y()
        pdf.set_font("Arial", "B", 10)
        pdf.set_xy(x + padding, y + padding)
        pdf.multi_cell(label_width - (2 * padding), line_height, label)

        pdf.set_font("Arial", "", 10)
        pdf.set_xy(x + label_width + padding, y + padding)
        pdf.multi_cell(content_width - (2 * padding), line_height, content)

        pdf.rect(x, y, label_width + content_width, row_height)
        pdf.line(x + label_width, y, x + label_width, y + row_height)
        pdf.set_xy(x, y + row_height)

    pdf.output(str(pdf_pfad))


############################################################
############################################################
####### Main
############################################################
############################################################

for xml_datei in sorted(eingabe_ordner.rglob("*.xml")):
    relativer_pfad = xml_datei.relative_to(eingabe_ordner)
    ziel_pdf = (ausgabe_ordner / relativer_pfad).with_suffix(".pdf")
    ziel_pdf.parent.mkdir(parents=True, exist_ok=True)
    to_pdf(xml_datei, ziel_pdf)
    print(f"Erstellt: {ziel_pdf.relative_to(ausgabe_ordner)}")
