"""The shortest plays: a material with a keyed number, a step that changes its tree, the slider there and back, another frame, the slider."""
import os, sys, traceback
sys.path.insert(0, os.environ["HS_W"] + "/tests")
import bpy
import mr_patch
from tests import harness as H
from tests import test_bl_keyed_number as K
from hindsight.bl import runtime, datarec
from hindsight.bl.adapters import keyed, materials
C, D = bpy.context, bpy.data


def stack():
    return " < ".join("%s:%s" % (f.name, f.lineno) for f in reversed(traceback.extract_stack()[:-2]) if "hindsight" in f.filename.replace("\\", "/").rsplit("/", 3)[1:].__str__())[:420]


for mod in (materials, keyed):
    def wrap(f=mod._set_socket, m=mod.__name__.rsplit(".")[-1]):
        def g(sock, v, *a, **k):
            r = f(sock, v, *a, **k)
            if sock.node.name == "Value":
                print("SAY   . written", str(v)[:7], "|", stack(), flush=True)
            return r
        return g
    mod._set_socket = wrap()


def say(tag, was=[set()]):
    now = K.steps()
    h = runtime.history_of(D.objects["Box"])
    made = [(e.seq, e.meta.get("label")) for x in runtime.reg().all() for i, e in enumerate(x.entries) if (x.uid, x.step(i).seq) not in was[0]]
    print("SAY  ", tag, "| frame", C.scene.frame_current, "number %.4f curve %.4f" % (K.out().default_value, K.curve().evaluate(C.scene.frame_current)), "| slider", {k: runtime.scrub_info(C)[k] for k in ("pos", "len")} if runtime.scrub_info(C) else None,
          "MADE" if made else "", made, "LOST" if was[0] - now else "", flush=True)
    was[0] = now


def node():
    D.materials["Paint"].node_tree.nodes.new("ShaderNodeMath")


def play(name, *acts):
    print("SAY ==", name, flush=True)
    try:
        K.start(False)
        say("start")
        for a in acts:
            if a[0] == "frame":
                C.scene.frame_set(a[1]); K.done()
            elif a[0] == "node":
                node(); K.done("Node")
            elif a[0] == "move":
                D.objects["Box"].location.y += 0.3; K.done("Move")
            elif a[0] == "push":
                bpy.ops.ed.undo_push(message="x")
            elif a[0] == "undo":
                bpy.ops.ed.undo(); K.done()
            else:
                K.go(a[1])
                say("%s right after" % (a,))
                K.done()
            say(a)
    except BaseException as e:
        print("SAY FAILED", repr(e)[:300], [(os.path.basename(x.filename), x.lineno) for x in traceback.extract_tb(e.__traceback__)[-3:]], flush=True)


F, N, M = (lambda n: ("frame", n)), ("node",), ("move",)
G = lambda n: ("slider", n)
P, U = ("push",), ("undo",)
datarec.push_undo = lambda message="": bool(bpy.ops.ed.undo_push(message=message))
L = (F(2), N, P, F(6), M, P, F(2), M, P, U, G(0), G(-1), F(16), G(-1), F(8), G(None), G(1), G(None))
play("F an undo that brings another frame", P, *L)
play("G no undo, but Blender's steps", P, F(2), N, P, F(6), M, P, G(0), G(-1), F(16), G(-1), F(8), G(None), G(1), G(None))
from tests import test_bl_steps_stay as S
start0 = K.start
K.start = lambda own: (setattr(K, "start", start0), S.scene_of(own), setattr(K, "start", start1))
start1 = K.start
play("H as F, with a camera whose place has a driver", P, *L)
play("I as H, without the undo", P, F(2), N, P, F(6), M, P, G(0), G(-1), F(16), G(-1), F(8), G(None), G(1), G(None))
print("RESULT end", flush=True)
sys.stdout.flush()
os._exit(0)
