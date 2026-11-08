from funny_sema import check_program

from .lower import lower_module
from .opt import PASSES, optimize


class CompileError(Exception):
    def __init__(self, diags):
        self.diags = diags
        super().__init__("; ".join(str(d) for d in diags))


def compile_text(text, passes=None):
    sema = check_program(text)
    if sema.diags:
        raise CompileError(sema.diags)
    before = lower_module(sema.module)
    after, stats = optimize(before, PASSES if passes is None else passes)
    return sema, before, after, stats
