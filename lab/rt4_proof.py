"""rt4_proof.py green | newgap | closed | reader OLD NEW FILE : the two tests as committed in HS_W; newgap: a known gap out of the list; closed: a recorded setting put in; reader: text OLD out of the product."""
import os,subprocess,sys,time
W=os.environ["HS_W"]; L=W+"/tests/every_setting_gaps.txt"; what=sys.argv[1]; bad=0
s=open(L).read()
if what=="newgap": s=s.replace(" use_mirror_x"," ",1)
if what=="closed": s+="747 4.2+ Object. hide_render\n"
open(L,"w").write(s)
if what=="reader":
    f=W+"/"+sys.argv[4]; t=open(f).read(); assert t.count(sys.argv[2]); open(f,"w").write(t.replace(sys.argv[2],sys.argv[3],1))
for t in ("test_bl_every_setting","test_bl_every_setting_fluid") if what=="green" else ("test_bl_every_setting",):
    b=time.time(); p=subprocess.run([sys.executable,f"{W}/tests/{t}.py"],cwd=W,env={**os.environ,"HINDSIGHT_VERIFY":"1"},stdout=subprocess.PIPE,stderr=subprocess.STDOUT,text=True,errors="replace")
    open(f"{os.environ['HS_OUT']}/{t}.txt","w").write(p.stdout)
    print("PROOF",what,t,"exit",p.returncode,round(time.time()-b),"s",*[l[:400] for l in p.stdout.splitlines() if l.startswith(("FAILED","AssertionError")) or "gaps" in l and l.startswith("RESULT")],sep=" | ",flush=True)
