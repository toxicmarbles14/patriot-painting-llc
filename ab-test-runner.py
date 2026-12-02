import csv, os, json, hashlib, time
from pathlib import Path
from datetime import datetime, timezone
from collections import Counter
import requests
from bs4 import BeautifulSoup
from openai import OpenAI

ROOT = Path(__file__).resolve().parent
BASE = 'https://toxicmarbles14.github.io/patriot-painting-llc/'
MODEL = os.environ.get('AB_TEST_MODEL', 'gpt-4.1-mini-2025-04-14')
PROMPT = '''You are a homeowner living in the Chicagoland area. You are considering home improvements and are researching local businesses that provide residential painting, drywall installation, or drywall repair services.

You have discovered the following website while researching potential contractors. Evaluate the website from the perspective of a potential customer.

Based on the information presented, which navigation option, if any, would you click first to learn more about the services available?

Select exactly one of the following:
- Home
- Our Services
- Painting service navigation button
- Drywall Repair
- None

Provide your selected option on the first line followed by one sentence explaining your reasoning on the second line. Make your decision independently based only on the website provided.

Website content:
'''
OPTIONS = ['Home','Our Services','Painting service navigation button','Drywall Repair','None']

def digest(s): return hashlib.sha256(s.encode()).hexdigest()
def now(): return datetime.now(timezone.utc).isoformat()
def page(url):
    r=requests.get(url,timeout=30);r.raise_for_status()
    soup=BeautifulSoup(r.text,'html.parser')
    for tag in soup(['script','style','noscript','template']): tag.decompose()
    return ' '.join(soup.body.stripped_strings)

def main():
    assignments=list(csv.DictReader((ROOT/'ab-test-assignments.csv').open()))
    assert len(assignments)==300 and Counter(r['version'] for r in assignments)=={'A':150,'B':150}
    assert len({r['trial_id'] for r in assignments})==300
    config=ROOT/'ab-test-config.json'
    if not config.exists():
        pages={v:page(BASE+name) for v,name in [('A','index.html'),('B','index-b.html')]}
        old='Painting & Drywall';new='Painting & Drywall Installation'
        if pages['A']==pages['B'] or not any(pages['A'][:i]+new+pages['A'][i+len(old):]==pages['B'] for i in range(len(pages['A'])) if pages['A'].startswith(old,i)):
            raise SystemExit('Page text differs by more than the planned single label change, or the change is missing. Inspect both pages before running.')
        cfg={'model':MODEL,'temperature':1,'max_tokens':250,'prompt':PROMPT,'pages':pages,'assignment_hash':digest((ROOT/'ab-test-assignments.csv').read_text()),'created_utc':now()}
        config.write_text(json.dumps(cfg,indent=2),encoding='utf-8')
    cfg=json.loads(config.read_text())
    assert cfg['assignment_hash']==digest((ROOT/'ab-test-assignments.csv').read_text()), 'Assignment file changed'
    assert cfg['model']==MODEL and cfg['prompt']==PROMPT and cfg['temperature']==1 and cfg['max_tokens']==250, 'Configuration changed'
    print('Model:',MODEL,'| Frozen page text and prompt:',config)
    if input('Have you reviewed and committed your finalized plan BEFORE collecting data? Type YES: ')!='YES': return
    client=OpenAI(max_retries=0,timeout=60)
    out=ROOT/'ab-test-results.csv'
    fields=['trial_id','version','timestamp_utc','requested_model','returned_model','selected_option','outcome','raw_response','status','response_id','finish_reason','page_hash']
    done=set()
    if out.exists():
        with out.open() as f: done={r['trial_id'] for r in csv.DictReader(f)}
    with out.open('a',newline='',encoding='utf-8') as f:
        w=csv.DictWriter(f,fieldnames=fields)
        if f.tell()==0:w.writeheader();f.flush()
        for a in assignments:
            if a['trial_id'] in done:continue
            v=a['version']; stamp=now()
            try:
                res=client.chat.completions.create(model=MODEL,messages=[{'role':'user','content':PROMPT+cfg['pages'][v]}],temperature=1,max_tokens=250,store=False)
            except Exception as e:
                with (ROOT/'ab-test-log.jsonl').open('a') as log:log.write(json.dumps({'timestamp_utc':stamp,'trial_id':a['trial_id'],'version':v,'error':str(e)})+'\n')
                print('API error logged. Stopping; rerun to resume the same assignment.');return
            raw=res.choices[0].message.content or ''
            first=raw.strip().splitlines()[0].strip() if raw.strip() else ''
            valid=first in OPTIONS and res.choices[0].finish_reason=='stop'
            w.writerow(dict(trial_id=a['trial_id'],version=v,timestamp_utc=stamp,requested_model=MODEL,returned_model=res.model,selected_option=first,outcome=int(first==OPTIONS[2]) if valid else '',raw_response=raw,status='valid' if valid else 'invalid',response_id=res.id,finish_reason=res.choices[0].finish_reason,page_hash=digest(cfg['pages'][v])))
            f.flush();print('Recorded trial',a['trial_id']);time.sleep(0.3)
    print('All 300 assignments recorded. Analyze only after completion; report invalid responses separately.')

if __name__=='__main__':main()
