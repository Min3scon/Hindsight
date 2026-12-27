"""both trees in turn, five times, the middle one"""
import os,subprocess,sys,statistics as S
W,B,E,F=(os.path.abspath(os.environ[k]) for k in("HS_W","HS_BASE","HS_ENG","HS_BASE_ENG")); here=os.path.dirname(os.path.abspath(__file__))
SLOTS='''
import os,sys,time; W=os.environ["HS_TREE"]; sys.path.insert(0,W+"/tests"); sys.path.insert(0,W)
import statistics as S, bpy, hindsight, tests.harness as H
from hindsight.bl import datarec,prefs,runtime
print("FILE",hindsight.__file__)
C,D,P=bpy.context,bpy.data,'nodes["Value"].outputs[0].default_value'
def done(l=None):
    C.view_layer.update(); runtime._tick_once(); datarec.tick()
    if l: datarec.finish_operation(l)
    C.view_layer.update()
H.fresh(); bpy.ops.mesh.primitive_cube_add(); ob=C.object
for i in range(1000):
    m=D.materials.new("M%d"%i); m.use_nodes=True; t=m.node_tree; t.nodes.new("ShaderNodeValue")
    for f,v in ((1,0.0),(20,1.0)): t.nodes["Value"].outputs[0].default_value=v; t.keyframe_insert(P,frame=f)
    ob.data.materials.append(m)
prefs.FORCE["record_scope"]="EVERYTHING"; C.scene.hindsight.use_global=True; datarec.set_file_tracked(True); C.scene.frame_set(1); done("Start"); done("Start")
r={}
def t(n,f):
    a=time.perf_counter(); f(); r.setdefault(n,[]).append((time.perf_counter()-a)*1000)
def typ(i,v): D.materials["M%d"%i].node_tree.nodes["Value"].outputs[0].default_value=v; done("Value"); done()
for i in range(5): t("type",lambda:typ(i,.7))
n=runtime.scrub_info(C)["len"]
for _ in range(5): t("back",lambda:(runtime.goto(C,n-1),done())); t("end",lambda:(runtime.goto(C,n),done()))
for i in range(5): t("frame",lambda:(C.scene.frame_set(2+i),done()))
print("MS",*[k+"=%.1f"%S.median(v) for k,v in r.items()]); sys.stdout.flush(); os._exit(0)
'''
q=os.path.join(here,"ab12_slots.py"); open(q,"w").write(SLOTS)
for cmd in ([os.path.join(here,"chk24_price.py"),"eye"],[q]):
    for i in range(5):
        for n,t,e in (("old",B,F),("new",W,E)):
            try: r=subprocess.run([sys.executable,*cmd],capture_output=True,text=True,errors="replace",timeout=170,cwd=t,env=dict(os.environ,HS_TREE=t,PYTHONPATH=os.pathsep.join((t,e)))); x=r.stdout+("" if "MS" in r.stdout or i else r.stderr[-300:])
            except subprocess.TimeoutExpired: x="TIMEOUT"
            print(os.path.basename(cmd[0]),i,n,"tree ok" if "FILE "+t in x else "TREE?",x.replace("\n"," | ")[-330:],flush=True)
print("END")
