import json,os,sys,re,hashlib
from pathlib import Path
from playwright.sync_api import sync_playwright,expect

def main():
    if os.geteuid()==0 and os.environ.get('AUTHORING_REFERENCE')!='1':raise RuntimeError('No root candidate browser')
    job=json.loads(sys.stdin.buffer.read(16384));p=job['params'];account=p['account'];base=job['base']
    output=Path(job['output']);output.mkdir(parents=True,exist_ok=True)
    case=job.get('case')
    assert case is None or re.fullmatch(r'[A-Za-z0-9._-]+',case)
    evidence=output/case if case else output
    evidence.mkdir(parents=True,exist_ok=True)
    state=output/('session-'+hashlib.sha256(account['email'].encode()).hexdigest()[:12]+'.json')
    with sync_playwright() as pw:
        browser=pw.chromium.launch(headless=True,chromium_sandbox=False)
        context=browser.new_context(locale='en-US',timezone_id='UTC',viewport={'width':1280,'height':900},
                                    storage_state=str(state) if state.exists() else None)
        page=context.new_page()
        try:
            page.goto(base+'/project')
            if '/login' in page.url:
                page.locator('input[name="email"]').fill(account['email'])
                page.locator('input[name="password"]').fill(account['password'])
                page.locator('button[type="submit"]').click()
                page.wait_for_url('**/project',timeout=30000)
                context.storage_state(path=str(state))
            else:
                page.wait_for_url('**/project',timeout=30000)
            if job['kind']=='project_visible':
                page.get_by_role('link',name=p['name'],exact=True).click()
                page.wait_for_url('**/project/'+p['pid'],timeout=30000)
                page.get_by_text('main.tex',exact=True).first.wait_for(timeout=30000)
            elif job['kind']=='edit_document':
                page.goto(base+'/project/'+p['pid'])
                editor=page.locator('.cm-content[contenteditable="true"]');editor.wait_for(timeout=45000)
                editor.click();editor.press('Control+A');page.keyboard.insert_text(p['content'])
                page.wait_for_timeout(2000)
            elif job['kind']=='ui_new_project':
                expect(page.get_by_role('button',name='All projects',exact=True)).to_be_visible()
                button=page.get_by_role('button',name='New project')
                button.click()
                expect(button).to_have_attribute('aria-expanded','true')
                page.get_by_text('Example project' if p['template']=='example' else 'Blank project',exact=True).click()
                page.get_by_role('textbox',name=re.compile('Project name',re.I)).fill(p['name'])
                page.get_by_role('button',name='Create',exact=True).click()
                page.wait_for_url('**/project/*',timeout=30000)
                expect(page.get_by_text('main.tex',exact=True).first).to_be_visible(timeout=30000)
            elif job['kind']=='ui_archive':
                page.get_by_placeholder('Search in all projects…').first.fill(p['name'])
                row=page.get_by_role('row').filter(has=page.get_by_role('link',name=p['name'],exact=True))
                expect(row).to_have_count(1)
                row.get_by_role('button',name='Archive').click()
                page.get_by_role('dialog').get_by_role('button',name='Confirm',exact=True).click()
                page.get_by_role('button',name='Archived projects').click()
                expect(page.get_by_role('link',name=p['name'],exact=True)).to_be_visible(timeout=30000)
            elif job['kind']=='ui_trash':
                page.get_by_placeholder('Search in all projects…').first.fill(p['name'])
                row=page.get_by_role('row').filter(has=page.get_by_role('link',name=p['name'],exact=True))
                expect(row).to_have_count(1)
                row.get_by_role('button',name='Trash').click()
                page.get_by_role('dialog').get_by_role('button',name='Confirm',exact=True).click()
                page.get_by_role('button',name='Trashed projects').click()
                expect(page.get_by_role('link',name=p['name'],exact=True)).to_be_visible(timeout=30000)
            elif job['kind'] in ('ui_new_file','ui_new_folder','ui_rename_file','ui_delete_file','ui_chat','ui_compile','ui_share'):
                page.goto(base+'/project/'+p['pid'])
                page.locator('.cm-content[contenteditable="true"]').wait_for(timeout=45000)
                kind=job['kind']
                if kind=='ui_new_file':
                    page.get_by_role('button',name='New file',exact=True).click()
                    page.get_by_role('textbox',name='File Name').fill(p['name'])
                    page.get_by_role('button',name='Create',exact=True).click()
                    expect(page.get_by_text(p['name'],exact=True).first).to_be_visible(timeout=30000)
                elif kind=='ui_new_folder':
                    page.get_by_role('button',name='New folder',exact=True).click()
                    dialog=page.get_by_role('dialog')
                    expect(dialog.get_by_role('heading',name='New folder')).to_be_visible()
                    dialog.locator('input[type="text"]').fill(p['name'])
                    dialog.get_by_role('button',name='Create',exact=True).click()
                    expect(page.get_by_text(p['name'],exact=True).first).to_be_visible(timeout=30000)
                elif kind=='ui_rename_file':
                    page.get_by_text(p['old'],exact=True).first.click()
                    page.get_by_role('button',name='Rename',exact=True).click()
                    focused=page.locator('input:focus')
                    focused.fill(p['name']);focused.press('Enter')
                    expect(page.get_by_text(p['name'],exact=True).first).to_be_visible(timeout=30000)
                elif kind=='ui_delete_file':
                    page.get_by_text(p['name'],exact=True).first.click()
                    page.get_by_role('button',name='Delete',exact=True).click()
                    page.get_by_role('dialog').get_by_role('button',name=re.compile('Delete')).click()
                    expect(page.get_by_text(p['name'],exact=True)).to_have_count(0,timeout=30000)
                elif kind=='ui_chat':
                    page.get_by_role('button',name='Chat',exact=True).click()
                    box=page.get_by_placeholder('Send a message to your collaborators…')
                    box.fill(p['message']);box.press('Enter')
                    expect(page.get_by_text(p['message'],exact=True)).to_be_visible(timeout=30000)
                elif kind=='ui_compile':
                    page.get_by_role('button',name='Recompile',exact=True).click(timeout=45000)
                    expect(page.get_by_role('link',name='Download PDF')).to_be_visible(timeout=60000)
                elif kind=='ui_share':
                    page.get_by_role('button',name='Share',exact=True).click()
                    page.get_by_text('Turn on link sharing',exact=True).click()
                    expect(page.get_by_text(re.compile('Anyone with the link|Link sharing is on'))).to_be_visible(timeout=30000)
            else:raise ValueError('Unknown browser scenario')
            page.screenshot(path=str(evidence/(job['kind']+'.png')))
        except Exception:
            page.screenshot(path=str(evidence/'failure.png'))
            (evidence/'failure.html').write_text(page.content())
            raise
        finally:browser.close()
if __name__=='__main__':main()
