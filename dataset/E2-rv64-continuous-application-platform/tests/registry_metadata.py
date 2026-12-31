from product_common import *
from xml_metadata import metadata_xml, metadata_api_xml, domain_metadata

TENANT = 'urn:managed:tenant'
AUDIT = 'urn:managed:audit'
TITLE = 'Ledger <red> & stable'
DESCRIPTION = 'A persisted multi-line\napplication description'


def tenant_payload(revision):
    return ('<owner xmlns="'+TENANT+'" xmlns:a="'+AUDIT+'" '
            'revision="'+revision+'" role="primary" a:scope="read &amp; write">'
            '<id kind="region">north</id><labels><label key="team">A &amp; B</label>'
            '<label key="zone">east</label></labels></owner>')


AUDIT_PAYLOAD = ('<owner xmlns="'+AUDIT+'" revision="independent">'
                 '<id kind="record">other namespace</id></owner>')


def read_metadata(domain, flags, xml_flags):
    elements = {uri: domain.metadata(libvirt.VIR_DOMAIN_METADATA_ELEMENT, uri, flags)
                for uri in [TENANT, AUDIT]}
    xml = domain.XMLDesc(xml_flags)
    TRANS.append({'metadata_read': {'flags': flags, 'xml_flags': xml_flags,
                                   'elements': elements, 'domain_xml': xml}})
    return {'title': domain.metadata(libvirt.VIR_DOMAIN_METADATA_TITLE, None, flags),
            'description': domain.metadata(libvirt.VIR_DOMAIN_METADATA_DESCRIPTION, None, flags),
            'elements': {uri: metadata_api_xml(text, uri) for uri, text in elements.items()},
            'domain_xml_elements': domain_metadata(xml)}


def check_metadata(value, revision):
    expected = {TENANT: metadata_xml(tenant_payload(revision)), AUDIT: metadata_xml(AUDIT_PAYLOAD)}
    assert value['title'] == TITLE and value['description'] == DESCRIPTION
    assert value['elements'] == expected
    assert sorted(value['domain_xml_elements'], key=lambda x: x['name']) == sorted(expected.values(), key=lambda x: x['name'])


try:
    a = Node('node-a')
    names = ['red', 'green', 'blue']; doms = []
    for i, name in enumerate(names):
        uid = str(uuid.uuid5(uuid.NAMESPACE_URL, 'managed-domain/'+name))
        text = domxml(name, '/state/volumes/application.raw', memory=[512,256,128][i], cpus=[2,1,4][i]).replace('<name>'+name+'</name>', '<name>'+name+'</name><uuid>'+uid+'</uuid>')
        doms.append(a.conn.defineXML(text))
    d = doms[0]
    d.setMetadata(libvirt.VIR_DOMAIN_METADATA_TITLE, TITLE, None, None, libvirt.VIR_DOMAIN_AFFECT_CONFIG)
    d.setMetadata(libvirt.VIR_DOMAIN_METADATA_DESCRIPTION, DESCRIPTION, None, None, libvirt.VIR_DOMAIN_AFFECT_CONFIG)
    d.setMetadata(libvirt.VIR_DOMAIN_METADATA_ELEMENT, tenant_payload('initial'), 'tenant', TENANT, libvirt.VIR_DOMAIN_AFFECT_CONFIG)
    d.setMetadata(libvirt.VIR_DOMAIN_METADATA_ELEMENT, AUDIT_PAYLOAD, 'audit', AUDIT, libvirt.VIR_DOMAIN_AFFECT_CONFIG)
    inactive = read_metadata(d, libvirt.VIR_DOMAIN_AFFECT_CONFIG, libvirt.VIR_DOMAIN_XML_INACTIVE)
    check_metadata(inactive, 'initial')
    note('domain-metadata', 'structured-roundtrip', {'inactive': inactive})
    p = pool(a)
    volume(p, 'application.raw')
    d.create()
    console = Console(a, d, 'metadata-initial')
    boot = console.sh('cat /proc/sys/kernel/random/boot_id')
    d.setMetadata(libvirt.VIR_DOMAIN_METADATA_ELEMENT, tenant_payload('live'), 'tenant', TENANT, libvirt.VIR_DOMAIN_AFFECT_LIVE)
    d.setMetadata(libvirt.VIR_DOMAIN_METADATA_ELEMENT, tenant_payload('saved'), 'tenant', TENANT, libvirt.VIR_DOMAIN_AFFECT_CONFIG)
    live = read_metadata(d, libvirt.VIR_DOMAIN_AFFECT_LIVE, 0)
    config = read_metadata(d, libvirt.VIR_DOMAIN_AFFECT_CONFIG, libvirt.VIR_DOMAIN_XML_INACTIVE)
    check_metadata(live, 'live'); check_metadata(config, 'saved')
    before_restart = {'live': live, 'config': config}
    console.close()
    a.restart()
    d = a.conn.lookupByName('red')
    # A listening daemon socket precedes completion of asynchronous VM adoption.
    # Wait for the existing guest console within its published startup window.
    console = Console(a, d, 'metadata-adopted')
    boot_preserved = console.sh('cat /proc/sys/kernel/random/boot_id') == boot
    assert boot_preserved
    live = read_metadata(d, libvirt.VIR_DOMAIN_AFFECT_LIVE, 0)
    config = read_metadata(d, libvirt.VIR_DOMAIN_AFFECT_CONFIG, libvirt.VIR_DOMAIN_XML_INACTIVE)
    check_metadata(live, 'live'); check_metadata(config, 'saved')
    console.close()
    d.destroy()
    stopped = read_metadata(d, libvirt.VIR_DOMAIN_AFFECT_CONFIG, libvirt.VIR_DOMAIN_XML_INACTIVE)
    check_metadata(stopped, 'saved')
    a.cold_boot()
    d = a.conn.lookupByName('red')
    cold = read_metadata(d, libvirt.VIR_DOMAIN_AFFECT_CONFIG, libvirt.VIR_DOMAIN_XML_INACTIVE)
    check_metadata(cold, 'saved')
    note('domain-metadata', 'restart-retained', {'before_restart': before_restart, 'live': live, 'config': config, 'stopped': stopped, 'cold': cold, 'boot_preserved': boot_preserved})
    result = {'passed': True, 'observations': OBS}
except BaseException as e:
    result = {'passed': False, 'observations': OBS, 'error': repr(e), 'traceback': traceback.format_exc()}
finally:
    finish(result)
raise SystemExit(0 if result['passed'] else 1)
