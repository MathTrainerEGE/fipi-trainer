#!/usr/bin/env python3
"""Download the official FIPI profile-math open bank, preserving original task HTML and images."""
from __future__ import annotations
import json, re, time
from pathlib import Path
from urllib.parse import urljoin
import requests
from bs4 import BeautifulSoup, Tag

PROJECT = "AC437B34557F88EA4115D2F374B0A07B"
URL = "https://ege.fipi.ru/bank/questions.php"
BASE = "https://ege.fipi.ru/bank/"
OUT = Path("data/fipi-bank.json")
ASSETS = Path("assets/fipi")
THEMES = {
  1:["7.1"], 2:["7.5"], 3:["7.3","7.4"], 4:["6.2"], 5:["6.2","6.3"],
  6:["2.1","2.2","2.4"], 7:["1.4","1.5","1.6","1.8"], 8:["4.1","4.2"],
  9:["1.2","2.1","2.9","3.8"], 10:["1.2","2.1","2.9","3.8"],
  11:["3.1","3.3","3.5"], 12:["4.1","4.2"], 13:["2.2","2.3","2.4","2.9"],
  14:["7.2","7.3","7.4","7.5"], 15:["2.5","2.6","2.7","2.8","2.9"],
  16:["1.2","1.4","3.8"], 17:["7.1"], 18:["2.10","3.1","3.2","5.1","5.2"], 19:["1.1"]
}
HEADERS = {"User-Agent":"Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 Chrome/131 Safari/537.36"}

def clean_html(node: Tag | None) -> str:
    if node is None: return ""
    fragment = BeautifulSoup(node.decode_contents(), "html.parser")
    for s in fragment.find_all(["script","iframe","object","embed"]): s.decompose()
    for tag in fragment.find_all(True):
        if tag.name.startswith("m:"): tag.name = tag.name[2:]
        for attr in list(tag.attrs):
            if attr.lower().startswith("on"): del tag.attrs[attr]
        if tag.name == "img" and tag.get("src"): tag["src"] = urljoin(BASE, tag["src"])
    for math in fragment.find_all("math"): math["xmlns"]="http://www.w3.org/1998/Math/MathML"
    return str(fragment)

def main():
    ASSETS.mkdir(parents=True, exist_ok=True)
    session=requests.Session(); session.headers.update(HEADERS)
    # Connect directly to the task-list endpoint. The old homepage warm-up was redundant.
    verify=False
    from requests.adapters import HTTPAdapter
    from urllib3.util.retry import Retry
    retry=Retry(total=3, connect=3, read=2, backoff_factor=2, status_forcelist=[429,500,502,503,504], allowed_methods=["GET"])
    session.mount("https://", HTTPAdapter(max_retries=retry))
    all_tasks={}
    page=0; total_pages=None
    while total_pages is None or page < total_pages:
        response=session.get(URL,params={"proj":PROJECT,"page":page,"pagesize":10},timeout=45,verify=verify)
        response.raise_for_status()
        response.encoding="cp1251"
        html=response.text
        count=re.search(r"setQCount\(\s*(\d+)\s*,\s*(\d+)\s*,\s*(\d+)\s*\)",html)
        if count:
            total,page_now,size=map(int,count.groups())
            total_pages=(total+size-1)//size
        soup=BeautifulSoup(html,"html.parser")
        blocks=soup.select("div.qblock[id^='q']")
        if not blocks and page==0: raise RuntimeError("FIPI returned no task blocks; bank markup may have changed.")
        for block in blocks:
            qid=block.get("id","")[1:]
            form=block.find("form",id=re.compile(r"^checkform",re.I))
            guid=form.find("input",attrs={"name":"guid"}) if form else None
            if not qid: continue
            condition=block.select_one("td.cell_0")
            themes=[]; prop=block.find_next("div",id=re.compile(r"^i",re.I))
            if prop:
                for row in prop.select("tr"):
                    label=row.select_one("td.param-name")
                    cells=row.find_all("td",recursive=False)
                    if label and len(cells)>=2 and label.get_text(" ",strip=True).rstrip(":")=="КЭС":
                        val=cells[-1]
                        themes=[x.get_text(" ",strip=True) for x in val.find_all("div")]
                        if not themes:
                            themes=[val.get_text(" ",strip=True)]
            codes={x.split(" ",1)[0] for x in themes if x}
            nums=[n for n,vals in THEMES.items() if codes.intersection(vals)]
            image_paths=list(dict.fromkeys(re.findall(r"ShowPictureQ(?:2WH|3WH|2|3|BL)?\(\s*['\"]([^'\"]+)",str(block),re.I)))
            images=[]
            for idx,path in enumerate(image_paths):
                remote=urljoin(BASE,path)
                ext=Path(remote.split("?")[0]).suffix or ".png"
                local=ASSETS/f"{qid}-{idx}{ext}"
                try:
                    img=session.get(remote,timeout=30,verify=verify)
                    img.raise_for_status()
                    local.write_bytes(img.content)
                    images.append({"src":str(local).replace("\\","/"),"original":remote})
                except Exception:
                    images.append({"src":remote,"original":remote})
            item={
              "qid":qid,"guid":guid.get("value","") if guid else "",
              "condition_html":clean_html(condition),
              "themes":themes,"task_numbers":nums,"images":images,
              "official_url":f"https://ege.fipi.ru/bank/?proj={PROJECT}"
            }
            all_tasks[qid]=item
        print(f"Fetched page {page+1}/{total_pages or '?'}; unique tasks: {len(all_tasks)}",flush=True)
        page+=1
        time.sleep(0.7)
        if total_pages is None and len(blocks)<10: break
    tasks=list(all_tasks.values())
    if not tasks: raise RuntimeError("No tasks were collected.")
    OUT.parent.mkdir(parents=True,exist_ok=True)
    OUT.write_text(json.dumps({"source":"ФИПИ — официальный открытый банк","project":PROJECT,"total":len(tasks),"tasks":tasks},ensure_ascii=False),encoding="utf-8")
    print(f"Saved {len(tasks)} tasks to {OUT}")

if __name__=="__main__": main()
