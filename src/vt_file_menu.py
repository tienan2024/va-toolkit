"""Keep converted VisionTrain images, XML paths and the dataset index in sync."""
from pathlib import Path
from tempfile import NamedTemporaryFile
import xml.etree.ElementTree as ET

from vt_xml import ROOT_TYPE


MENU_NAME = "FlawFileMenu.txt"


def _read_menu(path):
    rows = {}
    if not path.is_file():
        return rows
    for line_number, line in enumerate(path.read_text(encoding="utf-8-sig").splitlines(), 1):
        if not line.strip():
            continue
        name, separator, number = line.partition(";")
        number = number.strip()
        if (not separator or not name or "/" in name or "\\" in name
                or not number.isascii() or not number.isdecimal()):
            raise ValueError(f"{path} 第 {line_number} 行应为「图片文件名;编号」。")
        key = name.casefold()
        if key in rows:
            raise ValueError(f"{path} 第 {line_number} 行的图片名重复：{name}。")
        rows[key] = int(number)
    return rows


def _write_atomic(path, content):
    temporary = None
    try:
        with NamedTemporaryFile(dir=path.parent, suffix=".tmp", delete=False) as stream:
            temporary = Path(stream.name)
            stream.write(content)
        temporary.replace(path)
    finally:
        if temporary is not None:
            temporary.unlink(missing_ok=True)


def update_converted_annotations(pairs, output, *, source_root=None):
    """Index output image/XML pairs, keeping available source IDs and XML geometry.

    Call after the converter finishes writing the images and copying their XML.
    Source menu lookup stays within the chosen input tree, or the file's directory
    and its parent when the caller supplied individual images.
    """
    menus = {}
    entries = []
    indexed_xml = set()
    for source, target in pairs:
        xml = target.with_suffix(".xml")
        if not target.is_file() or not xml.is_file():
            continue
        stop = source.parent.parent if source_root is None else source_root
        if stop not in source.parents:
            stop = source.parent
        number = None
        for folder in source.parents:
            menu = folder / MENU_NAME
            if menu not in menus:
                menus[menu] = _read_menu(menu)
            number = menus[menu].get(source.name.casefold())
            if number is not None or folder == stop:
                break

        try:
            parser = ET.XMLParser(target=ET.TreeBuilder(insert_comments=True, insert_pis=True))
            root = ET.parse(xml, parser=parser).getroot()
        except ET.ParseError as exc:
            if number is not None:
                raise ValueError(f"索引中的标注 {xml.name} 无法解析：{exc}") from exc
            continue
        native = root.tag == ROOT_TYPE
        if not native and number is None:
            continue
        if ";" in target.name or xml in indexed_xml:
            raise ValueError(f"「{target.name}」无法在 VT 索引中唯一关联标注 {xml.name}。")
        indexed_xml.add(xml)
        if native:
            image_path = root.find("_ImagePath")
            if image_path is None:
                image_path = ET.SubElement(root, "_ImagePath")
            image_path.text = str(target.resolve())
            _write_atomic(xml, ET.tostring(root, encoding="utf-8", xml_declaration=True))
        entries.append((target.name, number))

    if not entries:
        return 0
    # Independent source folders may reuse IDs. Reserve incoming IDs before
    # assigning new ones, so an unindexed file cannot displace a known ID.
    reserved = {number for _, number in entries if number is not None}
    next_number = max(reserved, default=0) + 1
    used = set()
    rows = []
    for name, number in entries:
        if number is None or number in used:
            number = next_number
            next_number += 1
        used.add(number)
        rows.append((number, name))
    content = "".join(f"{name};{number}\r\n" for number, name in sorted(rows))
    _write_atomic(output / MENU_NAME, content.encode("utf-8"))
    return len(rows)
