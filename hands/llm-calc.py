#!/usr/bin/python3 -I
"""llm-calc: run one snippet of Python for the local model, then exit.

Runs inside a locked-down systemd unit (llm-calc@.service): throwaway user, no network
namespace, no address families, no /home, read-only system. This file only adds resource
limits and REPL-style output. Protocol: code arrives on stdin (the socket) until EOF;
output goes back on stdout.
"""
import ast, contextlib, io, resource, sys, traceback

MAX_IN, MAX_OUT = 64_000, 8_000
resource.setrlimit(resource.RLIMIT_CPU, (10, 10))            # 10 s of CPU
resource.setrlimit(resource.RLIMIT_AS, (1 << 30, 1 << 30))   # 1 GB of memory
resource.setrlimit(resource.RLIMIT_FSIZE, (0, 0))            # cannot write files

code = sys.stdin.buffer.read(MAX_IN).decode("utf-8", "replace")

# Physical constants (CODATA 2018) so the model never has to recall them from memory.
PRELUDE = dict(
    c=299792458.0, e=1.602176634e-19, h=6.62607015e-34, hbar=1.054571817e-34,
    k_B=1.380649e-23, N_A=6.02214076e23, eps0=8.8541878128e-12, mu0=1.25663706212e-6,
    m_e=9.1093837015e-31, m_p=1.67262192369e-27, a0=5.29177210903e-11, G=6.67430e-11,
    g=9.80665, R=8.314462618, sigma_SB=5.670374419e-8, alpha=7.2973525693e-3,
)

ns = {"__name__": "__main__"}
exec("import math, cmath, fractions, decimal, statistics, itertools\nfrom math import *", ns)
ns.update(PRELUDE)
# common spellings models reach for (they guessed eps_0 / epsilon_0 / me / kB in testing)
ns.update(eps_0=PRELUDE["eps0"], epsilon_0=PRELUDE["eps0"], mu_0=PRELUDE["mu0"], me=PRELUDE["m_e"],
          mp=PRELUDE["m_p"], kB=PRELUDE["k_B"], k=PRELUDE["k_B"], q_e=PRELUDE["e"], NA=PRELUDE["N_A"])

out = io.StringIO()
try:
    tree = ast.parse(code, "<llm>", "exec")
    last = tree.body.pop() if tree.body and isinstance(tree.body[-1], ast.Expr) else None
    with contextlib.redirect_stdout(out), contextlib.redirect_stderr(out):
        exec(compile(tree, "<llm>", "exec"), ns)
        if last is not None:                      # REPL style: show the value of a final expression
            val = eval(compile(ast.Expression(last.value), "<llm>", "eval"), ns)
            if val is not None:
                print(repr(val))
except BaseException:
    out.write(traceback.format_exc(limit=3))

text = out.getvalue() or "(no output: print() what you need)"
if len(text) > MAX_OUT:
    text = text[:MAX_OUT] + f"\n… (truncated, {len(text)} chars)"
sys.stdout.write(text)
