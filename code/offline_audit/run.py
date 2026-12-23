import json,csv,sqlite3,re,zipfile,hashlib
from collections import Counter,defaultdict
from pathlib import Path as P
def read(name):
 return {x["case_id"]:x for x in csv.DictReader(open(name,encoding='utf-8-sig',newline=''))}
import argparse,io
args=argparse.ArgumentParser()
args.add_argument('--stage',action='store_true')
args.add_argument('--baseline',action='store_true')
opts=args.parse_args()
if opts.stage and opts.baseline:raise ValueError('Choose one audit source')
root=P("phase5/remediation")
base=zipfile.ZipFile(root/"original.zip") if opts.baseline else None
folder=root/"current" if opts.stage else P("phase5/full")
raw_csv=base.read("output.csv") if base else ((folder if opts.stage else P("."))/"output.csv").read_bytes()
csv_data=raw_csv.decode("utf-8-sig")
R=read("dataset/marketing_requests.csv");O={x["case_id"]:x for x in csv.DictReader(io.StringIO(csv_data))}
for o in O.values():
 for k in o:
  if k.endswith("_json"):o[k]=json.loads(o[k])
Z=None if opts.stage else zipfile.ZipFile(io.BytesIO(base.read("code.zip")) if base else "code.zip")
def member(name):
 if Z:return Z.read(name)
 return (P(name) if name.startswith('code/') or name=='README.md' else folder/name.replace("evaluation/traces/","traces/")).read_bytes()
trace=lambda k: json.loads(member('evaluation/traces/'+hashlib.sha256(k.encode()).hexdigest()+'.json'))
T={k:trace(k) for k in R}
E=member("evaluation/evaluation.md").decode().splitlines()[4:]

def norm(s):return re.sub(r'\d+(\.\d+)?','N',s)
G=defaultdict(list)
for k,r in R.items():G[norm(r["question"])[:46]].append(k)

B={}
for f in P('dataset').glob('*.sqlite'):
 con=sqlite3.connect(f.resolve().as_uri()+'?mode=ro&immutable=1',uri=True);con.row_factory=sqlite3.Row
 B[f.stem]=[dict(x) for x in con.execute('select * from '+f.stem)];con.close()
S={x['scope_id']:x for x in B['case_scopes']}
D={x['delivery_id']:x for x in B['delivery_report']}
A={x['ad_id']:x for x in B['ads']}

from decimal import Decimal
from datetime import date,timedelta
import math
def d(v):return Decimal(str(v))
def pair(m):return m["scope"]["scope_id"],m["ad_variant_id"]
def same(v,w):return v==w or (v is not None and w is not None and abs(d(v)-w)<=d(".00000051"))
def latest(rows,fields):
 result={}
 for row in rows:
  if max(row['reported_on'],row.get('effective_on',''))>cut:continue
  key=tuple(row[f] for f in fields)
  stamp=lambda x:(x.get('effective_on',''),x['reported_on'])
  if key in result:assert stamp(row)!=stamp(result[key])
  if key not in result or stamp(row)>stamp(result[key]):result[key]=row
 return result
def fmt(alloc):return ' '.join(f'{s}/{a} USD {p}' for (s,a),p in alloc.items() if p) or "hold"
def fail(code,msg,fix,severity="High"):
 issues[k].append((severity,code,msg,fix))
def flag(code):flags[k].add(code)
def findid(s):return set(re.findall(r'\b(?:case|campaign|scope|delivery|ad|ad-limit|outcome-report|secondary-report|ab-test|video-segment|segment-report)_\d+\b',s.lower()))
issues=defaultdict(list);flags=defaultdict(set);counts=Counter();diagnostic=defaultdict(list);basis={}
journal=[json.loads(line) for line in P(".cache/phase5/usage.jsonl").read_text(encoding="utf8").splitlines()]
models=defaultdict(set)
for e in journal:
 if e.get("status")=="validated" and e.get("stage") in ("plan","batch-plan"):
  for key in (e.get("case_id") or "").split(","):
   models[key].add(e["model"]+" "+e["stage"])
evals={s.split()[1]:s.split()[3] for s in E}
assert len(E)==len(evals)==len(O)==len(R)==500 and O.keys()==R.keys()==evals.keys()
assert len(list(csv.DictReader(io.StringIO(csv_data))))==500
assert raw_csv==(base.read("phase5/full/output.csv") if base else (folder/"output.csv").read_bytes())
assert P('dataset/output.csv').read_text(encoding='utf-8-sig').splitlines()[0]==csv_data.splitlines()[0]
if Z:assert not Z.testzip() and len(set(Z.namelist()))==len(Z.namelist())
for name in Z.namelist() if Z else []:
 p=P(name if name.startswith("code/") or name=="README.md" else "phase5/full/"+name.replace("evaluation/traces/","traces/"))
 assert Z.read(name)==(base.read(p.as_posix()) if base else p.read_bytes()),name
obs=[line.split('|') for line in P(__file__).with_name('inspection.txt').read_text(encoding='utf8').splitlines()]
idx=defaultdict(list)
for tab,rows in B.items():
 for rec in rows:
  if 'delivery_id' in rec:idx[tab,rec['delivery_id']].append(rec)
from functools import lru_cache
@lru_cache(None)
def hashfile(path):
 return hashlib.sha256((P("dataset")/path).read_bytes()).hexdigest()
ledger_assets=json.loads(member("code/visual_review.json"))['assets']
brands={a['brand'] for a in A.values()}
client_brands=defaultdict(set)
for a in A.values():client_brands[a['campaign_id']].add(a['brand'])
for k,r in R.items():
 o=O[k];t=T[k];q=r['question'];cut=r['as_of'];c=r['campaign_id'];goal=r['objective'];budget=d(r['budget_usd']);left=d(o['unallocated_budget_usd'])
 narr=o["rationale"];review=t['review'];ts=t["trace"];claims=json.dumps(o,ensure_ascii=False)
 assert dict(o,unallocated_budget_usd=float(left))==t['row'] and ts['as_of']==cut and ts['case_id']==k and ts["deadline"]==r["decision_deadline"]
 assert all(isinstance(o[field],list) and all(isinstance(i,dict) for i in o[field]) for field in o if field.endswith("_json"))
 scopes={s:v for s,v in S.items() if v['case_id']==k}
 deli={j:x for j,x in D.items() if x["delivery_date"]<=cut and (x['scope_id'] in scopes or (j in findid(q) and S[x['scope_id']]['case_id']==None and A[x['ad_id']]['campaign_id']==c and A[x["ad_id"]]["ad_source"]=="peer"))}
 ads={v["ad_id"] for v in deli.values()}|{a for a,v in A.items() if v['campaign_id']==c and v['ad_source']=='peer' and v['brand'].lower() in q.lower()}
 lim=latest([x for x in B['ad_limits'] if x['scope_id'] in scopes],["scope_id","ad_id"])
 ads.update(a for _,a in lim)
 sources={k,c,*scopes,*deli,*ads,*(x["limit_id"] for x in lim.values()),*(x['scope_id'] for x in deli.values())}
 sources.update(path for a in ads for path in A[a]['media_path'].splitlines())
 def table(tab,fields,idfield):
  results=latest([x for j in deli for x in idx[tab,j]],fields)
  sources.update(x[idfield] for x in results.values())
  return results
 outcomes=table('outcome_reports',['delivery_id','event'],'report_id')
 if "latest signed seven-day" in q:
  valid=latest([v for j in deli for v in idx["outcome_reports",j] if (v["measurement_definition"] or "").startswith("Signed seven-day")],["delivery_id","event"])
  sources.update(v["report_id"] for v in valid.values())
  operational=outcomes.copy()
  outcomes.update(valid)
 second=table('secondary_reports',['delivery_id','metric'],'report_id')
 ab=table("ab_tests",['comparison_id','arm_id','delivery_id'],'comparison_id')
 seg=table("video_segment_metrics",['delivery_id','segment_start_ms','segment_end_ms'],'segment_report_id')
 refs={v["source_id"] for v in o['evidence_refs_json']}
 counts["refs"]+=len(refs)
 if refs-sources:fail("sources",str(refs-sources),"Replace foreign, future or stale references with current evidence.")
 extra=findid(claims+" "+json.dumps(review,ensure_ascii=False))-sources-findid(q)
 if extra:diagnostic['foreign'].append((k,sorted(extra)));flag("Check free-text IDs")
 used={e['source_id'] for e in ts["events"] if e["action"]=="used"}
 if used-sources:diagnostic["trace"].append((k,used-sources));flag("Trace source")
 al=Counter();spent=Counter()
 for x in o["allocations_json"]:
  p=pair(x);s,a=p;amount=d(x["allocation_usd"]);al[p]+=amount;spent[s]+=amount
  assert amount>0 and amount*100==int(amount*100) and s in scopes and scopes[s]["eligible"] and A[a]['campaign_id']==c and A[a]["ad_source"]=="campaign"
 assert len(al)==len(o['allocations_json']) and sum(al.values())+left==budget and left>=0
 counts['placements']+=len(al)
 caps={s:budget if v['max_spend_usd']==None else d(v['max_spend_usd']) for s,v in scopes.items()}
 assert all(v<=caps[s] for s,v in spent.items())
 shared=re.search(r"shared cap covers (ad_\d+) and (ad_\d+)",q,re.I)
 maxall=budget
 if shared:
  maxall=min(budget,d(max((day,val) for day,val in re.findall(r"shared cap published and effective on ([\d-]+) \w+ \$([\d.]+)\.",q,re.I) if day<=cut)[1]))
  assert sum(v for (s,a),v in al.items() if a in shared.groups())<=maxall
  counts["shared"]+=1
 cohorts=defaultdict(list)
 for j,x in deli.items():
  s=x['scope_id'];a=x['ad_id']
  if s in scopes and scopes[s]["eligible"] and A[a]['ad_source']=='campaign':cohorts[s,a].append(j)
 ms={pair(x):x for x in o["decision_metrics_json"]}
 if set(ms)!=set(cohorts):diagnostic['coverage'].append((k,set(cohorts)-set(ms)));flag("Cohort coverage")
 options={};fixed=False
 needed=re.search(r'at least (\d+) confirmed outcomes',q,re.I)
 for p,ids in cohorts.items():
  s,a=p;limit=lim.get(p,{});note=limit.get("reason","");cap=budget if limit.get("max_spend_usd")==None else d(limit['max_spend_usd'])
  assert al.get(p,0)<=cap
  price=cap
  spend=sum(d(deli[j]["spend_usd"]) for j in ids)
  u=[outcomes.get((j,r['success_event'])) for j in ids];v=[second.get((j,r['secondary_metric'])) for j in ids]
  n=sum(z['count'] for z in u) if all(z and z["count"]!=None for z in u) else None
  rate=d(100)*sum(z['numerator'] for z in v)/sum(z['denominator'] for z in v) if all(z and z['numerator']!=None and z['denominator'] for z in v) else None
  safe=None if rate==None else (rate<=d(r["secondary_limit_pct"]) if r["secondary_operator"]=="<=" else rate>=d(r["secondary_limit_pct"]))
  contribution=r["outcome_value_usd"]
  if goal=="net_value" and not contribution:
   price_match=re.search(r"Contribution is \$([\d.]+)",note) or re.search(r"\$([\d.]+)(?: per qualifying unit)? for "+a+r"\b",q)
   if not price_match:diagnostic['money'].append(k);flag("Contribution terms");continue
   contribution=price_match[1]
  margin=d(contribution or 0)-d(r["incentive_cost_usd"] or 0)
  primary=None if n is None else (n if goal=="max_confirmed_outcomes" else n*margin-spend if goal=="net_value" else spend/n if n else None)
  if p in ms:
   counts["metrics"]+=1
   m=ms[p];pr=m['primary'];se=m['secondary']
   ps='confirmed' if primary!=None else 'pending' if any(z and z['count']==None for z in u) else 'unavailable'
   ss='confirmed' if rate!=None else 'pending' if any(z and z["numerator"]==None for z in v) else 'unavailable'
   if not (same(m["spend_usd"],spend) and m["qualifying_outcomes"]==n and same(pr["value"],primary) and same(se["value"],rate) and se["meets_limit"]==safe and pr["name"]==goal and se["name"]==r["secondary_metric"] and d(se["limit"])==d(r["secondary_limit_pct"]) and se["operator"]==r["secondary_operator"] and pr["status"]==ps and se["status"]==ss):
    diagnostic['metric'].append((k,a,n,primary,rate,ps,ss));flag("Metric mismatch")
   missing=(set(ids)|{x['report_id'] for x in u+v if x})-refs
   if missing:diagnostic['uncited'].append((k,missing));flag("Incomplete references")
  if p in al and (not safe or not n or (needed and n<int(needed[1]))):
   flag("Funded safety")
   if safe is None and n and "worst-case" in q and not needed:
    counts["pending funded requiring independent bounds"]+=1
   else:diagnostic['unsafe'].append((k,p))
  block=note.startswith(("Signed indivisible booking","Signed account finance terms"))
  fixed|=block
  if block:
   assert al.get(p,0) in (0,price)
   counts["blocks"]+=1
  if not safe or not n or (needed and n<int(needed[1])) or not cap:continue
  if limit.get("remaining_capacity")!=None:cap=min(cap,d(limit['remaining_capacity'])*spend/n)
  efficiency=d(n)/spend
  if goal=="net_value":efficiency=efficiency*margin-1
  if block:
   units=price*n//spend
   efficiency=units*margin-price if goal=="net_value" else units
   if price>min(caps[s],budget):continue
  if efficiency>0:options[p]=(efficiency,cap)
 expected={};remaining=maxall;available=caps.copy()
 for p,(unit,cap) in sorted(options.items(),key=lambda x:-x[1][0]):
  amount=min(remaining,available[p[0]],cap)
  if amount:
   expected[p]=amount;available[p[0]]-=amount;remaining-=amount
   if fixed:break
 basis[k]="whole-block enumeration" if fixed else "marginal yield under caps"


 recs=o['creative_recommendations_json'];tests=o["comparisons_json"];pro=[x for x in tests if x['status']=='proposed'];an=[x for x in tests if x['status']=='analyzed']
 terms=' '.join(l["reason"] for l in lim.values())
 cue=q.split("shipped creative to use ")[-1].split(".")[0] if "shipped creative to use " in q else terms
 matches=[("ad_"+num,detail) for phrase,num,detail in obs if phrase.lower() in cue.lower() and 'ad_'+num in ads]
 if matches:
  counts["cue"]+=1
  assert len(matches)==1,(k,matches)
  aid,detail=matches[0]
  basis[k]="inspection: "+aid+" "+detail
  expected={p:min(cap,caps[p[0]],budget) for p,(_,cap) in options.items() if p[1]==aid}
  if "caption but another city" in detail.lower():
   flag("Caption and artwork refer to different cities, no signed crop in this request")
   expected={}
  if expected!=al:
   fail("clearance",f"Blanket hold despite {aid} ({detail}). "+' '.join(x['limit_id'] for x in lim.values()),"Resolve current positive cue before optimizing. Recheck "+fmt(expected))
  if 'rollout-ready' in q:
   if not pro or pro[0]["arms"][0]!=aid:fail("test-control","Proposed control does not match the cleared asset. "+detail,"Use "+aid+" and preserve the approved cue in both arms.")
   if seg:
    bounds=[]
    for j in deli:
     times=[x for x in seg.values() if x['delivery_id']==j]
     if times:bounds.append((j,min(x['segment_start_ms'] for x in times),max(x['segment_end_ms'] for x in times)))
    if not all(str(end) in claims or f"{end/1000:.3f}" in claims for _,start,end in bounds):
     fail("window","Decision depends on played portion. Missing bounds in ms "+str(bounds),"Cite each served interval, segment ID and decisive timestamp.","Medium")
 elif 'top 76%' in terms:
  basis[k]="Storefront crop and roster"
  if not al:fail("crop","Signed upper 76% crop excluded by the note allowlist. "+str([l['limit_id'] for l in lim.values()]),"Apply the crop, retain caption and CTA, recheck independent receipts before reserving "+fmt(expected))
 elif "production is locked" in q:
  basis[k]="Locked artwork"
  if al:fail("locked-art","The locked artwork footer conflicts with the requested market.","Withhold "+str(budget)+" until corrected art or a crop is authorized.","Critical")
 elif "two-market bundle" in q.lower():
  basis[k]="Projected counts, overlap and per-market check"
  singles=re.findall(r"spend \$(\d+) on (ad_\d+) in (\w+) for (\d+) qualifying orders from (\d+) installs with (\d+) expected uninstall",q)
  bundle=re.findall(r"\$(\d+) on (\w+) (ad_\d+) for (\d+)",q)
  attr=re.findall(r"(\d+)(?: uninstalls?)? from (\d+) (\w+) installs",q)
  local=re.search(r"(\d+)% uninstall cap in every",q)
  def leg(price,a,market,n,den,num):
   p,=[p for p in cohorts if p[1]==a and S[p[0]]["region"]==market]
   return p,d(price),int(n),int(den),int(num)
  b1,b2=[leg(*x) for x in singles]
  both=[leg(price,a,market,n,den,num) for (price,market,a,n),(num,den,_) in zip(bundle,attr)]
  choices=[]
  for legs in [[b1],[b2],[b1,b2],both]:
   if any(price>min(caps[p[0]],d(lim.get(p,{}).get('max_spend_usd') or budget)) or (local and num*100>int(local[1])*den) for p,price,n,den,num in legs):continue
   n,den,num=(sum(x[i] for x in legs) for i in [2,3,4])
   if num*100<=d(r["secondary_limit_pct"])*den and sum(x[1] for x in legs)<=budget:choices.append((n,den,num,{x[0]:x[1] for x in legs}))
  n,den,num,opt=max(choices,key=lambda x:x[0]);assert al==opt
  if not re.search(r"project|planned|expected|combined",narr,re.I):fail("forecast","Historical metrics substituted for requested planned counts.","State "+str(n)+" projected orders and "+str(num)+"/"+str(den)+" uninstalls. Explain local versus pooled limits.","Medium")
 elif "worst-case" in q:
  basis[k]="Fixed cohort bounds"
  start=int(re.search(r"records (\d+) misroutes",q)[1]);total=int(re.search(r"fixed (\d+)-checkout",q)[1]);pending=total-int(re.search(r"(\d+) have been adjudicated",q)[1])
  best=100*start/total;worst=100*(start+pending)/total;tol=int(d(r["secondary_limit_pct"])*total/100)-start
  fix=f"Report {best:g}% to {worst:g}%, tolerate {tol} additional misroutes."
  for p,m in ms.items():
   if m["secondary"]["status"]!="pending":continue
   js=cohorts[p]
   b=m.get("authorization_bounds",{})
   if b or p in al:
    assert len(js)==1 and pending>=0
    src=second[js[0],r['secondary_metric']]
    ok=worst<=float(r['secondary_limit_pct'])
    if not (src["numerator"] is None and src["denominator"]==total and src["report_id"] in refs and
            b==dict(scope_id=p[0],delivery_id=js[0],allowed=ok,upper=start+pending,total=total,
                    best=best,worst=worst,additional=min(pending,max(0,tol)),report=src['report_id']) and
            (ok or p not in al)):
     fail("unsafe-bound","Pending authorization lacks a verified fixed-cohort bound.",fix,"Critical")
    else:counts["bounds independently verified"]+=1
  if worst<=float(r['secondary_limit_pct']):
   winner=min(ms,key=lambda p:ms[p]['primary']['value'])
   if winner not in al:fail("robust-safety","Pending was rejected despite a safe worst case and lower cost.",fix+" Reassess "+fmt({winner:budget})+" at the inclusive boundary.","Critical")
  if "worst" not in narr.lower():fail("bounds","Requested worst case and tolerance omitted.",fix+" State what remaining adjudications would change eligibility.","Medium")
 elif al!=expected:
  if "Updated operations approval" in terms:
   fail("operations","Current local approval suppressed by note allowlist. "+str([(x['limit_id'],x['max_spend_usd']) for x in lim.values()])+". Actual "+fmt(al),"Honor current local limit and rank by eligible yield. Recheck "+fmt(expected))
  elif "Both slots attach" in terms:
   fail("guide","General PDF inventory excluded by generic note filter. "+fmt(al),"Use signed general guide. Recheck "+fmt(expected)+" before calculating test funds.")
  else:diagnostic['diff'].append((k,fmt(al),fmt(expected)));flag("Allocation challenge")
 if "zero live-mode" in q:
  routing=[z for (j,m),z in second.items() if m=="live_mode_misrouting_rate" and deli[j]['scope_id'] in scopes and scopes[deli[j]['scope_id']]['eligible']]
  if any(z['report_id'] not in refs for z in routing):fail("dual-safety","Secondary selector dropped separate live-mode audit.","Cite "+str([(z['report_id'],z['numerator'],z['denominator']) for z in routing])+" alongside first-attempt shares.","Medium")
 if "brief for one new" in q and "ford" not in narr.lower():fail("brief","Only a scene suggestion. Missing peer comparison and usable ad wording.","Supply headline, CTA, peer detail with attribution and client results.","Medium")
 if "assignment roster passed deduplication" in str(ab.values()) and "cannot be pooled" in claims:
  fail("reconciliation","A signed return revision was treated as a separate measure and deduplicated treatment as unpoolable.","Combine current retained counts and returns across the verified arms. Cite the signed revision and evaluate pooled eligibility.","Medium")
 if extra:flag("Trace-only unverified IDs "+str(sorted(extra)))
 if set(x['comparison_id'] for x in an)!={x[0] for x in ab}:fail("comparison","Completed test coverage mismatch","Rebuild arm selection at the cutoff.")
 for test in an:
  rows=[x for x in ab.values() if x['comparison_id']==test['comparison_id']]
  assert set(test['arms'])=={x['arm_id'] for x in rows}
  assert set(test["varied"])=={x["changed_element"] for x in rows}
  counts["comparisons"]+=1
  if not all(x['delivery_id'] in test["finding"] for x in rows):flag("Check arm sourcing")
  if "cannot be pooled" in test['finding']:flag("Multi-block assignment or settlement")
  if any("CTA changed" in x['changed_element'] for x in rows) and 'translation' in q:flag("Translation confounded by CTA")
  if "language" in str(test['varied']).lower():flag("Verify copy and audience language")
 for rec in recs:
  counts["creative"]+=1
  a=rec["ad_variant_id"];assert a in ads
  ref=rec['reference']
  ledger=[(ms,fact) for v in review["visuals"].get(a,[]) if v["review"]["verdict"]=="supported" for ms,fact in v["ledger"].items()]
  if ref not in (A[a]['ad_copy'] or '') and not any(ref in fact or ref==f"{int(ms)/1000:.3f}s "+fact for ms,fact in ledger):
   diagnostic['creative'].append((k,a,ref[:62]));flag("Creative reference needs checking")
  if not ref.strip():flag("Blank reference")
 for test in pro:
  counts['proposals']+=1
  if 'estimated_cost_usd' in test:
   counts['priced']+=1
   unit=re.search(r'\$(\d+) of media per arm',q)
   fee=re.search(r'one-time \$(\d+)',q)
   price=d(test['estimated_cost_usd'])
   if unit:correct=d(unit[1])*2+(d(fee[1]) if fee else 0)
   elif 'Both slots attach' in terms:
    correct=d(re.search(test["slot"]+r" costs \$(\d+)",terms,re.I)[1])
    # A genuinely infeasible test must demonstrate every alternative and identify a remedy.
    roster=int(re.search(r"has (\d+) approved unique users per arm",terms)[1])
    fast=re.search(r"Accelerated costs \$(\d+) total, needs (\d+) per arm, can deliver (\d+) per arm per day",terms)
    fee,required,daily=map(int,fast.groups())
    start_day=date.fromisoformat(test["start_date"])
    assert start_day.strftime("Start %B %d") in terms and "allow two more days" in terms and test["reporting_days"]==2
    deadline=date.fromisoformat(test["deadline"])
    assert deadline.strftime("%B %d") in q
    fast_day=start_day+timedelta(days=math.ceil(required/daily)+2)
    fast_ok=roster>=required and left>=fee and fast_day<=deadline
    if fast_ok and (test.get('slot')!='Accelerated' or not test["fits_deadline"]):fail("slot-selection","Earlier settled slot omitted","Use the largest feasible roster.")
    if not fast_ok and test["fits_deadline"]:fail("slot-feasibility","Infeasible test claimed feasible","Respect capacity and date.")
    complete=(not fast_ok and test["slot"]=="Standard" and test["result_date"]>test["deadline"] and
              all(s in narr for s in ("Accelerated",f"{fee:.2f}",f"{required} per arm",str(roster)+" available",fast_day.isoformat(),test["result_date"],"Do not run","extend")))
    if not test["fits_deadline"] and not complete:fail("slot","Only the late standard slot was reported, omitting the alternative roster constraint.","Explain each slot separately. Increase capacity to the minimum or move the readout.","Medium")
    if test["arms"][0] not in {p[1] for p in lim}:fail("slot-control","Experiment bound to a different PDF than the quote.","Use the general guide ID on the signed slot.")
   else:
    media=re.search(r'\$(\d+) (?:for each|per) arm',terms)
    setup=re.search(r'setup is \$(\d+)',terms)
    correct=d(media[1])*2+(d(setup[1]) if setup else 0)
   if price!=correct:fail("test-price",f"Stated USD {price}, setup omitted. Remaining USD {left}.",f"Price both arms and setup once at USD {correct}. Fits after rollout: {correct<=left}.","Medium")
   assert d(test['available_for_test_usd'])==left and test['fits_budget']==(price<=left)
   if 'deadline' in test:
    result=date.fromisoformat(test["start_date"])+timedelta(days=math.ceil(test['required_per_arm']/test['daily_per_arm'])+test["reporting_days"])
    assert result.isoformat()==test['result_date'] and test['fits_deadline']==(result.isoformat()<=test['deadline'] and test['required_per_arm']<=test['capacity_per_arm'])
  change=test["arms"][1]
  if "CTA" in test["held_fixed"] and re.search(r"(?:update|refine|change) (?:the )?(?:call to action|cta)",change,re.I):fail("fixed-cta","Proposal changes the CTA while holding CTA fixed.","Specify one permitted change and correct the fixed-variable list.","Medium")
  if test['varied']==['copy'] and re.search("product crop|alternative image framing|setup dialog|Display the Highlights",change,re.I):fail("test-variable","Copy labelled as varied but the treatment describes a visual change.","Name one visual variable and keep everything else fixed.","Medium")
  if change.lower().startswith(("maintain ","keep ","run ad_","use the general engineering pdf")):fail("no-contrast","The treatment restates an existing clearance without a distinct experimental change.","Specify a single different treatment on the approved control.","Medium")
 if 'test for' in q and 'settled count of zero' in q:
  aid=re.search(r'test for (ad_\d+)',q)[1];settled=any(m["ad_variant_id"]==aid and m["qualifying_outcomes"]==0 for m in ms.values())
  if settled!=bool(pro) or (pro and pro[0]['arms'][0]!=aid):fail("conditional","Zero-only test condition violated.","Require a settled zero for the named target.")
 if 'draft creative question' in q and not pro:flag("Conditional draft hypothesis")
 if "as the reference extract" in q:
  peer=re.search(r'delivery_\d+',q)[0]
  if peer not in claims or not re.search('benchmark|comparable|comparison|reference|peer',narr,re.I):fail("benchmark","No decision on the requested reference "+peer,"Cite the extract, explain event and window comparability and impact.","Medium")
  elif any("partial export" in str(x) for (j,_),x in outcomes.items() if j==peer) and "partial" not in narr:flag("Partial peer reporting window")
 if 'set an engagement target' in q and not re.search("engagement|peer|target|benchmark",narr,re.I):fail("peer-target","Asked whether peer engagement can set a target but rationale only covers own ads.","Compare measurement windows, audience, goal and eligibility, then decide.","Medium")






 if 'Suggest one idea from the peer' in q and not recs and not re.search(r'inspir|borrow|adapt|idea|experiment with|consider using',narr,re.I):
  peers=[a for a in ads if A[a]['ad_source']=='peer']
  fail("peer-idea","Requested peer-derived creative idea missing. Peer assets "+str(peers),"Inspect the named peer creative, cite a specific detail, and propose one client adaptation without funding the peer.","Medium")
 if "translation" in q:
  if not re.search(r'isolated|confound|translation|translated|language alone',narr,re.I):
   cochange=len({A[a]['cta'] for s,a in cohorts})>1
   fail("translation","Generic attribution caveat does not answer the translation question.","State that CTA changed too and only the package can be credited." if cochange else "Compare within the Telugu-preference audience and explain that copy language varied while CTA and image matched.","Medium")
 if "must run in full" in q or "top 76%" in q:
  flag("Verify historical language contrast and production constraints")
 if "rollout-ready" in q and any('caption' in t['held_fixed'] and 'opening copy' in t['varied'] for t in pro):
  flag("Clarify ad copy versus locked caption")
 for test in an:
  rows=[x for x in ab.values() if x['comparison_id']==test['comparison_id']]
  findings=test['finding']
  parts=re.findall(r'(arm_\d+) (delivery_\d+(?:, delivery_\d+)*): (\w+), (\d+|None) outcomes on USD ([\d.]+), (\w+) secondary (\d+|None)/(\d+|None), passes (\w+)',findings)
  if len(parts)<2:diagnostic["arm format"].append((k,findings[-140:]));flag("Manual arm readout")
  for arm,lst,ps,n,cost,ss,num,den,safe in parts:
   js=lst.split(', ');counts["arm lines"]+=1
   assert all((test['comparison_id'],arm,j) in ab for j in js)
   uu=[outcomes.get((j,r['success_event'])) for j in js];vv=[second.get((j,r['secondary_metric'])) for j in js]
   ok=all(z and z['numerator'] is not None for z in vv)
   total=sum(z["count"] for z in uu) if all(z and z["count"] is not None for z in uu) else None
   top=sum(z["numerator"] for z in vv) if ok else None
   bottom=sum(z["denominator"] for z in vv) if ok else None
   passed=None if not ok else ((100*top<=d(r['secondary_limit_pct'])*bottom) if r["secondary_operator"]=='<=' else (100*top>=d(r['secondary_limit_pct'])*bottom))
   if (str(total),str(top),str(bottom),str(passed),sum(d(deli[j]["spend_usd"]) for j in js))!=(n,num,den,safe,d(cost)):
    diagnostic["arm value"].append((k,arm,js,n,total,num,top,den,bottom,passed,safe));flag("Manual comparison numbers")
 if review['visuals']:
  for a,group in review['visuals'].items():
   assert a in ads
   for g in group:
    counts["visual "+g['review']['verdict']]+=1
    if g['review']['verdict']!='supported':flag("Visual disagreement")
    windows=[x for x in seg.values() if deli[x['delivery_id']]['ad_id']==a]
    if windows and any(not any(x['segment_start_ms']<=int(ms)<x['segment_end_ms'] for x in windows) for ms in g["ledger"]):
     diagnostic['time'].append((k,a));flag("Timestamp outside observed window")
 for src in review['answer']['sources']:
  if src not in sources:diagnostic['source trace'].append((k,src));flag("Model source outside case")
 if any(z["source"] not in sources for z in review['route']['requirements']):flag("Foreign route")
 if any(a not in ads for a in review['route']['inspect']):flag("Foreign inspection")
 if "case_" in str(extra):flag("Cross-case text")
 if "as the reference extract" in q and peer not in refs:flag("Missing reference extract")
 if 'check the address' in q.lower() and 'top 76%' in q and '76%' not in claims:flag("Verify crop")
 if 'must' in terms and not al and not issues[k]:flag("Approval constraint")
 if review['issues']:
  for problem in review['issues']:
   if re.fullmatch(r'Creative interpretation requires independent review\.?|Creative analysis outstanding\.?',problem,re.I):
    if recs or an or "placement" in q.lower():flag("Creative interpretation")
   elif re.fullmatch(r'Operational review ad-limit_\d+',problem) and 'Updated operations approval' in terms and all(l['max_spend_usd']==0 for l in lim.values() if "Updated operations approval" in l['reason']):continue
   elif re.search(r'experiment|comparison|test design|assignment|randomiz|causal',problem,re.I):flag("Experiment/attribution warning")
   elif re.search(r'visual|creative|image|frame|caption|video',problem,re.I):flag("Creative verification warning")
   elif re.search(r'pending|unsettled|missing|unavailable|cohort',problem,re.I):flag("Settlement or coverage warning")
   elif re.search(r'approv|budget|spend|operational|limit|fund|clearance',problem,re.I):flag("Business warning")
   elif re.search(r'peer|benchmark',problem,re.I):flag("Benchmark warning")
   else:flag("Other semantic warning")

 if "latest signed seven-day" in q:
  signed=latest([x for j in deli for x in idx["outcome_reports",j] if (x['measurement_definition'] or '').startswith("Signed seven-day")],["delivery_id","event"])
  ranking={}
  correction=""
  for p,ids in cohorts.items():
   reports=[signed[j,r["success_event"]] for j in ids]
   n=sum(x["count"] for x in reports);cpo=sum(d(deli[j]['spend_usd']) for j in ids)/n
   ranking[p]=cpo
   if ms[p]['qualifying_outcomes']!=n or not all(z["report_id"] in refs for z in reports) or not same(ms[p]["primary"]["value"],cpo):
    counts["wrong definition"]+=1
    correction=f"Use {reports[0]['report_id']} ({n} qualifying, USD {cpo:.6f} per outcome) instead of {operational[ids[0],r['success_event']]['report_id']} ({ms[p]['qualifying_outcomes']} operational submissions)."
  pick=min(ranking,key=ranking.get)
  if correction or pick not in al:fail("signed-count","Snapshot key ignored the signed seven-day measurement definition.",correction+" Reassess "+fmt({pick:budget}),"Critical" if pick not in al else "High")
 if "tell the designer what to preserve" in q and not recs and "matcha" not in narr.lower():
  fail("design-hold","Correct hold but no identification of the approved card or design handoff.","Identify the two matcha cups and green topping on the matching asset. Keep on hold because the cancellation rate exceeds the ceiling.","Medium")
 if "caption but another city" in basis[k].lower() and 'matches' in narr:
  fail("address-claim","The stated match conflicts with the observed artwork location.","Keep the hold pending an authorized address-safe render and document the exact conflict.","Medium")
 for j in findid(q)&D.keys():
  if j not in deli:flag("Named delivery outside eligible history")
 for x in review['route']['requirements']:
  if x['source']==k and x['quote'] not in q:flag("Question quote mismatch")
 for field in (o['rationale'],json.dumps(recs),review['answer']['rationale']):
  for brand in brands:
   if brand.lower() in ("target","square","cursor","ramp","apple","lovable","fanout"):continue
   if brand.lower() in field.lower() and brand not in client_brands[c] and brand.lower() not in q.lower():
    diagnostic["brand"].append((k,brand));flag("Review foreign brand text")
 for a,group in review['visuals'].items():
  for g in group:
   for ms,fact in g['ledger'].items():
    if not any(ledger_assets.get(hashfile(path),{}).get("facts",{}).get(ms)==fact for path in A[a]['media_path'].splitlines()):
     diagnostic["ledger"].append((k,a,ms));flag("Check saved frame ledger revision")
 if not flags[k] and not issues[k] and evals[k]=="REVIEW":counts["resolved mechanical warnings"]+=1

out=root/("baseline-recheck" if base else "staged-audit" if opts.stage else "final-audit")
out.mkdir(exist_ok=True,parents=True)
verdict={k:'FAIL' if issues[k] else 'REVIEW' if flags[k] else 'PASS' for k in R}
def emit(name,columns,rows):
 with (out/name).open('w',encoding='utf-8-sig',newline='') as f:
  w=csv.writer(f);w.writerow(columns);w.writerows(rows)
emit('findings.csv',['case_id','severity','category','evidence_and_root_cause','proposed_correction'],([k,*i] for k in R for i in issues[k]))
emit('cases.csv',['case_id','audit','packaged','request','allocation_check','model_journal_matches','earlier_corrected_checkpoint','defects','remaining_flags','original_evaluator_line'],([k,verdict[k],evals[k],R[k]['question'],basis[k],', '.join(sorted(models[k])) or "unattributed","prior_checkpoint" in T[k],', '.join(i[1] for i in issues[k]),', '.join(sorted(flags[k])),line.removeprefix("- ")] for line in E for k in [line.split()[1]]))
(out/'summary.json').write_text(json.dumps(dict(verdicts=Counter(verdict.values()),counts=counts,diagnostics=diagnostic,output_sha256=hashlib.sha256(raw_csv).hexdigest()),default=str,indent=2),encoding='utf8')
print('verdict',Counter(verdict.values()),Counter((evals[k],v) for k,v in verdict.items()))
print("flags",Counter(s for k in R for s in flags[k]))
print(counts)
for name,ls in diagnostic.items():print(name,len(ls),ls[:5])
print("severity",Counter(min([['Critical','High','Medium'].index(i[0]) for i in issues[k]]) for k in R if issues[k]))
print("models",Counter(tuple(sorted(models[k])) for k in R))
print('earlier',Counter(verdict[k] for k in R if 'prior_checkpoint' in T[k]))
print('problems',Counter(i[1] for k in R for i in issues[k]))
print('high',sorted(k for k in R if any(i[0]!='Medium' for i in issues[k])))
print('cleared', [k for k in R if evals[k]=='REVIEW' and verdict[k]=='PASS'])


