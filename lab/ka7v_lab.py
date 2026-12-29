# ka7v_lab.py FILE[,FILE...] : the red tests of these files with soft asserts and the probe (ka7v_shim.py)
import ast, os, re, subprocess, sys
here = os.path.dirname(os.path.abspath(__file__)); W, ENG = os.environ["HS_W"], os.environ["HS_ENG"]
rows = [l.split()[2:4] for l in open(here + "/list.txt", encoding="utf-8") if re.match(r"\d+ [ab] ", l)]
hp = W + "/tests/harness.py"; x = open(hp, encoding="utf-8").read()
if "_SOFT" not in x: open(hp, "w", encoding="utf-8").write(x + "\n\n" + open(here + "/ka7v_shim.py", encoding="utf-8").read())


class Soft(ast.NodeTransformer):
    def visit_Assert(self, n):
        call = ast.Call(ast.Name("_SOFT", ast.Load()), [ast.Constant(n.lineno), ast.Constant(ast.unparse(n.test)), *([n.msg] if n.msg else [])], [])
        return ast.copy_location(ast.If(ast.UnaryOp(ast.Not(), n.test), [ast.Expr(call)], []), n)


print("hash", os.environ.get("PYTHONHASHSEED"))
for f in sys.argv[1].split(","):
    red = {t for g, t in rows if g == f}
    p = f"{W}/tests/test_bl_{f}.py"; x = open(p, encoding="utf-8").read()
    x = re.sub(r"after\[((?:h|runtime\.history_of\(ob\)))\.entries\[i - 1\]\.seq\]", r"_AT(after, \1, i)", x)
    x = ast.unparse(ast.fix_missing_locations(Soft().visit(ast.parse(x))))
    open(p, "w", encoding="utf-8").write(x)
    res = os.path.abspath("res_" + f); os.makedirs(res, exist_ok=True)
    e = dict(os.environ, PYTHONPATH=W + os.pathsep + ENG, HINDSIGHT_VERIFY="1", BROWSER=os.environ.get("BROWSER") or "true", BLENDER_USER_RESOURCES=res, K7_RED=",".join(red))
    try:
        r = subprocess.run([sys.executable, "-u", p], cwd=W, env=e, capture_output=True, text=True, errors="replace", timeout=float(os.environ.get("HS_SEC", 600)))
        out, rc = r.stdout + r.stderr, r.returncode
    except subprocess.TimeoutExpired as t: out, rc = (t.stdout or b"").decode(errors="replace"), "TIMEOUT"
    ls = [l for l in out.splitlines() if l.startswith("K7")]
    print("\n".join(ls) or out[-1500:]); print("K7 END", f, "rc", rc, flush=True)
