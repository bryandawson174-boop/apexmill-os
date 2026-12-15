"""End-to-end browser check: login, every page, filters, what-if, QC review, upload. Run against a local server."""
import sys, time, os
from playwright.sync_api import sync_playwright
BASE=sys.argv[1] if len(sys.argv)>1 else "http://localhost:8700"
SHOTS="/tmp/shots"; os.makedirs(SHOTS,exist_ok=True)
errs=[]
def route_viz(route):
    name=route.request.url.split("/")[-1]
    route.fulfill(path=f"/tmp/vz/package/{name}", content_type="application/javascript")
with sync_playwright() as p:
    b=p.chromium.launch(executable_path="/usr/bin/google-chrome",args=["--no-sandbox"])
    for W,H_ in [(1440,900),(390,844)]:
        ctx=b.new_context(viewport={"width":W,"height":H_})
        pg=ctx.new_page(); pg.route("**/viz.js/2.1.2/*",route_viz); pg.route("**/fonts.googleapis.com/**",lambda r:r.abort())
        pg.on("pageerror",lambda e:errs.append(f"{W}: {e}"))
        pg.on("console",lambda m:errs.append(f"{W} console: {m.text}") if m.type=="error" and "fonts" not in m.text and "net::ERR_FAILED" not in m.text else None)
        pg.goto(BASE); pg.wait_for_selector("#login:not([hidden])")
        pg.click("#demoUsers button[data-u=manager]"); pg.click("#lf button[type=submit]")
        pg.wait_for_selector(".kpi"); time.sleep(1.5)
        tabs=pg.eval_on_selector_all("#nav button","bs=>bs.map(b=>b.dataset.t)")
        for t in tabs:
            pg.click(f'#nav button[data-t="{t}"]'); time.sleep(1.2 if t not in("conformance","whatif","gepa") else 4)
            txt=pg.inner_text("#main")
            bad=[w for w in ["undefined","NaN","[object Object]","Request failed"] if w in txt]
            if bad: errs.append(f"{W} {t}: found {bad}")
            if W==1440 or t in("overview","whatif","qc"): pg.screenshot(path=f"{SHOTS}/{W}-{t}.png",full_page=False)
        sw=pg.evaluate("document.documentElement.scrollWidth")
        if sw>W+1: errs.append(f"{W}: horizontal overflow {sw}")
        if W==1440:
            # filters
            pg.click('#nav button[data-t="overview"]'); time.sleep(1)
            pg.select_option('[data-f="sup"]',"Kovai Metals"); time.sleep(1.2)
            print("filter:",pg.inner_text(".fcount"))
            pg.click("#clrF"); time.sleep(1.2); print("cleared:",pg.inner_text(".fcount"))
            # what-if + save
            pg.click('#nav button[data-t="whatif"]'); time.sleep(2)
            print("whatif roi:",pg.inner_text(".roi").replace("\n"," | "))
            pg.fill("#svN","Quality fixes"); pg.click("#svF button"); time.sleep(1.5); print("saved:", "Quality fixes" in pg.inner_text("#svList"))
            # QC review
            pg.click('#nav button[data-t="qc"]'); time.sleep(1.5)
            sel=pg.query_selector(".revsel"); sel.select_option("AGREE"); time.sleep(1); print("review:", "Agreed" in pg.inner_text("#qtb"))
            # check a part
            pg.click('#nav button[data-t="check"]'); time.sleep(1.2); print("check:",pg.inner_text(".verdict h2"))
            # assistant (no key)
            pg.click('#nav button[data-t="assistant"]'); time.sleep(1); pg.click(".chip2"); time.sleep(1.5); print("assistant:",pg.inner_text("#ansBox")[:120].replace("\n"," "))
            # conformance pm4py
            pg.click('#nav button[data-t="conformance"]'); time.sleep(6); print("pm4py:",pg.inner_text("#pm4")[:120].replace("\n"," "))
            # upload
            pg.click('#nav button[data-t="data"]'); time.sleep(1)
            pg.set_input_files("#file2","/tmp/test_upload.xlsx"); time.sleep(2)
            print("upload:",pg.inner_text(".vrep").replace("\n"," | "))
            pg.click("#doImp"); time.sleep(2); print("after import:",pg.inner_text("#srcTag"), pg.inner_text(".kpi .v"))
            pg.click('#nav button[data-t="bottlenecks"]'); time.sleep(1); pg.screenshot(path=f"{SHOTS}/import-bottlenecks.png")
            pg.click("#regen"); time.sleep(2); print("regen:",pg.inner_text("#srcTag"))
        ctx.close()
    # operator permissions
    ctx=b.new_context(viewport={"width":1440,"height":900}); pg=ctx.new_page(); pg.route("**/viz.js/2.1.2/*",route_viz)
    pg.goto(BASE); pg.wait_for_selector("#login:not([hidden])"); pg.fill("#lu","operator"); pg.fill("#lp","operator123"); pg.click("#lf button[type=submit]"); pg.wait_for_selector(".kpi")
    print("operator tabs:", pg.eval_on_selector_all("#nav button","bs=>bs.length"), "admin visible:", pg.query_selector('#nav button[data-t="admin"]') is not None)
    pg.click('#nav button[data-t="whatif"]'); time.sleep(2); print("operator save form:", pg.query_selector("#svF") is not None)
    pg.click('#nav button[data-t="qc"]'); time.sleep(1); print("operator review select:", pg.query_selector(".revsel") is not None)
    b.close()
print("ERRORS:",errs if errs else "none")
