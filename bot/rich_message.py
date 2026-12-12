"""Render the generated summary and local documents as native rich blocks."""

from typing import Sequence
from xml.etree import ElementTree as ET

from telebot import types

from .files import UploadFile


def _text(element: ET.Element) -> list:
    result = [element.text] if element.text else []
    for child in element:
        content = _text(child)
        if child.tag == "b":
            result.append(types.RichTextBold(content))
        elif child.tag == "code":
            result.append(types.RichTextCode(content))
        elif child.tag == "a":
            result.append(types.RichTextUrl(content, child.attrib["href"]))
        else:
            raise ValueError(f"Unsupported summary tag: {child.tag}")
        if child.tail:
            result.append(child.tail)
    return result


def build_rich_message(messages: Sequence[str], files: Sequence[UploadFile]) -> types.InputRichMessage:
    documents = [types.InputRichBlockDocument(types.InputMediaDocument(
        media=file.path.as_uri(), disable_content_type_detection=True,
    )) for file in files]
    blocks = []
    inserted = False
    for message in messages:
        root = ET.fromstring(f"<section>{message}</section>")
        paragraph = ET.Element("section")
        paragraph.text = root.text
        for child in list(root):
            if child.tag in ("pre", "attachments"):
                if "".join(paragraph.itertext()).strip():
                    blocks.append(types.InputRichBlockParagraph(_text(paragraph)))
                if child.tag == "attachments":
                    if not inserted:
                        blocks.extend(documents)
                        inserted = True
                else:
                    blocks.append(types.InputRichBlockPreformatted(
                        "".join(child.itertext()), language="git",
                    ))
                paragraph = ET.Element("section")
                paragraph.text = child.tail
            else:
                paragraph.append(child)
        if "".join(paragraph.itertext()).strip():
            blocks.append(types.InputRichBlockParagraph(_text(paragraph)))
    if not inserted:
        blocks.extend(documents)
    return types.InputRichMessage(blocks=blocks)
