"""The bare limit of every stage of a 4K time-lapse export, with nothing of Blender or Hindsight in the way.

    python bench/bench_video_floors.py OUTDIR [--no-gpu]
        needs OUTDIR/scene.npz and OUTDIR/10s-still-lossless.mkv, which bench_video_speed.py's first case writes

draw      the scene's triangles in one flat-lit pass at 4K (OpenGL, own context), timed to glFinish
readback  the picture to memory: as float (what Blender copies), as 8-bit RGBA, and at NV12's size
vertices  one step's moved vertices to the card: only those (a compute shader scatters them), or the whole buffer
encode    H.264 of 60 real frames held in memory and looped: NVENC from the card's memory and from RAM, 1 to 3 at
          once, and x264 on the processor. Two lengths are timed, so the start-up cost comes apart
write     20 MB to the disk, flushed
Each is run ROUNDS times in turn; every number is [fastest, median, slowest].
"""
import ctypes
import json
import os
import subprocess
import sys
import time

import numpy as np

W, H, ROUNDS = 3840, 2160, 5
now = time.perf_counter


def three(v):
    v = sorted(v)
    return [round(v[0], 4), round(v[len(v) // 2], 4), round(v[-1], 4)]


# ------------------------------------------------------------------------------ OpenGL, by hand
class GL:
    """A hidden window's OpenGL context (Windows). gl.name(args) calls any function; ints and pointers only."""

    def __init__(self):
        u, g, self.w = ctypes.windll.user32, ctypes.windll.gdi32, ctypes.windll.opengl32
        P, I = ctypes.c_void_p, ctypes.c_int
        u.CreateWindowExW.restype = u.GetDC.restype = self.w.wglCreateContext.restype = self.w.wglGetProcAddress.restype = P
        u.CreateWindowExW.argtypes = [ctypes.c_ulong, ctypes.c_wchar_p, ctypes.c_wchar_p, ctypes.c_ulong, I, I, I, I, P, P, P, P]
        u.GetDC.argtypes = self.w.wglCreateContext.argtypes = [P]
        self.w.wglMakeCurrent.argtypes = [P, P]
        g.ChoosePixelFormat.argtypes, g.SetPixelFormat.argtypes = [P, P], [P, I, P]
        dc = u.GetDC(u.CreateWindowExW(0, "STATIC", "", 0, 0, 0, 16, 16, None, None, None, None))
        # PIXELFORMATDESCRIPTOR: size 40, version 1, DRAW_TO_WINDOW | SUPPORT_OPENGL, RGBA, 32 bits
        pfd = ctypes.create_string_buffer(b"\x28\0\x01\0\x24\0\0\0\0\x20", 40)
        assert g.SetPixelFormat(dc, g.ChoosePixelFormat(dc, pfd), pfd), "no OpenGL pixel format"
        assert self.w.wglMakeCurrent(dc, self.w.wglCreateContext(dc)), "no OpenGL context"
        self.w.glGetString.restype = ctypes.c_char_p
        self.card = self.w.glGetString(0x1F01).decode()

    def __getattr__(self, name):
        p = self.w.wglGetProcAddress(name.encode())
        f = ctypes.CFUNCTYPE(ctypes.c_void_p)(p) if p else getattr(self.w, name)

        def call(*a):
            return f(*[ctypes.c_void_p(int(x)) if isinstance(x, (int, np.integer)) else x for x in a])
        setattr(self, name, call)
        return call

    def gen(self, name):
        i = ctypes.c_uint()
        getattr(self, name)(1, ctypes.byref(i))
        return i.value

    def program(self, **stages):
        p = self.glCreateProgram()
        for kind, src in stages.items():
            s = self.glCreateShader({"vert": 0x8B31, "frag": 0x8B30, "comp": 0x91B9}[kind])
            b = ctypes.c_char_p(src.encode())
            self.glShaderSource(s, 1, ctypes.byref(b), None)
            self.glCompileShader(s)
            self.glAttachShader(p, s)
        self.glLinkProgram(p)
        ok = ctypes.c_int()
        self.glGetProgramiv(p, 0x8B82, ctypes.byref(ok))
        assert ok.value, "shader did not link"
        return p


VERT = """#version 450
layout(std430, binding=0) readonly buffer P { vec4 p[]; };
uniform mat4 mvp; out vec3 w;
void main() { w = p[gl_VertexID].xyz; gl_Position = mvp * vec4(w, 1); }"""
FRAG = """#version 450
in vec3 w; out vec4 c;
void main() { vec3 n = normalize(cross(dFdx(w), dFdy(w))); c = vec4(vec3(.1 + .8 * abs(dot(n, normalize(vec3(1, 2, 3))))), 1); }"""
SCATTER = """#version 450
layout(local_size_x=256) in;
layout(std430, binding=0) buffer P { vec4 p[]; };
layout(std430, binding=1) readonly buffer M { uvec4 m[]; };
void main() { uint i = gl_GlobalInvocationID.x; if (i < m.length()) p[m[i].w] = vec4(uintBitsToFloat(m[i].xyz), 1); }"""
SSBO, ELEMENTS, PACK, FBO, RBO = 0x90D2, 0x8893, 0x88EB, 0x8D40, 0x8D41


def ptr(a):
    return a.ctypes.data_as(ctypes.c_void_p)


def graphics(z):
    gl = GL()
    pos4 = np.c_[z["pos"], np.ones(len(z["pos"]))].astype(np.float32)
    tri = z["tri"].astype(np.uint32)

    def buffer(target, a):
        b = gl.gen("glGenBuffers")
        gl.glBindBuffer(target, b)
        gl.glBufferData(target, a.nbytes, ptr(a), 0x88E8)      # GL_DYNAMIC_DRAW
        return b

    vbuf = buffer(SSBO, pos4)
    gl.glBindBufferBase(SSBO, 0, vbuf)
    gl.glBindVertexArray(gl.gen("glGenVertexArrays"))
    buffer(ELEMENTS, tri)

    def picture(samples, *formats):
        gl.glBindFramebuffer(FBO, gl.gen("glGenFramebuffers"))
        for attach, fmt in zip((0x8CE0, 0x8D00), formats):
            r = gl.gen("glGenRenderbuffers")
            gl.glBindRenderbuffer(RBO, r)
            gl.glRenderbufferStorageMultisample(RBO, samples, fmt, W, H)
            gl.glFramebufferRenderbuffer(FBO, attach, RBO, r)
        assert gl.glCheckFramebufferStatus(FBO) == 0x8CD5, "incomplete picture"

    prog, scatter = gl.program(vert=VERT, frag=FRAG), gl.program(comp=SCATTER)
    gl.glUseProgram(prog)
    mvp = np.ascontiguousarray(z["mvp"].T, np.float32)
    gl.glUniformMatrix4fv(gl.glGetUniformLocation(prog, b"mvp"), 1, 0, ptr(mvp))
    gl.glViewport(0, 0, W, H)
    gl.glEnable(0x0B71)                         # GL_DEPTH_TEST

    def clock(f, n=60):
        """ms per call, the card's work included, ROUNDS times."""
        f()
        v = []
        for _ in range(ROUNDS):
            gl.glFinish()
            t = now()
            for _ in range(n):
                f()
            gl.glFinish()
            v.append((now() - t) * 1000 / n)
        return three(v)

    def draw():
        gl.glClear(0x4100)
        gl.glDrawElements(4, len(tri), 0x1405, None)

    r = {}
    for samples in (8, 0):                      # 16-bit float colour as EEVEE's, and depth
        picture(samples, 0x881A, 0x8CAC)
        r[f"draw_ms_{samples or 1}x"] = clock(draw)
    host = np.empty((H, W, 4), np.float32)
    r["read_ms_float_to_ram"] = clock(lambda: gl.glReadPixels(0, 0, W, H, 0x1908, 0x1406, ptr(host)), 10)
    r["draw_covers"] = round(float((host[..., 0] > 0).mean()), 3)      # the picture isn't empty
    picture(0, 0x8058)                          # RGBA8
    gl.glBindBuffer(PACK, gl.gen("glGenBuffers"))
    gl.glBufferStorage(PACK, W * H * 4, None, 0x2C1)       # read, persistent, coherent, in the processor's memory
    for name, rows in (("rgba8", H), ("nv12_size", H * 3 // 8)):
        r[f"read_ms_{name}"] = clock(lambda: gl.glReadPixels(0, 0, W, rows, 0x1908, 0x1401, None))
    gl.glBindBuffer(PACK, 0)

    ends, worst = np.cumsum(z["counts"]), int(np.argmax(z["counts"]))
    step = z["moved"][ends[worst] - z["counts"][worst]:ends[worst]]
    packed = np.empty((len(step), 4), np.uint32)
    packed[:, :3], packed[:, 3] = z["pos"][step].view(np.uint32), step
    small = buffer(SSBO, packed)
    gl.glBindBufferBase(SSBO, 1, small)
    gl.glUseProgram(scatter)

    def moved_only():
        gl.glBindBuffer(SSBO, small)
        gl.glBufferSubData(SSBO, 0, packed.nbytes, ptr(packed))
        gl.glDispatchCompute((len(step) + 255) // 256, 1, 1)
        gl.glMemoryBarrier(0x2000)

    def whole():
        gl.glBindBuffer(SSBO, vbuf)
        gl.glBufferSubData(SSBO, 0, pos4.nbytes, ptr(pos4))

    r["update_ms_moved_only"] = clock(moved_only)
    r["update_ms_whole_buffer"] = clock(whole, 10)
    return {"card": gl.card, "gl_errors": gl.glGetError() or 0, "vertices": len(pos4), "triangles": len(tri) // 3,
            "moved_worst_step": len(step), **r}


# ------------------------------------------------------------------------------ encoders, disk
def encoders(clip, gpu):
    def run(frames, chain, codec, copies):
        cmd = ["ffmpeg", "-v", "error", *(["-init_hw_device", "cuda=c", "-filter_hw_device", "c"] if "cuda" in chain else []),
               "-i", clip, "-an", "-vf", chain, "-frames:v", str(frames), *codec, "-f", "null", "-"]
        t = now()
        ps = [subprocess.Popen(cmd, stderr=subprocess.PIPE, text=True) for _ in range(copies)]
        errs = [p.communicate()[1] for p in ps]
        assert not any(p.returncode for p in ps), errs[0][-300:]
        return now() - t

    ram = "trim=end_frame=60,format=nv12,loop=loop=-1:size=60"
    card = "trim=end_frame=60,format=nv12,hwupload_cuda,loop=loop=-1:size=60"
    nv = ["-c:v", "h264_nvenc", "-rc", "constqp", "-qp", "26", "-g", "500", "-bf", "0", "-preset"]
    x = ["-c:v", "libx264", "-crf", "26", "-g", "500", "-bf", "0", "-pix_fmt", "yuv420p", "-preset"]
    fast = [*nv, "p1", "-tune", "ull"]
    jobs = {"x264_ultrafast": (ram, [*x, "ultrafast"], 1, 600), "x264_medium_as_today": (ram, [*x, "medium"], 1, 180)}
    if gpu:
        jobs.update({"nvenc_p1_card_memory": (card, fast, 1, 900), "nvenc_p1_ram": (ram, fast, 1, 900),
                     "nvenc_p1_card_memory_x2": (card, fast, 2, 600), "nvenc_p1_card_memory_x3": (card, fast, 3, 600),
                     "nvenc_p4_card_memory": (card, [*nv, "p4"], 1, 600)})
    fps, first = {k: [] for k in jobs}, {k: [] for k in jobs}
    for _ in range(ROUNDS):                     # in turn, so a busy minute hits them all
        for k, (chain, codec, copies, n) in jobs.items():
            a, b = run(60, chain, codec, copies), run(60 + n, chain, codec, copies)
            fps[k].append(copies * n / (b - a))
            first[k].append(a)
    return {k: {"fps": three(fps[k]), "first_60_s": three(first[k])} for k in jobs}


def write(out):
    data, p, v = os.urandom(20_000_000), os.path.join(out, "write.bin"), []
    for _ in range(ROUNDS):
        t = now()
        with open(p, "wb") as f:
            f.write(data)
            os.fsync(f.fileno())
        v.append((now() - t) * 1000)
    os.remove(p)
    return {"write_ms_20mb": three(v)}


if __name__ == "__main__":
    out, gpu = os.path.abspath(sys.argv[1]), "--no-gpu" not in sys.argv
    d = {}
    for name, f in (("graphics", lambda: graphics(np.load(os.path.join(out, "scene.npz")))),
                    ("encode", lambda: encoders(os.path.join(out, "10s-still-lossless.mkv"), gpu)),
                    ("write", lambda: write(out))):
        if name == "graphics" and not gpu:
            continue
        try:
            d[name] = f()
        except Exception as e:
            d[name] = {"error": f"{type(e).__name__}: {e}"[:400]}
        print(name, json.dumps(d[name]), flush=True)
    with open(os.path.join(out, "floors.json" if gpu else "floors-nogpu.json"), "w") as f:
        json.dump(d, f, indent=1)
