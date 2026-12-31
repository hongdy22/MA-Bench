"""Observe application XML by expanded names and values, independent of prefixes."""
import json
import xml.etree.ElementTree as ET

XML_SPACE = '{http://www.w3.org/XML/1998/namespace}space'


def metadata_tree(element, preserve_space=False):
    """Keep namespaces, attributes, multiplicity, structure and meaningful text.

    Element-only children are unordered under the public XML equivalence rule.
    Mixed content and xml:space=preserve retain their text and sequence exactly.
    Namespace declarations and prefixes are spelling; expanded names are identity.
    """
    preserve_space = {'preserve': True, 'default': False}.get(
        element.get(XML_SPACE), preserve_space)
    children = list(element)
    element_only = bool(children) and not preserve_space and not any(
        value and value.strip() for value in [element.text, *(c.tail for c in children)])
    rows = []
    for child in children:
        rows.append({'node': metadata_tree(child, preserve_space),
                     'tail': '' if element_only else child.tail or ''})
    if element_only:
        rows.sort(key=lambda row: json.dumps(row, sort_keys=True, ensure_ascii=False))
    return {'name': element.tag, 'attributes': dict(sorted(element.attrib.items())),
            'text': '' if element_only else element.text or '', 'children': rows}


def metadata_xml(text):
    return metadata_tree(ET.fromstring(text))


def metadata_api_xml(text, uri):
    # libvirt 10.0.0 virXMLExtractNamespaceXML removes the queried namespace
    # from element names. Reattach only that implicit namespace for comparison
    # with XMLDesc. Explicit other namespaces and every attribute stay intact.
    root = ET.fromstring(text)
    for element in root.iter():
        if not element.tag.startswith('{'):
            element.tag = '{' + uri + '}' + element.tag
    return metadata_tree(root)


def domain_metadata(text):
    parent = ET.fromstring(text).find('metadata')
    return sorted((metadata_tree(child) for child in ([] if parent is None else parent)),
                  key=lambda row: json.dumps(row, sort_keys=True, ensure_ascii=False))
