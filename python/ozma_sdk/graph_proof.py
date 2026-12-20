# SPDX-License-Identifier: MIT
"""Sound equivalence checks for a deliberately small integer predicate language."""

import ast

MAX_SOURCE = 4096
MAX_NODES = 256


def _z3():
    try:
        import z3
    except ImportError:
        return None
    return z3


def verify(source, expected, *, timeout_ms=1000):
    """Return true iff two allowed predicates agree for every mathematical integer n.

    Expressions use ``n``, integer literals, +/-, multiplication by an integer
    literal, comparisons and and/or/not. No calls, attributes, or statements.
    """
    z3 = _z3()
    if z3 is None:
        raise RuntimeError('z3-solver is required for integer proof verification')
    if (
        not isinstance(source, str)
        or not isinstance(expected, str)
        or len(source) > MAX_SOURCE
        or len(expected) > MAX_SOURCE
        or type(timeout_ms) is not int
        or not 1 <= timeout_ms <= 60000
    ):
        raise ValueError('invalid proof input or timeout')

    context = z3.Context()

    def parse(text):
        try:
            tree = ast.parse(text, mode='eval')
        except (SyntaxError, ValueError, RecursionError) as exc:
            raise ValueError('malformed predicate') from exc
        nodes = list(ast.walk(tree))
        if len(nodes) > MAX_NODES:
            raise ValueError('predicate too large')

        def integer_constant(node):
            if isinstance(node, ast.Constant) and type(node.value) is int:
                return node.value
            if isinstance(node, ast.UnaryOp) and isinstance(node.op, (ast.UAdd, ast.USub)):
                v = integer_constant(node.operand)
                if v is None:
                    return None
                return v if isinstance(node.op, ast.UAdd) else -v
            return None

        def integer(node):
            term = conv(node)
            if not z3.is_int(term):
                raise ValueError('integer required')
            return term

        def predicate(node):
            term = conv(node)
            if not z3.is_bool(term):
                raise ValueError('predicate required')
            return term

        def conv(node):
            if isinstance(node, ast.Constant) and type(node.value) is int:
                return z3.IntVal(node.value, ctx=context)
            if isinstance(node, ast.Name) and node.id == 'n':
                return n
            if isinstance(node, ast.UnaryOp):
                if isinstance(node.op, ast.Not):
                    return z3.Not(predicate(node.operand))
                if isinstance(node.op, ast.UAdd):
                    return integer(node.operand)
                if isinstance(node.op, ast.USub):
                    return -integer(node.operand)
            if isinstance(node, ast.BinOp) and isinstance(node.op, (ast.Add, ast.Sub, ast.Mult)):
                if isinstance(node.op, ast.Mult):
                    if integer_constant(node.left) is not None:
                        return integer_constant(node.left) * integer(node.right)
                    if integer_constant(node.right) is not None:
                        return integer_constant(node.right) * integer(node.left)
                    raise ValueError('multiplication must use an integer constant')
                return (
                    integer(node.left) + integer(node.right)
                    if isinstance(node.op, ast.Add)
                    else integer(node.left) - integer(node.right)
                )
            if isinstance(node, ast.BoolOp) and isinstance(node.op, (ast.And, ast.Or)):
                args = [predicate(x) for x in node.values]
                return z3.And(*args) if isinstance(node.op, ast.And) else z3.Or(*args)
            if isinstance(node, ast.Compare):
                left = integer(node.left)
                parts = []
                for op, rhs_node in zip(node.ops, node.comparators):
                    right = integer(rhs_node)
                    if isinstance(op, ast.Eq):
                        parts.append(left == right)
                    elif isinstance(op, ast.NotEq):
                        parts.append(left != right)
                    elif isinstance(op, ast.Lt):
                        parts.append(left < right)
                    elif isinstance(op, ast.LtE):
                        parts.append(left <= right)
                    elif isinstance(op, ast.Gt):
                        parts.append(left > right)
                    elif isinstance(op, ast.GtE):
                        parts.append(left >= right)
                    else:
                        raise ValueError('unsupported comparison')  # noqa: TRY004 - invalid expression syntax
                    left = right
                return z3.And(*parts)
            raise ValueError('unsupported predicate syntax')

        n = z3.Int('n', ctx=context)
        return predicate(tree.body)

    actual = parse(source)
    trusted = parse(expected)
    solver = z3.Solver(ctx=context)
    solver.set(timeout=timeout_ms)
    solver.add(actual != trusted)
    result = solver.check()
    if result == z3.unknown:
        raise ValueError('proof inconclusive or timed out')
    return result == z3.unsat
